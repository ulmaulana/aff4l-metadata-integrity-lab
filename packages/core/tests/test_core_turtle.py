import pytest

from coverage_core.errors import TurtleSyntaxError
from coverage_core.turtle import (
    LiteralKind,
    TokenKind,
    decode,
    encode_literal,
    parse,
    remove_object,
    replace_literal,
    string_literal,
    tokenize,
)

DOC = """@prefix aff4: <http://aff4.org/Schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
# a comment with "quotes"
<aff4://v> a aff4:ZipVolume ;
    aff4:stored "name.aff4l" ;
    aff4:size "23"^^xsd:long , 42 ;
    aff4:flag true .

<aff4://v/information.turtle>
    aff4:hash "aa"^^aff4:SHA256 ;
    aff4:hash "bb"^^aff4:SHA512 .
"""


def test_tokenize_skips_nothing_and_covers_text() -> None:
    tokens = tokenize(DOC)
    assert "".join(t.text for t in tokens) == DOC
    assert {TokenKind.COMMENT, TokenKind.IRI, TokenKind.STRING, TokenKind.PNAME} <= {
        t.kind for t in tokens
    }


def test_fields_carry_subject_predicate_and_position() -> None:
    fields = parse(DOC).fields()
    assert [(f.value, f.kind) for f in fields] == [
        ("name.aff4l", LiteralKind.STRING),
        ("23", LiteralKind.STRING),
        ("42", LiteralKind.INTEGER),
        ("true", LiteralKind.BOOLEAN),
        ("aa", LiteralKind.STRING),
        ("bb", LiteralKind.STRING),
    ]
    stored = fields[0]
    assert stored.subject == "aff4://v"
    assert stored.predicate == "http://aff4.org/Schema#stored"
    assert stored.line == 5
    assert fields[1].datatype == "http://www.w3.org/2001/XMLSchema#long"
    assert fields[4].datatype == "http://aff4.org/Schema#SHA256"


def test_prefixes_and_subjects() -> None:
    document = parse(DOC)
    assert document.prefixes["aff4"] == "http://aff4.org/Schema#"
    assert document.subjects() == ["aff4://v", "aff4://v/information.turtle"]


def test_escaped_local_name_expands() -> None:
    text = '@prefix : <aff4://v> .\n:\\/information.turtle <http://p> "x" .\n'
    assert parse(text).fields()[0].subject == "aff4://v/information.turtle"


def test_draft_example_form_is_rejected() -> None:
    text = '@prefix : <aff4://v> .\n:/information.turtle <http://p> "x" .\n'
    with pytest.raises(TurtleSyntaxError):
        parse(text)


def test_replace_literal_changes_only_that_token() -> None:
    field = parse(DOC).fields()[0]
    edited = replace_literal(DOC, field, 'new "value"')
    assert edited.replace('"new \\"value\\""', '"name.aff4l"') == DOC
    assert parse(edited).fields()[0].value == 'new "value"'


def test_encode_literal_forms() -> None:
    fields = parse(DOC).fields()
    assert encode_literal(fields[0], "a\nb\\") == '"a\\nb\\\\"'
    assert encode_literal(fields[2], "7") == "7"
    assert encode_literal(fields[3], "false") == "false"
    with pytest.raises(ValueError):
        encode_literal(fields[2], "seven")
    with pytest.raises(ValueError):
        encode_literal(fields[3], "yes")


def test_long_strings_and_language_tags() -> None:
    text = '<s> <p> """multi\nline "quoted" """ , \'single\'@en .\n'
    fields = parse(text).fields()
    assert fields[0].value == 'multi\nline "quoted" '
    assert fields[0].quote == '"""'
    assert fields[1].language == "en"
    replaced = replace_literal(text, fields[0], 'a"b')
    assert parse(replaced).fields()[0].value == 'a"b'


def test_unicode_escapes_decode() -> None:
    text = '<s> <p> "caf\\u00e9 \\U0001F600" .\n'
    assert parse(text).fields()[0].value == "café \U0001f600"


def test_remove_object_from_comma_list() -> None:
    text = '<s> <p> "a" , "b" , "c" .\n'
    document = parse(text)
    assert remove_object(document, document.fields()[1]) == '<s> <p> "a" , "c" .\n'
    assert remove_object(document, document.fields()[0]) == '<s> <p> "b" , "c" .\n'


def test_remove_object_from_predicate_groups() -> None:
    document = parse(DOC)
    hashes = [f for f in document.fields() if f.value in {"aa", "bb"}]
    without_last = remove_object(document, hashes[1])
    assert '"bb"' not in without_last
    assert '"aa"^^aff4:SHA256 .' in without_last
    without_first = remove_object(parse(DOC), hashes[0])
    assert '"aa"' not in without_first
    assert [f.value for f in parse(without_first).fields()][-1] == "bb"


def test_remove_only_triple_removes_block() -> None:
    text = '<a> <p> "1" .\n\n<b> <p> "2" .\n'
    document = parse(text)
    assert remove_object(document, document.fields()[1]) == '<a> <p> "1" .\n'


def test_nested_structures_are_opaque() -> None:
    text = '<s> <p> [ <q> "inner" ] , ( "x" "y" ) , "outer" .\n'
    assert [f.value for f in parse(text).fields()] == ["outer"]


def test_sparql_style_directives() -> None:
    text = 'PREFIX ex: <http://ex/>\nBASE <http://base/>\nex:s ex:p "v" .\n'
    assert parse(text).fields()[0].predicate == "http://ex/p"


@pytest.mark.parametrize(
    "text",
    [
        '<s> <p> "unterminated .\n',
        "<s> <p> .\n",
        '<s> <p> "v"\n',
        "@prefix ex <http://ex/> .\n",
        "<s> .\n",
        '"literal" <p> <o> .\n',
    ],
)
def test_syntax_errors(text: str) -> None:
    with pytest.raises(TurtleSyntaxError):
        parse(text)


def test_decode_rejects_invalid_utf8() -> None:
    with pytest.raises(TurtleSyntaxError):
        decode(b"\xff\xfe")
    assert decode("é".encode()) == "é"


def test_string_literal_escapes() -> None:
    assert string_literal('a"b\\c\nd') == '"a\\"b\\\\c\\nd"'
