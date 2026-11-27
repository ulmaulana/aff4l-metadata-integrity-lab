"""Token-level access to Turtle text.

Mutations must change one value and leave every other byte of a metadata
member untouched, so they work on the Turtle text rather than on a parsed and
re-serialized graph. This module tokenizes Turtle (W3C Turtle 1.1 grammar),
follows the statement structure far enough to know the subject, predicate and
position of every literal, and splices edits into the original text.

Graph semantics (what a verifier sees) come from rdflib in `coverage_core.rdf`.
"""

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from coverage_core.errors import TurtleSyntaxError
from coverage_core.limits import DEFAULT_LIMITS

_PN_CHARS_BASE = (
    "A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02ff\u0370-\u037d\u037f-\u1fff\u200c-\u200d"
    "\u2070-\u218f\u2c00-\u2fef\u3001-\ud7ff\uf900-\ufdcf\ufdf0-\ufffd\U00010000-\U000effff"
)
_PN_CHARS_U = _PN_CHARS_BASE + "_"
_PN_CHARS = _PN_CHARS_U + r"\-0-9\u00b7\u0300-\u036f\u203f-\u2040"
_PLX = r"%[0-9A-Fa-f]{2}|\\[_~.\-!$&'()*+,;=/?#@%]"
_PN_PREFIX = f"[{_PN_CHARS_BASE}](?:[{_PN_CHARS}.]*[{_PN_CHARS}])?"
_PN_LOCAL = (
    f"(?:[{_PN_CHARS_U}:0-9]|{_PLX})(?:(?:[{_PN_CHARS}.:]|{_PLX})*(?:[{_PN_CHARS}:]|{_PLX}))?"
)

_INTEGER: Final = r"[+-]?[0-9]+"
_DECIMAL: Final = r"[+-]?[0-9]*\.[0-9]+"
_DOUBLE: Final = (
    r"[+-]?(?:[0-9]+\.[0-9]*[eE][+-]?[0-9]+|\.[0-9]+[eE][+-]?[0-9]+|[0-9]+[eE][+-]?[0-9]+)"
)


class TokenKind(StrEnum):
    WS = "ws"
    COMMENT = "comment"
    IRI = "iri"
    STRING = "string"
    DIRECTIVE = "directive"
    SPARQL_DIRECTIVE = "sparql_directive"
    LANGTAG = "langtag"
    DATATYPE_MARK = "datatype_mark"
    NUMBER = "number"
    BOOLEAN = "boolean"
    A = "a"
    BNODE = "bnode"
    PNAME = "pname"
    PUNCT = "punct"


_TOKEN_PATTERNS: Final = [
    (TokenKind.WS, r"[ \t\r\n\ufeff]+"),
    (TokenKind.COMMENT, r"#[^\r\n]*"),
    (TokenKind.IRI, r"<(?:[^<>\"{}|^`\\\x00-\x20]|\\u[0-9A-Fa-f]{4}|\\U[0-9A-Fa-f]{8})*>"),
    # Like rdflib, long strings may end with one or two quotes before the closing triple.
    (TokenKind.STRING, r'"""(?:(?:"|"")?(?:[^"\\]|\\.))*(?:"|"")?"""'),
    (TokenKind.STRING, r"'''(?:(?:'|'')?(?:[^'\\]|\\.))*(?:'|'')?'''"),
    (TokenKind.STRING, r'"(?:[^"\\\n\r]|\\.)*"'),
    (TokenKind.STRING, r"'(?:[^'\\\n\r]|\\.)*'"),
    (TokenKind.DIRECTIVE, r"@(?:prefix|base)(?![A-Za-z0-9\-])"),
    (TokenKind.LANGTAG, r"@[a-zA-Z]+(?:-[a-zA-Z0-9]+)*"),
    (TokenKind.DATATYPE_MARK, r"\^\^"),
    (TokenKind.SPARQL_DIRECTIVE, r"(?i:PREFIX|BASE)(?=[ \t\r\n<])"),
    (TokenKind.BOOLEAN, r"(?:true|false)(?![" + _PN_CHARS + r".:])"),
    (TokenKind.A, r"a(?![" + _PN_CHARS + r".:])"),
    (TokenKind.BNODE, f"_:[{_PN_CHARS_U}0-9](?:[{_PN_CHARS}.]*[{_PN_CHARS}])?"),
    (TokenKind.PNAME, f"(?:{_PN_PREFIX})?:(?:{_PN_LOCAL})?"),
    (TokenKind.NUMBER, f"{_DOUBLE}|{_DECIMAL}|{_INTEGER}"),
    (TokenKind.PUNCT, r"[.;,\[\]()]"),
]

_MASTER = re.compile(
    "|".join(f"(?P<t{index}>{pattern})" for index, (_, pattern) in enumerate(_TOKEN_PATTERNS))
)
_KINDS = [kind for kind, _ in _TOKEN_PATTERNS]


@dataclass(frozen=True, slots=True)
class Token:
    kind: TokenKind
    start: int
    end: int
    text: str


def _position(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    column = offset - (text.rfind("\n", 0, offset) + 1) + 1
    return line, column


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    offset = 0
    while offset < len(text):
        match = _MASTER.match(text, offset)
        if match is None or match.end() == offset:
            line, column = _position(text, offset)
            raise TurtleSyntaxError(f"unexpected character {text[offset]!r}", line, column)
        group = match.lastgroup
        if group is None:
            line, column = _position(text, offset)
            raise TurtleSyntaxError("unrecognized token", line, column)
        tokens.append(Token(_KINDS[int(group[1:])], offset, match.end(), match.group()))
        offset = match.end()
    return tokens


_ECHAR: Final = {
    "t": "\t",
    "b": "\b",
    "n": "\n",
    "r": "\r",
    "f": "\f",
    '"': '"',
    "'": "'",
    "\\": "\\",
}
_ESCAPE = re.compile(r"\\(?:u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8})|(.))", re.DOTALL)


def _unescape(body: str) -> str:
    def replace(match: re.Match[str]) -> str:
        if match.group(1) or match.group(2):
            return chr(int(match.group(1) or match.group(2), 16))
        char = match.group(3)
        if char in _ECHAR:
            return _ECHAR[char]
        raise ValueError(f"invalid escape \\{char}")

    return _ESCAPE.sub(replace, body)


def _quote_of(token_text: str) -> str:
    for quote in ('"""', "'''", '"', "'"):
        if token_text.startswith(quote):
            return quote
    raise ValueError("not a string token")


class LiteralKind(StrEnum):
    STRING = "string"
    INTEGER = "integer"
    DECIMAL = "decimal"
    DOUBLE = "double"
    BOOLEAN = "boolean"


@dataclass(frozen=True, slots=True)
class Term:
    """A subject, predicate or object term as written, with its expanded value."""

    kind: TokenKind
    start: int
    end: int
    text: str
    value: str


@dataclass(frozen=True, slots=True)
class LiteralField:
    """One editable literal in a Turtle member."""

    index: int
    line: int
    column: int
    subject: str | None
    predicate: str
    value: str
    datatype: str | None
    language: str | None
    kind: LiteralKind
    quote: str
    token_start: int
    token_end: int
    block: int
    group: int
    position: int


@dataclass(slots=True)
class _Object:
    start: int
    end: int
    token: Token | None = None
    datatype: str | None = None
    language: str | None = None


@dataclass(slots=True)
class _Group:
    predicate: Term
    objects: list[_Object] = field(default_factory=list)


@dataclass(slots=True)
class _Block:
    start: int
    end: int
    subject: Term | None
    groups: list[_Group] = field(default_factory=list)


@dataclass(slots=True)
class TurtleDocument:
    """Structure of a Turtle text: prefixes and top-level triple blocks."""

    text: str
    prefixes: dict[str, str]
    blocks: list[_Block]

    def fields(self) -> list[LiteralField]:
        result: list[LiteralField] = []
        for block_index, block in enumerate(self.blocks):
            for group_index, group in enumerate(block.groups):
                for position, item in enumerate(group.objects):
                    token = item.token
                    if token is None or token.kind not in {
                        TokenKind.STRING,
                        TokenKind.NUMBER,
                        TokenKind.BOOLEAN,
                    }:
                        continue
                    line, column = _position(self.text, token.start)
                    kind, value, quote = _literal_parts(token)
                    result.append(
                        LiteralField(
                            index=len(result),
                            line=line,
                            column=column,
                            subject=block.subject.value if block.subject else None,
                            predicate=group.predicate.value,
                            value=value,
                            datatype=item.datatype,
                            language=item.language,
                            kind=kind,
                            quote=quote,
                            token_start=token.start,
                            token_end=token.end,
                            block=block_index,
                            group=group_index,
                            position=position,
                        )
                    )
        return result

    def subjects(self) -> list[str]:
        return [block.subject.value for block in self.blocks if block.subject is not None]


def _literal_parts(token: Token) -> tuple[LiteralKind, str, str]:
    if token.kind is TokenKind.STRING:
        quote = _quote_of(token.text)
        return LiteralKind.STRING, _unescape(token.text[len(quote) : -len(quote)]), quote
    if token.kind is TokenKind.BOOLEAN:
        return LiteralKind.BOOLEAN, token.text, ""
    if re.fullmatch(_DOUBLE, token.text):
        return LiteralKind.DOUBLE, token.text, ""
    if re.fullmatch(_DECIMAL, token.text):
        return LiteralKind.DECIMAL, token.text, ""
    return LiteralKind.INTEGER, token.text, ""


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = [t for t in tokenize(text) if t.kind not in {TokenKind.WS, TokenKind.COMMENT}]
        self.pos = 0
        self.prefixes: dict[str, str] = {}
        self.base: str | None = None

    def error(self, message: str) -> TurtleSyntaxError:
        offset = self.tokens[self.pos].start if self.pos < len(self.tokens) else len(self.text)
        line, column = _position(self.text, offset)
        return TurtleSyntaxError(message, line, column)

    def peek(self) -> Token | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self) -> Token:
        token = self.peek()
        if token is None:
            raise self.error("unexpected end of document")
        self.pos += 1
        return token

    def is_punct(self, char: str) -> bool:
        token = self.peek()
        return token is not None and token.kind is TokenKind.PUNCT and token.text == char

    def expect_punct(self, char: str) -> Token:
        if not self.is_punct(char):
            raise self.error(f"expected {char!r}")
        return self.take()

    def expand_iri(self, token: Token) -> str:
        if token.kind is TokenKind.IRI:
            return _unescape(token.text[1:-1])
        if token.kind is TokenKind.PNAME:
            prefix, _, local = token.text.partition(":")
            namespace = self.prefixes.get(prefix)
            local = re.sub(r"\\(.)", r"\1", local)
            return token.text if namespace is None else namespace + local
        if token.kind is TokenKind.A:
            return "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
        return token.text

    def parse(self) -> TurtleDocument:
        blocks: list[_Block] = []
        while (token := self.peek()) is not None:
            if token.kind is TokenKind.DIRECTIVE:
                self.directive(sparql=False)
            elif token.kind is TokenKind.SPARQL_DIRECTIVE:
                self.directive(sparql=True)
            else:
                blocks.append(self.triples())
        return TurtleDocument(self.text, dict(self.prefixes), blocks)

    def directive(self, *, sparql: bool) -> None:
        keyword = self.take().text.lower().lstrip("@")
        if keyword == "prefix":
            name = self.take()
            if name.kind is not TokenKind.PNAME or not name.text.endswith(":"):
                raise self.error("expected a prefix name ending in ':'")
            iri = self.take()
            if iri.kind is not TokenKind.IRI:
                raise self.error("expected an IRI")
            self.prefixes[name.text[:-1]] = self.expand_iri(iri)
        else:
            iri = self.take()
            if iri.kind is not TokenKind.IRI:
                raise self.error("expected an IRI")
            self.base = self.expand_iri(iri)
        if not sparql:
            self.expect_punct(".")

    def triples(self) -> _Block:
        first = self.peek()
        if first is None:
            raise self.error("expected a subject")
        subject: Term | None
        if self.is_punct("["):
            self.blank_node_property_list()
            subject = None
        elif self.is_punct("("):
            self.collection()
            subject = None
        else:
            token = self.take()
            if token.kind not in {TokenKind.IRI, TokenKind.PNAME, TokenKind.BNODE}:
                raise self.error("expected a subject")
            subject = Term(token.kind, token.start, token.end, token.text, self.expand_iri(token))
        groups = self.predicate_object_list()
        if subject is not None and not groups:
            raise self.error("expected a predicate")
        end = self.expect_punct(".")
        return _Block(first.start, end.end, subject, groups)

    def predicate_object_list(self) -> list[_Group]:
        groups: list[_Group] = []
        while True:
            token = self.peek()
            if token is None or token.kind not in {TokenKind.IRI, TokenKind.PNAME, TokenKind.A}:
                break
            self.take()
            group = _Group(
                Term(token.kind, token.start, token.end, token.text, self.expand_iri(token))
            )
            group.objects.append(self.object())
            while self.is_punct(","):
                self.take()
                group.objects.append(self.object())
            groups.append(group)
            if not self.is_punct(";"):
                break
            while self.is_punct(";"):
                self.take()
        return groups

    def object(self) -> _Object:
        token = self.peek()
        if token is None:
            raise self.error("expected an object")
        if self.is_punct("["):
            start = token.start
            end = self.blank_node_property_list()
            return _Object(start, end)
        if self.is_punct("("):
            start = token.start
            end = self.collection()
            return _Object(start, end)
        self.take()
        if token.kind in {TokenKind.IRI, TokenKind.PNAME, TokenKind.BNODE}:
            return _Object(token.start, token.end, token)
        if token.kind in {TokenKind.NUMBER, TokenKind.BOOLEAN}:
            return _Object(token.start, token.end, token)
        if token.kind is TokenKind.STRING:
            item = _Object(token.start, token.end, token)
            following = self.peek()
            if following is not None and following.kind is TokenKind.LANGTAG:
                self.take()
                item.language = following.text[1:]
                item.end = following.end
            elif following is not None and following.kind is TokenKind.DATATYPE_MARK:
                self.take()
                datatype = self.take()
                if datatype.kind not in {TokenKind.IRI, TokenKind.PNAME}:
                    raise self.error("expected a datatype IRI")
                item.datatype = self.expand_iri(datatype)
                item.end = datatype.end
            return item
        raise self.error("expected an object")

    def blank_node_property_list(self) -> int:
        self.expect_punct("[")
        self.predicate_object_list()
        return self.expect_punct("]").end

    def collection(self) -> int:
        self.expect_punct("(")
        while not self.is_punct(")"):
            self.object()
        return self.expect_punct(")").end


def parse(text: str) -> TurtleDocument:
    """Parse Turtle text into its token-level structure."""
    return _Parser(text).parse()


def decode(data: bytes, max_bytes: int = DEFAULT_LIMITS.max_turtle_store_bytes) -> str:
    """UTF-8 text of a Turtle member, refusing stores above the Turtle size limit.

    The limit applies to every store that gets parsed, including secondary
    stores that `aff4l:imports` names under any member name.
    """
    if len(data) > max_bytes:
        raise TurtleSyntaxError(
            f"the store is {len(data)} bytes, above the {max_bytes}-byte Turtle store limit", 1, 1
        )
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise TurtleSyntaxError("member is not valid UTF-8", 1, error.start + 1) from error


_NUMBER_PATTERNS: Final = {
    LiteralKind.INTEGER: _INTEGER,
    LiteralKind.DECIMAL: _DECIMAL,
    LiteralKind.DOUBLE: _DOUBLE,
}


def encode_literal(literal: LiteralField, new_value: str) -> str:
    """The token text that writes new_value in the same form as the literal."""
    if literal.kind is LiteralKind.STRING:
        quote = literal.quote
        body = new_value.replace("\\", "\\\\").replace(quote[0], "\\" + quote[0])
        if len(quote) == 1:
            body = body.replace("\n", "\\n").replace("\r", "\\r")
        return quote + body + quote
    if literal.kind is LiteralKind.BOOLEAN:
        if new_value not in {"true", "false"}:
            raise ValueError("a boolean literal takes 'true' or 'false'")
        return new_value
    if not re.fullmatch(_NUMBER_PATTERNS[literal.kind], new_value):
        raise ValueError(f"{new_value!r} is not a valid {literal.kind.value} literal")
    return new_value


def replace_literal(text: str, literal: LiteralField, new_value: str) -> str:
    """Return text with one literal's value replaced. Nothing else changes."""
    return (
        text[: literal.token_start] + encode_literal(literal, new_value) + text[literal.token_end :]
    )


def remove_object(document: TurtleDocument, literal: LiteralField) -> str:
    """Return the text with one triple removed, keeping the surrounding punctuation valid."""
    text = document.text
    block = document.blocks[literal.block]
    group = block.groups[literal.group]
    objects = group.objects
    if len(objects) > 1:
        if literal.position > 0:
            start, end = objects[literal.position - 1].end, objects[literal.position].end
        else:
            start, end = objects[0].start, objects[1].start
        return text[:start] + text[end:]
    if len(block.groups) > 1:
        if literal.group > 0:
            start = block.groups[literal.group - 1].objects[-1].end
            end = objects[-1].end
        else:
            start, end = group.predicate.start, block.groups[1].predicate.start
        return text[:start] + text[end:]
    end = block.end
    if text.startswith("\r\n", end):
        end += 2
    elif text.startswith("\n", end):
        end += 1
    start = block.start
    # Also drop one blank separator line before the block, if there is one.
    if text[:start].endswith("\n\n"):
        start -= 1
    return text[:start] + text[end:]


def string_literal(value: str) -> str:
    """A short double-quoted Turtle string literal."""
    escaped = (
        value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    )
    return f'"{escaped}"'
