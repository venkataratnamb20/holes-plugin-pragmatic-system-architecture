"""Unit tests for the deployment analyzer's line-oriented YAML reader."""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.deployment import (
    MAX_YAML_DEPTH,
    YMap,
    YScalar,
    YSeq,
    parse_yaml,
    y_entries,
    y_get,
    y_items,
    y_text,
)


def one(text: str) -> YMap:
    docs = parse_yaml(text)
    assert len(docs) == 1
    node = docs[0]
    assert isinstance(node, YMap)
    return node


def test_block_mapping_with_nested_values_and_lines() -> None:
    doc = one("a: 1\nb:\n  c: two\n  d: 'three'\n")
    assert y_text(y_get(doc, "a")) == "1"
    assert y_text(y_get(doc, "b", "c")) == "two"
    assert y_text(y_get(doc, "b", "d")) == "three"
    assert doc.line_of("b") == 2
    assert y_get(doc, "b", "c").line == 3  # type: ignore[union-attr]
    assert doc.line_of("missing") is None
    assert doc.keys() == ("a", "b")


def test_sequences_plain_nested_and_compact_mappings() -> None:
    doc = one(
        "items:\n"
        "  - one\n"
        "  - name: x\n"
        "    value: y\n"
        "  -\n"
        "    deep: z\n"
        "  - - inner\n"
        "  -\n"
        "same:\n"
        "- p\n"
        "- q\n"
    )
    items = y_items(y_get(doc, "items"))
    assert y_text(items[0]) == "one"
    assert y_text(y_get(items[1], "name")) == "x"
    assert y_text(y_get(items[1], "value")) == "y"
    assert y_text(y_get(items[2], "deep")) == "z"
    assert [y_text(i) for i in y_items(items[3])] == ["inner"]
    assert y_text(items[4]) is None
    assert [y_text(i) for i in y_items(y_get(doc, "same"))] == ["p", "q"]


def test_flow_collections_single_and_multi_line() -> None:
    doc = one(
        "labels: { app: inventory, tier: 'web' }\n"
        'branches: [main, "dev", ]\n'
        "nested: {a: [1, 2], b: {c: d}, e:, f}\n"
        "multi: [\n"
        "  x,\n"
        "  y\n"
        "]\n"
        'json: {"k":"v", q: *nothing}\n'
        "pairs: [a: b]\n"
        "empty: []\n"
        "open: [a, [b\n"
    )
    assert y_text(y_get(doc, "labels", "app")) == "inventory"
    assert y_text(y_get(doc, "labels", "tier")) == "web"
    assert [y_text(i) for i in y_items(y_get(doc, "branches"))] == ["main", "dev"]
    assert [y_text(i) for i in y_items(y_get(doc, "nested", "a"))] == ["1", "2"]
    assert y_text(y_get(doc, "nested", "b", "c")) == "d"
    assert y_text(y_get(doc, "nested", "e")) is None
    assert y_text(y_get(doc, "nested", "f")) is None
    assert [y_text(i) for i in y_items(y_get(doc, "multi"))] == ["x", "y"]
    assert y_text(y_get(doc, "json", "k")) == "v"
    assert y_text(y_get(doc, "json", "q")) is None
    assert y_text(y_items(y_get(doc, "pairs"))[0]) == "a"
    assert y_items(y_get(doc, "empty")) == ()
    assert len(y_items(y_get(doc, "open"))) == 2


def test_flow_unterminated_quote_and_alias() -> None:
    doc = one("base: &b {x: 1}\nuse: [*b, 'open\n")
    used = y_items(y_get(doc, "use"))
    assert y_text(y_get(used[0], "x")) == "1"
    assert y_text(used[1]) == "open"


def test_anchors_aliases_and_merge_keys() -> None:
    doc = one(
        "x-env: &env\n"
        "  A: 1\n"
        "  B: 2\n"
        "svc1:\n"
        "  environment: *env\n"
        "svc2:\n"
        "  <<: *env\n"
        "  B: override\n"
        "svc3:\n"
        "  <<: [*env, *missing]\n"
        "list:\n"
        "  - &item hello\n"
        "  - *item\n"
        "tagged: !Ref &t value\n"
        "again: *t\n"
        "unknown: *nope\n"
    )
    assert y_text(y_get(doc, "svc1", "environment", "A")) == "1"
    assert y_text(y_get(doc, "svc2", "A")) == "1"
    assert y_text(y_get(doc, "svc2", "B")) == "override"
    assert y_text(y_get(doc, "svc3", "B")) == "2"
    assert [y_text(i) for i in y_items(y_get(doc, "list"))] == ["hello", "hello"]
    assert y_text(y_get(doc, "tagged")) == "value"
    assert y_text(y_get(doc, "again")) == "value"
    assert y_text(y_get(doc, "unknown")) is None
    merged = y_get(doc, "svc2")
    assert isinstance(merged, YMap)
    assert merged.line_of("A") == 2


def test_block_scalars_literal_and_folded() -> None:
    doc = one(
        "run: |\n  echo one\n\n  echo # not a comment\nfolded: >-\n  a\n  b\nempty: |\nnext: 1\n"
    )
    assert y_text(y_get(doc, "run")) == "echo one\n\necho # not a comment"
    assert y_text(y_get(doc, "folded")) == "a b"
    assert y_text(y_get(doc, "empty")) is None
    assert y_text(y_get(doc, "next")) == "1"


def test_comments_quotes_and_escapes() -> None:
    doc = one(
        "# leading comment\n"
        "a: value # trailing\n"
        'b: "x # y"  # real\n'
        "c: 'it''s'\n"
        'd: "tab\\tnew\\"q\\x"\n'
        "e: it's # apostrophe in plain\n"
        "f: url#anchor\n"
        "'quoted key': 1\n"
        '"dq key" : 2\n'
        "g: ~\n"
        "h: null\n"
        "i:\n"
    )
    assert y_text(y_get(doc, "a")) == "value"
    assert y_text(y_get(doc, "b")) == "x # y"
    assert y_text(y_get(doc, "c")) == "it's"
    assert y_text(y_get(doc, "d")) == 'tab\tnew"qx'
    assert y_text(y_get(doc, "e")) == "it's"
    assert y_text(y_get(doc, "f")) == "url#anchor"
    assert y_text(y_get(doc, "quoted key")) == "1"
    assert y_text(y_get(doc, "dq key")) == "2"
    assert y_text(y_get(doc, "g")) is None
    assert y_text(y_get(doc, "h")) is None
    assert y_text(y_get(doc, "i")) is None


def test_comment_stripping_inside_escaped_quotes() -> None:
    doc = one("x: \"a\\\"b # c\" # d\ny: 'it''s # x' # z\nz: {a:\n")
    assert y_text(y_get(doc, "x")) == 'a"b # c'
    assert y_text(y_get(doc, "y")) == "it's # x"
    assert y_text(y_get(doc, "z", "a")) is None


def test_multi_line_plain_and_quoted_scalars() -> None:
    doc = one(
        "plain: first\n"
        "  second\n"
        "\n"
        "  third\n"
        'quoted: "one\n'
        '  two"\n'
        "never: 'unterminated\n"
        "  still\n"
        "last: 1\n"
    )
    assert y_text(y_get(doc, "plain")) == "first second third"
    assert y_text(y_get(doc, "quoted")) == "one two"
    assert y_text(y_get(doc, "never")) == "unterminated still"
    assert y_text(y_get(doc, "last")) == "1"


def test_documents_directives_and_end_markers() -> None:
    docs = parse_yaml(
        "%YAML 1.2\n---\nkind: A\n---\n# only a comment\n--- !tag\nkind: B\n...\nkind: C\n"
    )
    assert [y_text(y_get(d, "kind")) for d in docs] == ["A", "B", "C"]
    assert parse_yaml("") == ()
    assert parse_yaml("---\n---\n") == ()


def test_crlf_and_line_numbers_follow_newlines() -> None:
    doc = one("a: 1\r\nb:\r\n  - x\r\n")
    assert doc.line_of("b") == 2
    assert y_items(y_get(doc, "b"))[0].line == 3


def test_scalar_and_sequence_documents() -> None:
    assert y_text(parse_yaml("just text\nmore text\n")[0]) == "just text more text"
    seq = parse_yaml("- a\n- b\n")[0]
    assert isinstance(seq, YSeq)
    assert [y_text(i) for i in seq.items] == ["a", "b"]
    assert y_text(parse_yaml("|\n  block\n")[0]) == "block"
    assert y_text(parse_yaml("&a\n")[0]) is None


def test_stray_lines_are_skipped_without_losing_structure() -> None:
    doc = one(
        "apiVersion: v1\n"
        "{{- if .Values.enabled }}\n"
        "kind: Deployment\n"
        "    over: indented\n"
        "metadata:\n"
        "  name: x\n"
        " odd: 1\n"
        "spec: {}\n"
        "- trailing item\n"
    )
    assert y_text(y_get(doc, "kind")) == "Deployment"
    assert y_text(y_get(doc, "metadata", "name")) == "x"
    assert isinstance(y_get(doc, "spec"), YMap)


def test_sequence_ends_on_odd_indentation() -> None:
    doc = one("a:\n  - x: 1\n   y: 2\n  - z\nb: 3\n")
    assert y_text(y_get(doc, "b")) == "3"


def test_duplicate_keys_last_wins() -> None:
    doc = one("updates: 1\nupdates: 2\n")
    assert y_text(y_get(doc, "updates")) == "2"
    assert y_entries(doc)[0] == ("updates", y_entries(doc)[0][1])


def test_depth_cap_stops_recursion() -> None:
    text = "".join(" " * i + f"k{i}:\n" for i in range(MAX_YAML_DEPTH * 3))
    doc = one(text)
    node: object = doc
    depth = 0
    while isinstance(node, YMap) and node.entries:
        node = node.entries[0][1]
        depth += 1
    assert depth <= MAX_YAML_DEPTH + 2
    flow = "x: " + "[" * (MAX_YAML_DEPTH * 3) + "\n"
    assert isinstance(one(flow), YMap)


def test_accessors_tolerate_wrong_types() -> None:
    doc = one("a: [1]\nb: text\n")
    assert y_get(None, "a") is None
    assert y_get(doc, "b", "deeper") is None
    assert y_items(y_get(doc, "b")) == ()
    assert y_entries(y_get(doc, "a")) == ()
    assert y_text(doc) is None
    assert y_get(doc) is doc


@pytest.mark.parametrize(
    ("line", "key"),
    [
        ("image: postgres:16-alpine", "image"),
        ("url: http://inventory:3001", "url"),
        ('- run: echo "a: b"', None),
        ("time: 12:30", "time"),
    ],
)
def test_keys_split_on_colon_space(line: str, key: str | None) -> None:
    node = parse_yaml(line + "\n")[0]
    if key is None:
        assert isinstance(node, YSeq)
        assert y_text(y_get(node.items[0], "run")) == 'echo "a: b"'
    else:
        assert isinstance(node, YMap)
        assert node.keys() == (key,)


def test_scalar_values_never_become_keys() -> None:
    seq = parse_yaml('- http://x:1\n- "a: b"\n- 8000:8000\n- -dash: 1\n')[0]
    assert isinstance(seq, YSeq)
    assert [y_text(i) for i in seq.items[:3]] == ["http://x:1", "a: b", "8000:8000"]
    assert isinstance(seq.items[3], YMap)


def test_scalar_node_identity() -> None:
    assert YScalar("x", 1) == YScalar("x", 1)
