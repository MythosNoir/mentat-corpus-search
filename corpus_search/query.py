import re
import shlex


def make_term_pattern(term, match_mode="Whole word"):
    """
    Whole word: literal term bounded by non-word characters.
    Phrase: literal phrase bounded by non-word characters.
    Wildcard: * matches zero or more word characters.
    """
    term = term.strip()
    if not term or not any(char not in "* \t\r\n" for char in term):
        raise ValueError(
            "Each search term must contain a non-wildcard character."
        )

    if match_mode == "Phrase":
        if "*" in term:
            raise ValueError(
                "Wildcard characters are only available in Wildcard mode."
            )
        expression = r"(?<!\w)" + re.escape(term) + r"(?!\w)"

    elif match_mode == "Wildcard":
        expression = r"\w*".join(
            re.escape(part) for part in term.split("*")
        )
        expression = r"(?<!\w)" + expression + r"(?!\w)"

    else:
        if "*" in term:
            raise ValueError(
                "Wildcard characters are only available in Wildcard mode."
            )
        expression = r"(?<!\w)" + re.escape(term) + r"(?!\w)"

    return re.compile(expression, re.IGNORECASE)


def unique_terms(terms):
    """Remove blanks and case-insensitive duplicates, preserving order."""
    result = []
    seen = set()
    for term in terms:
        term = term.strip()
        key = term.casefold()
        if term and key not in seen:
            result.append(term)
            seen.add(key)
    return result


def unquote_term(text):
    text = text.strip()
    if (
        len(text) >= 2
        and text[0] == text[-1]
        and text[0] in "\"'"
    ):
        parsed = shlex.split(text)
        if len(parsed) != 1:
            raise ValueError(f"Invalid quoted term: {text}")
        return parsed[0]
    return text


def parse_search_query(text, match_mode="Whole word"):
    """Parse the legacy comma-separated terms and global uppercase AND/OR."""
    text = text.strip()
    if not text:
        return [], "AND"

    pieces = []
    operators = []
    current = []
    quote_char = None
    escaped = False
    index = 0

    while index < len(text):
        char = text[index]
        if quote_char is not None:
            current.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote_char:
                quote_char = None
            index += 1
            continue

        if char in "\"'":
            quote_char = char
            current.append(char)
            index += 1
            continue

        if char == ",":
            pieces.append("".join(current).strip())
            current = []
            index += 1
            continue

        operator = None
        for candidate in ("AND", "OR"):
            end = index + len(candidate)
            if text[index:end] != candidate:
                continue
            previous_is_word = (
                index > 0
                and re.match(r"\w", text[index - 1]) is not None
            )
            next_is_word = (
                end < len(text)
                and re.match(r"\w", text[end]) is not None
            )
            if not previous_is_word and not next_is_word:
                operator = candidate
                break

        if operator is not None:
            pieces.append("".join(current).strip())
            current = []
            operators.append(operator)
            index += len(operator)
        else:
            current.append(char)
            index += 1

    if quote_char is not None:
        raise ValueError("A quoted phrase is missing its closing quote.")

    pieces.append("".join(current).strip())
    if any(not piece for piece in pieces):
        raise ValueError(
            "There is an empty term. Check commas and AND/OR operators."
        )
    if len(set(operators)) > 1:
        raise ValueError("Use either AND or OR for the whole query, not both.")

    logic = operators[0] if operators else "AND"
    try:
        terms = unique_terms(unquote_term(piece) for piece in pieces)
    except ValueError as error:
        raise ValueError(f"Include terms: {error}") from error

    for term in terms:
        make_term_pattern(term, match_mode)
    return terms, logic


def _boolean_tokens(text):
    """Tokenize uppercase Boolean syntax; quoted text remains a search term."""
    tokens = []
    index = 0

    while index < len(text):
        char = text[index]

        if char.isspace():
            index += 1
            continue

        if char in "\"'":
            quote_char = char
            index += 1
            value = []

            while index < len(text):
                char = text[index]
                if char == "\\":
                    index += 1
                    if index >= len(text):
                        raise ValueError(
                            "A quoted phrase ends with an incomplete escape."
                        )
                    value.append(text[index])
                    index += 1
                elif char == quote_char:
                    index += 1
                    break
                else:
                    value.append(char)
                    index += 1
            else:
                raise ValueError(
                    "A quoted phrase is missing its closing quote."
                )

            term = "".join(value).strip()
            if not term:
                raise ValueError("A quoted search term cannot be empty.")
            tokens.append(("TERM", term))
            continue

        if char in "()":
            tokens.append((char, char))
            index += 1
            continue

        if char == ",":
            # Retain comma-separated terms as AND-separated operands.
            tokens.append(("AND", "AND"))
            index += 1
            continue

        start = index
        while (
            index < len(text)
            and not text[index].isspace()
            and text[index] not in "(),\"'"
        ):
            index += 1

        word = text[start:index]
        if not word:
            raise ValueError(f"Unexpected character: {text[index]!r}")

        # Uppercase operators are intentional: lowercase words are terms.
        if word in {"AND", "OR", "NOT"}:
            tokens.append((word, word))
        else:
            tokens.append(("TERM", word))

    return tokens


def query_uses_boolean_syntax(text):
    """Select advanced parsing for grouped, negated, or mixed-operator input.

    Simple global AND or OR continues through the legacy parser.
    """
    tokens = _boolean_tokens(text)
    operators = {
        kind for kind, _value in tokens
        if kind in {"AND", "OR", "NOT"}
    }
    return (
        any(kind in {"(", ")"} for kind, _value in tokens)
        or "NOT" in operators
        or {"AND", "OR"} <= operators
    )


def parse_boolean_query(text, match_mode="Whole word"):
    """Return (AST, unique_terms) for a Boolean expression.

    Precedence: NOT, then AND, then OR. Parentheses override precedence.
    """
    tokens = _boolean_tokens(text)
    if not tokens:
        raise ValueError("Enter include terms.")

    position = 0
    terms = []

    def peek():
        return tokens[position][0] if position < len(tokens) else None

    def consume(expected=None):
        nonlocal position
        if position >= len(tokens):
            raise ValueError("The Boolean expression ends unexpectedly.")
        token = tokens[position]
        if expected is not None and token[0] != expected:
            raise ValueError(
                f"Expected {expected}, found {token[1]!r}."
            )
        position += 1
        return token

    def parse_primary():
        kind = peek()

        if kind == "(":
            consume("(")
            if peek() == ")":
                raise ValueError(
                    "Parentheses cannot contain an empty expression."
                )
            node = parse_or()
            if peek() != ")":
                raise ValueError("A closing parenthesis is missing.")
            consume(")")
            return node

        if kind == ")":
            raise ValueError("Unexpected closing parenthesis.")

        if kind in {None, "AND", "OR"}:
            raise ValueError("An operator is missing an operand.")

        if kind == "NOT":
            raise ValueError(
                "NOT must be followed by a term or parenthesized expression."
            )

        _kind, term = consume("TERM")
        make_term_pattern(term, match_mode)
        terms.append(term)
        return ("TERM", term)

    def parse_not():
        if peek() == "NOT":
            consume("NOT")
            if peek() in {None, "AND", "OR", ")"}:
                raise ValueError("NOT must be followed by an operand.")
            return ("NOT", parse_not())
        return parse_primary()

    def parse_and():
        node = parse_not()
        while peek() == "AND":
            consume("AND")
            if peek() in {None, "AND", "OR", ")"}:
                raise ValueError("AND must be followed by an operand.")
            node = ("AND", node, parse_not())
        return node

    def parse_or():
        node = parse_and()
        while peek() == "OR":
            consume("OR")
            if peek() in {None, "AND", "OR", ")"}:
                raise ValueError("OR must be followed by an operand.")
            node = ("OR", node, parse_and())
        return node

    ast = parse_or()

    if position != len(tokens):
        if peek() == ")":
            raise ValueError("Unexpected closing parenthesis.")
        raise ValueError(
            "Place an AND, OR, or NOT operator between terms."
        )

    return ast, unique_terms(terms)


def evaluate_boolean_query(ast, present_terms):
    """Evaluate an AST against a set of case-folded terms present in a line."""
    kind = ast[0]

    if kind == "TERM":
        return ast[1].casefold() in present_terms
    if kind == "NOT":
        return not evaluate_boolean_query(ast[1], present_terms)
    if kind == "AND":
        return (
            evaluate_boolean_query(ast[1], present_terms)
            and evaluate_boolean_query(ast[2], present_terms)
        )
    if kind == "OR":
        return (
            evaluate_boolean_query(ast[1], present_terms)
            or evaluate_boolean_query(ast[2], present_terms)
        )

    raise ValueError(f"Unexpected Boolean expression node: {kind}")


def parse_terms(text, field_name, match_mode="Whole word"):
    """Parse exclusions; commas allow unquoted multiword phrases."""
    text = text.strip()
    if not text:
        return []
    try:
        if "," in text:
            pieces = [unquote_term(piece) for piece in text.split(",")]
        else:
            pieces = shlex.split(text)
        terms = unique_terms(pieces)
    except ValueError as error:
        raise ValueError(f"{field_name}: {error}") from error

    for term in terms:
        make_term_pattern(term, match_mode)
    return terms