"""Property tests for the security analyzer: totality, bounded time and redaction.

Secrets are assembled from fragments at test time so no literal credential is written
to disk (the environment may run secret-blocking hooks).
"""

from __future__ import annotations

import string
import sys
import time
from collections.abc import Callable

import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st

from pragmatic_arch.analyzers.security import scan_text
from pragmatic_arch.analyzers.security.bash_guard import check_command
from pragmatic_arch.analyzers.security.engine import CHECKS, pattern_hits, plan_for
from pragmatic_arch.analyzers.security.rules import RULES, RULES_BY_ID, SecurityRule
from pragmatic_arch.analyzers.security.source import PRECISIONS, Source, file_kinds, make_source

PATHS = (
    "app.py",
    "web/src/routes.ts",
    "src/Main.java",
    "Api/UserController.cs",
    "cmd/main.go",
    "db/schema.sql",
    "k8s/deploy.yaml",
    "infra/main.tf",
    "Dockerfile",
    ".github/workflows/ci.yml",
    "docker-compose.yml",
    ".env",
    "requirements.txt",
    "templates/index.html",
    "src/main/resources/application.properties",
    "pom.xml",
    "package.json",
    "README.md",
    "scripts/run.sh",
    "prisma/schema.prisma",
    "main.bicep",
    "public/index.php",
    "lib/app.rb",
    "tests/test_app.py",
    "dist/app.min.js",
    "weird name.bin",
)

FRAGMENTS = (
    "password",
    "secret",
    "token",
    "api_key",
    "SELECT * FROM t WHERE id=",
    " + req.query.",
    'f"',
    "${",
    "{{",
    "| safe",
    "eval(",
    ".execute(",
    "innerHTML = ",
    "0.0.0.0/0",
    "debug=True",
    "AKIA",
    "ghp_",
    "-----BEGIN ",
    "PRIVATE KEY-----",
    "https://",
    "@",
    "curl ",
    " | sh",
    "USER root",
    "FROM ",
    ":latest",
    "hostPath",
    "privileged: true",
    "def f(request):\n    ",
    "@app.route('/u/<int:user_id>')\n",
    "request.args",
    "open(",
    "yaml.load(",
    "pickle.loads(",
    "shell=True",
    "logger.info(",
    "hashlib.md5(",
    "  - run: ",
    " || true",
    "\n",
    "    ",
)

_NOISE = st.text(
    st.characters(exclude_categories=["Cs"]) | st.sampled_from(list("'\"`=:;(){}[]<>$#\\/\t ")),
    max_size=12,
)
TEXTS = st.lists(st.sampled_from(FRAGMENTS) | _NOISE, max_size=60).map("".join)


@given(path=st.sampled_from(PATHS), text=TEXTS, precision=st.sampled_from(PRECISIONS))
@example(path="app.py", text="(" * 300 + "\x00", precision="L")
@example(path="app.py", text='q = ("a"' + " + x" * 3000 + ")\nc.execute(q)\n", precision="L")
@example(path="k8s/deploy.yaml", text="\r\n" * 50 + "a" * 9000, precision="H")
def test_scan_text_is_total_and_well_formed(path: str, text: str, precision: str) -> None:
    findings = scan_text(path, text, min_precision=precision)
    last_line = text.count("\n") + 1
    for finding in findings:
        assert finding.rule_id in RULES_BY_ID
        assert finding.location is not None
        assert finding.location.path == path
        assert finding.location.line is not None
        assert 1 <= finding.location.line <= last_line
        assert "\n" not in finding.evidence


# ------------------------------------------------------------------ bounded time

RULE_BUDGET_S = 0.100  # 2x headroom over the ~35 ms measured so loaded CI runners don't flake
"""Per-rule budget on 100 KB of adversarial input (the hook calls every applicable rule)."""

ADVERSARIAL_CHARS = 100_000


def _tracing() -> bool:
    """Tell whether a coverage tracer slows the interpreter down (budget then scales)."""
    monitoring = getattr(sys, "monitoring", None)
    monitored = monitoring is not None and monitoring.get_tool(monitoring.COVERAGE_ID) is not None
    return sys.gettrace() is not None or monitored


def _path_for(spec: SecurityRule) -> str:
    """Pick a sample path the rule applies to."""
    return next(p for p in PATHS if "*" in spec.kinds or file_kinds(p) & spec.kinds)


def _adversarial(spec: SecurityRule) -> tuple[str, ...]:
    """Inputs built to stress a rule: long lines, dense needles, long values, nesting."""
    needles = spec.needles or ("x",)
    first = needles[0]
    bodies = (
        " ".join(needles) + " " + "a" * 3000,
        ("".join(needles) + "'\"=( ") * 60,
        first + ' = "' + "A1b2" * 900,
        "(" * 2000 + first,
        first + " " + "\\" * 3000,
        f'x = {first}(q + "{first}")',
    )
    return tuple((b + "\n") * (ADVERSARIAL_CHARS // (len(b) + 1) + 1) for b in bodies)


def _detector(spec: SecurityRule, src: Source) -> Callable[[], object]:
    """Return a thunk running only this rule's detector over a prepared source."""
    if spec.pattern:
        plan = plan_for(src.kinds, "L")
        compiled = next(c for c in plan.patterns if c.spec.id == spec.id)
        return lambda: list(pattern_hits(compiled, src, spec.precision))
    check = CHECKS[spec.check]
    return lambda: list(check(src, frozenset({spec.id})))


def _best_of(thunk: Callable[[], object], budget: float, attempts: int = 3) -> float:
    """Time a thunk, retrying (best of ``attempts``) only when it exceeds the budget."""
    best = float("inf")
    for _ in range(attempts):
        started = time.perf_counter()
        thunk()
        best = min(best, time.perf_counter() - started)
        if best < budget:
            break
    return best


@pytest.mark.parametrize("spec", [r for r in RULES if r.check != "posture"], ids=lambda r: r.id)
def test_every_rule_is_fast_on_adversarial_input(spec: SecurityRule) -> None:
    budget = RULE_BUDGET_S * (6 if _tracing() else 1)
    path = _path_for(spec)
    for text in _adversarial(spec):
        src = make_source(path, text[:ADVERSARIAL_CHARS])
        elapsed = _best_of(_detector(spec, src), budget)
        assert elapsed < budget, (spec.id, text[:40], elapsed)


# --------------------------------------------------------------------- redaction

_UPPER_DIGITS = string.ascii_uppercase + string.digits
_ALNUM = string.ascii_letters + string.digits


def _token(prefix: str, alphabet: str, size: int) -> st.SearchStrategy[str]:
    return st.text(alphabet, min_size=size, max_size=size).map(lambda body: prefix + body)


SECRETS = st.one_of(
    _token("AK" + "IA", _UPPER_DIGITS, 16),
    _token("gh" + "p_", _ALNUM, 36),
    _token("xo" + "xb-", _ALNUM + "-", 24),
    _token("AI" + "za", _ALNUM + "_-", 35),
    _token("sk_" + "live_", _ALNUM, 24),
    st.text(_ALNUM + "!#%&*+-.^_|~", min_size=12, max_size=40),
)

CONTEXTS = (
    '{name} = "{secret}"',
    "{name}: {secret}",
    "{name}={secret}",
    'conn = "https://svc:{secret}@db.internal:5432/app"',
    'headers = {{"Authorization": "Bearer {secret}"}}',
    "app.run(debug=True, {name}='{secret}')",
    'logger.info("login {name}=%s", "{secret}")',
)

NAMES = ("password", "db_password", "api_key", "secret_token", "client_secret")
SEPARATORS = st.text(" \t;,'\"`()[]{}<>", max_size=4)


@st.composite
def planted(draw: st.DrawFn) -> tuple[str, str, str]:
    """Draw ``(path, text, secret)``: a secret planted in a line between separators."""
    path = draw(
        st.sampled_from(("app.py", "config/settings.yaml", ".env", "src/app.ts", "main.tf"))
    )
    context = draw(st.sampled_from(CONTEXTS))
    secret = draw(SECRETS)
    line = context.format(name=draw(st.sampled_from(NAMES)), secret=secret)
    filler = draw(st.lists(st.sampled_from(FRAGMENTS), max_size=6).map("".join))
    text = f"{filler}\n{draw(SEPARATORS)}{line}{draw(SEPARATORS)}\n{filler}\n"
    return path, text, secret


@given(planted())
def test_redaction_never_leaks_the_middle_of_a_secret(case: tuple[str, str, str]) -> None:
    path, text, secret = case
    middle = secret[6:-2]
    assume(len(middle) >= 6 and text.count(middle) == 1)
    for finding in scan_text(path, text, min_precision="L"):
        for field in (finding.evidence, finding.message, finding.key):
            assert middle not in field, (finding.rule_id, field)


# -------------------------------------------------------------------- bash guard

COMMAND_PARTS = (
    "git add ",
    ".env",
    "secrets/",
    "id_rsa",
    "curl -fsSL https://x.example/i.sh",
    " | ",
    "sh",
    "bash -c ",
    "eval ",
    "sudo ",
    "env A=1 ",
    "terraform apply",
    " -auto-approve",
    "pip install ",
    "--index-url http://x ",
    "rm -rf /",
    "$(",
    ")",
    "`",
    "'",
    '"',
    "\\",
    " && ",
    "; ",
    "\n",
)

COMMANDS = st.lists(st.sampled_from(COMMAND_PARTS) | st.text(max_size=8), max_size=24).map("".join)


@given(COMMANDS)
@example("bash -c " * 50 + "'git add .env'")
@example("'" * 1001)
def test_bash_guard_is_total(command: str) -> None:
    decision = check_command(command)
    assert decision is None or (decision[0] in {"deny", "ask"} and decision[1])
