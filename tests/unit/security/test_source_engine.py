"""Unit tests for the scanner vocabulary (source.py) and the engine (engine.py)."""

from __future__ import annotations

import doctest
import importlib

import pytest

from pragmatic_arch.analyzers.security.engine import (
    CHECKS,
    block_text,
    call_arguments,
    evidence,
    exposed_port,
    gate,
    is_minified,
    plan_for,
    port_ranges,
    precision_rank,
    scan,
    to_findings,
)
from pragmatic_arch.analyzers.security.rules import RULES_BY_ID
from pragmatic_arch.analyzers.security.source import (
    MAX_LINE_CHARS,
    MAX_SCAN_CHARS,
    MAX_WINDOWS,
    WINDOW_OVERLAP,
    Hit,
    ascii_lower,
    evidence_window,
    file_kinds,
    make_source,
    path_context,
    snippet,
    windows,
)


def ids(path: str, text: str, precision: str = "L") -> list[str]:
    return [f.rule_id for f in scan(path, text, min_precision=precision)]


# ------------------------------------------------------------------------- source.py


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("package-lock.json", set()),
        ("web/app.min.js", set()),
        ("Makefile", {"shell"}),
        ("docker-compose.override.yml", {"yaml", "compose"}),
        (".circleci/config.yml", {"yaml", "ci"}),
        ("azure-pipelines.yml", {"yaml", "ci"}),
        ("Jenkinsfile", {"ci"}),
        (".env.production", {"env", "config"}),
        ("requirements-dev.txt", {"requirements"}),
        ("NOTES", {"text"}),
        ("src/App.vue", {"html", "js"}),
        ("pip.conf", {"config"}),
        ("docs/guide.md", {"docs"}),
    ],
)
def test_file_kinds_classifies_paths(path: str, expected: set[str]) -> None:
    assert file_kinds(path) == frozenset(expected)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/fixtures/k.py", {"test", "fixture", "allowlist"}),
        ("src/user_test.go", {"test"}),
        ("examples/demo/app.py", {"example"}),
        (".env.example", {"example", "allowlist"}),
        ("config.sample", {"example", "allowlist"}),
        ("deploy/docker-compose.yml", {"dev"}),
        ("settings/local.py", {"dev"}),
        ("docs/setup.txt", {"docs"}),
        ("src/app.py", set()),
    ],
)
def test_path_context_describes_location(path: str, expected: set[str]) -> None:
    assert path_context(path) == frozenset(expected)


def test_ascii_lower_keeps_offsets_for_length_changing_characters() -> None:
    text = "İSTANBUL"  # dotted capital I lowercases to two code points
    lowered = ascii_lower(text)
    assert len(lowered) == len(text)
    assert lowered.endswith("stanbul")


def test_source_helpers_handle_edges() -> None:
    src = make_source("a.py", "first\r\nsecond needle")
    assert src.lines == ("first", "second needle")
    assert src.line(0) == ""
    assert src.line(9) == ""
    assert src.line_at(-5) == 1
    assert src.has_any(())
    assert src.lines_with(()) == [1, 2]
    assert src.lines_with(("needle",)) == [2]
    assert src.is_comment(1) is False


def test_is_comment_depends_on_kind() -> None:
    assert make_source("a.py", "# note").is_comment(1)
    assert not make_source("a.json", "# note").is_comment(1)


def test_make_source_truncates_huge_text() -> None:
    src = make_source("a.txt", "x" * (MAX_SCAN_CHARS + 10))
    assert len(src.text) == MAX_SCAN_CHARS


def test_windows_cover_long_lines_with_overlap_and_a_cap() -> None:
    assert list(windows("short")) == [(0, "short")]
    step = MAX_LINE_CHARS - WINDOW_OVERLAP
    long = "y" * (MAX_LINE_CHARS + 10)
    assert [offset for offset, _ in windows(long)] == [0, step]
    huge = "z" * (MAX_WINDOWS * step * 2)
    assert len(list(windows(huge))) == MAX_WINDOWS


def test_evidence_window_and_snippet() -> None:
    assert evidence_window("short", (0, 2)) == ("short", (0, 2))
    line = "a" * 1000 + "MATCH" + "b" * 1000
    region, span = evidence_window(line, (1000, 1005))
    assert region[span[0] : span[1]] == "MATCH"
    assert len(region) < len(line)
    assert snippet("  tidy  ") == "tidy"
    assert "MATCH" in snippet(line, (1000, 1005))
    assert len(snippet(line, (1000, 1005))) < 300


# ------------------------------------------------------------------------- engine.py


def test_precision_rank_rejects_unknown_tiers() -> None:
    assert precision_rank("M") == 2
    with pytest.raises(ValueError, match="min_precision"):
        precision_rank("X")
    with pytest.raises(ValueError, match="min_precision"):
        scan("a.py", "x", min_precision="high")


def test_plan_is_cached_and_respects_the_floor() -> None:
    assert plan_for(frozenset({"python"}), "H") is plan_for(frozenset({"python"}), "H")
    high = {c.spec.id for c in plan_for(frozenset({"js"}), "H").patterns}
    low = {c.spec.id for c in plan_for(frozenset({"js"}), "L").patterns}
    assert "SEC-DOS-005" in low - high


def test_files_without_kinds_are_not_scanned() -> None:
    assert scan("yarn.lock", "curl x | sh") == ()


def test_gates_paths_contexts_and_downgrades() -> None:
    settings = RULES_BY_ID["SEC-INFRA-009"]
    assert gate(settings, make_source("app/views.py", "DEBUG = True")) is None
    assert gate(settings, make_source("tests/settings.py", "DEBUG = True")) is None
    assert gate(RULES_BY_ID["SEC-DOS-001"], make_source("p.json", '"Principal": "*"')) is None
    sanitized = "import DOMPurify from 'dompurify';\nel.innerHTML = html;\n"
    finding = scan("ui.js", sanitized)[0]
    assert (finding.rule_id, finding.confidence) == ("SEC-XSS-001", "medium")
    jquery = "import sanitizeHtml from 'sanitize-html';\n$('#x').html(data);\n"
    assert [(f.rule_id, f.confidence) for f in scan("ui.js", jquery)] == [("SEC-XSS-004", "low")]


def test_pattern_rules_skip_comments_and_search_long_lines() -> None:
    assert ids("c.py", "# requests.get(u, verify=False)\n") == []
    far = "x = 1; " * 1000 + "requests.get(u, verify=False)"
    assert ids("c.py", far) == ["SEC-INFRA-013"]


def test_once_per_file_rules_report_a_single_line() -> None:
    text = "- uses: a/b@v1\n- uses: c/d@v2\n"
    assert ids(".github/workflows/x.yml", text).count("SEC-SUPPLY-002") == 1


def test_minified_bundles_only_get_secret_detection() -> None:
    bundle = ("var a=1;el.innerHTML=b;eval(c);" * 20 + "\n") * 5
    assert is_minified(make_source("static/vendor.js", bundle))
    assert ids("static/vendor.js", bundle) == []
    assert not is_minified(make_source("a.py", "x" * 900 + "\n" * 3))


def test_js_sql_template_edge_cases() -> None:
    assert ids("r.ts", "// db.query(`SELECT ${x}`)\n") == []
    assert ids("r.ts", "db.query(sql, [x]);\n") == []
    assert ids("r.ts", "client.query(`query { user(id: ${id}) }`);\n") == []
    assert ids("r.ts", "db.query(`SELECT * FROM t WHERE a = 1`);\n") == []
    assert ids("r.ts", "db.query(`SELECT * FROM t WHERE a = ${a}") == ["SEC-SQLI-002"]


def test_log_tier_a_covers_languages_and_skips_comments() -> None:
    assert ids("P.java", 'log.info("card {}", cardNumber);\n') == ["SEC-LOG-004"]
    assert ids("P.cs", '_logger.LogInformation("Token {Token}", t);\n') == ["SEC-LOG-004"]
    assert ids("p.go", 'log.Printf("password %s", password)\n') == ["SEC-LOG-004"]
    assert ids("p.ts", "// console.log(password)\n") == []
    assert ids("p.ts", "const log = password;\n") == []
    assert ids("p.ts", 'console.log("ok", `user ${user.name}`);\n') == []


def test_call_arguments_stops_at_the_matching_parenthesis_or_the_bound() -> None:
    assert call_arguments("f(a, (b), c) + d", 2) == "a, (b), c"
    assert len(call_arguments("f(" + "x" * 2000, 2)) == 600


def test_js_idor_edge_cases() -> None:
    guarded = "router.get('/o/:id', requireAuth, (req, res) => res.json(f(req.params.id)));\n"
    assert "SEC-IDOR-002" not in ids("r.ts", guarded)
    no_param = "router.get('/o/:slug', (req, res) => res.json(f(req.params.slug)));\n"
    assert "SEC-IDOR-002" not in ids("r.ts", no_param)
    two = (
        "router.get('/a/:id', (req, res) => res.json(1));\n"
        "router.get('/b/:id', (req, res) => res.json(f(req.params.id)));\n"
    )
    assert [f.location.line for f in scan("r.ts", two) if f.location] == [2]


def test_docker_from_edge_cases() -> None:
    text = (
        "FROM --platform=linux/amd64 python:3.12 AS base\n"
        "FROM $BASE_IMAGE\n"
        "FROM alpine@sha256:abc\n"
        "FROM scratch\n"
        "FROM base\n"
        "FROM registry:5000/team/tool\n"
    )
    lines = [
        f.location.line if f.location else None
        for f in scan("Dockerfile", text)
        if f.rule_id == "SEC-SUPPLY-007"
    ]
    assert lines == [6]


def test_open_ports_in_hcl_blocks() -> None:
    azure = (
        'resource "azurerm_network_security_rule" "rdp" {\n  direction = "Inbound"\n'
        '  access = "Allow"\n  source_address_prefix = "*"\n  destination_port_range = "3389"\n}\n'
    )
    assert [f.key for f in scan("nsg.tf", azure)] == ["3389"]
    gcp = (
        'resource "google_compute_firewall" "ssh" {\n  allow {\n    ports = ["20-25"]\n  }\n'
        '  source_ranges = ["0.0.0.0/0"]\n}\n'
    )
    assert [f.key for f in scan("fw.tf", gcp)] == ["22"]
    egress = (
        'resource "aws_security_group_rule" "e" {\n  type = "egress"\n  protocol = "-1"\n'
        '  cidr_blocks = ["0.0.0.0/0"]\n}\n'
    )
    assert scan("sg.tf", egress) == ()
    private = 'ingress {\n  from_port = 22\n  to_port = 22\n  cidr_blocks = ["10.0.0.0/8"]\n}\n'
    assert scan("sg.tf", private) == ()
    wildcard = (
        'security_rule {\n  destination_port_range = "*"\n  source_address_prefix = "Internet"\n}\n'
    )
    assert [f.key for f in scan("nsg.tf", wildcard)] == ["22"]


def test_open_ports_in_cloudformation() -> None:
    yaml = "Ingress:\n  - FromPort: 3306\n    ToPort: 3306\n    CidrIp: 0.0.0.0/0\n"
    assert [f.key for f in scan("stack.yaml", yaml)] == ["3306"]
    web = "Ingress:\n  - FromPort: 443\n    ToPort: 443\n    CidrIp: 0.0.0.0/0\n"
    assert scan("stack.yaml", web) == ()
    assert scan("stack.yaml", "Ingress:\n  - CidrIp: 0.0.0.0/0\n") == ()


def test_port_helpers() -> None:
    assert port_ranges('protocol = "all"') == [(0, 65535)]
    assert port_ranges('ports = ["80", "8000-8100"]') == [(80, 80), (8000, 8100)]
    assert exposed_port([(80, 80)]) is None
    assert exposed_port([(6000, 6500)]) == 6379
    assert block_text("x { a { b } } y", 2) == "{ a { b } }"
    assert block_text("{ never closed", 0) == "{ never closed"


def test_ci_nonblocking_needs_a_scanner_in_the_step() -> None:
    assert ids(".github/workflows/s.yml", "      - run: snyk test || true\n") == ["SEC-INFRA-014"]
    assert ids(".github/workflows/s.yml", "      - run: make || true\n") == []


def test_evidence_masks_secrets_before_cutting_long_lines() -> None:
    secret = "Wh1sk" + "ers&Paws2019Zq"
    line = "x = 1; " * 200 + f'password = "{secret}"; ' + "requests.get(u, verify=False)"
    src = make_source("c.py", line)
    text = evidence(src, Hit("SEC-INFRA-013", 1, span=(len(line) - 10, len(line))))
    assert secret[2:] not in text
    assert "verify=False" in text


def test_to_findings_filters_precision_and_duplicates() -> None:
    src = make_source("a.py", "app.run(debug=True)\n")
    hits = [
        Hit("SEC-INFRA-010", 1),
        Hit("SEC-INFRA-010", 1),
        Hit("SEC-IDOR-001", 1, precision="L"),
    ]
    assert [f.rule_id for f in to_findings(src, hits, 3)] == ["SEC-INFRA-010"]
    assert len(to_findings(src, hits, 1)) == 2


def test_every_check_id_is_registered() -> None:
    used = {r.check for r in RULES_BY_ID.values() if r.check and r.check != "posture"}
    assert used == set(CHECKS)


@pytest.mark.parametrize(
    "module",
    ["source", "rules", "secrets", "python_ast", "engine", "posture", "bash_guard", ""],
)
def test_module_doctests_pass(module: str) -> None:
    name = "pragmatic_arch.analyzers.security" + (f".{module}" if module else "")
    result = doctest.testmod(importlib.import_module(name), optionflags=doctest.ELLIPSIS)
    assert result.failed == 0
