r"""Repository-level security posture checks (Book Step 8 D7, D10, D12; SPEC v1.1 E).

These checks need the whole snapshot rather than one file:

* ``SEC-SUPPLY-010`` no Dependabot/Renovate while dependency manifests or GitHub Actions
  workflows exist (the book's explicit supply-chain recommendation; LOW when no manifest
  declares a runtime dependency); ``SEC-SUPPLY-011`` ecosystems Dependabot misses;
* ``SEC-SUPPLY-012`` a ``package.json`` with dependencies and no lockfile in its own or an
  ancestor directory (reported once, at the top-most such manifest);
* ``SEC-SUPPLY-013`` unpinned Python requirements and no Python lockfile;
* ``SEC-SUPPLY-014`` dependencies floating on ``*``/``latest`` (workspace packages excluded);
* ``SEC-SUPPLY-015`` CI without a dependency scan; ``SEC-OTHER-014`` CI without SAST or
  secret scanning; ``SEC-INFRA-015`` IaC without an analyzer in CI (the book's main
  misconfiguration remedy);
* ``SEC-SECRET-014`` an ``.env`` with real values that is tracked (H) or merely not
  ignored (M); ``SEC-SECRET-015`` ``.gitignore`` not excluding ``.env`` files;
* ``SEC-INFRA-016`` a Dockerfile whose final stage runs as root; ``SEC-INFRA-017``
  ``COPY . .`` without a ``.dockerignore``;
* ``SEC-DOS-009`` a web application with no rate-limiting signal anywhere.

All functions are pure over the snapshot (reads go through ``snap.read``); the only
side-effect edge is the optional git runner used to tell tracked from untracked files.

Examples:
    >>> from pragmatic_arch.core.fs import snapshot_from_texts
    >>> snap = snapshot_from_texts({"requirements.txt": "flask\n"})
    >>> sorted({f.rule_id for f in posture_findings(snap, None)})
    ['SEC-SUPPLY-010', 'SEC-SUPPLY-013']
"""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Callable, Iterator
from dataclasses import replace

from pragmatic_arch.analyzers.security.rules import CONFIDENCE_OF, RULES_BY_ID
from pragmatic_arch.analyzers.security.secrets import looks_fake
from pragmatic_arch.analyzers.security.source import file_kinds
from pragmatic_arch.core.fs import RepoSnapshot
from pragmatic_arch.core.gitio import GitError, GitRunner
from pragmatic_arch.core.model import Finding, Severity

PostureCheck = Callable[[RepoSnapshot, "GitRunner | None"], Iterator[Finding]]

_MANIFESTS: dict[str, str] = {
    "package.json": "npm",
    "pyproject.toml": "pip",
    "pipfile": "pip",
    "setup.py": "pip",
    "setup.cfg": "pip",
    "pom.xml": "maven",
    "build.gradle": "gradle",
    "build.gradle.kts": "gradle",
    "go.mod": "gomod",
    "gemfile": "bundler",
    "composer.json": "composer",
    "cargo.toml": "cargo",
    "packages.config": "nuget",
    "directory.packages.props": "nuget",
}
_UPDATE_CONFIGS = frozenset(
    {
        ".github/dependabot.yml",
        ".github/dependabot.yaml",
        "renovate.json",
        "renovate.json5",
        ".renovaterc",
        ".renovaterc.json",
        ".github/renovate.json",
        ".github/renovate.json5",
        ".gitlab/renovate.json",
    }
)
_ECOSYSTEM = re.compile(r"package-ecosystem:\s*[\"']?([\w-]+)")
_WORKFLOW = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$")
_RUNTIME_SECTIONS = ("dependencies", "optionalDependencies", "peerDependencies")
_DEV_REQUIREMENTS = re.compile(r"dev|test|lint|doc|type|ci\b|build", re.IGNORECASE)
_TOML_TABLE = re.compile(r"^[ \t]*\[([^\]\n]+)\][ \t]*(?:#.*)?$")
_TOML_KEY = re.compile(r"^[ \t]*([A-Za-z0-9_.\"'-]+)[ \t]*=")
_TOML_STRING = re.compile(r"[\"'][^\"'\n]+[\"']")
_GO_REQUIRE = re.compile(r"^[ \t]*require\b", re.MULTILINE)
_JS_LOCKS = frozenset(
    {
        "package-lock.json",
        "npm-shrinkwrap.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "bun.lockb",
        "bun.lock",
    }
)
_PY_LOCKS = frozenset({"poetry.lock", "uv.lock", "pipfile.lock", "pdm.lock"})
_REQUIREMENTS = re.compile(r"^requirements[\w.-]*\.txt$")
_PINNED = re.compile(r"===?|\s@\s|--hash")
_DEP_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies")
_FLOATING = frozenset({"*", "latest", "x", ""})
_LOCAL_SPECS = ("workspace:", "file:", "link:", "portal:")
_SCA = (
    "npm audit",
    "yarn audit",
    "pnpm audit",
    "pip-audit",
    "safety check",
    "osv-scanner",
    "snyk",
    "dependency-check",
    "--vulnerable",
    "trivy",
    "grype",
    "dependency-review-action",
    "govulncheck",
    "bundler-audit",
    "cargo audit",
    "audit-ci",
)
_SAST = (
    "codeql",
    "semgrep",
    "sonar",
    "bandit",
    "gosec",
    "brakeman",
    "spotbugs",
    "security-code-scan",
    "devskim",
    "njsscan",
    "horusec",
    "checkmarx",
    "fortify",
    "veracode",
    "gitleaks",
    "trufflehog",
    "detect-secrets",
    "ggshield",
    "secretlint",
    "talisman",
    "git-secrets",
)
_IAC_ANALYZERS = (
    "checkov",
    "tfsec",
    "trivy config",
    "trivy fs",
    "terrascan",
    "kics",
    "kube-linter",
    "kubesec",
    "hadolint",
    "conftest",
    "tflint",
    "snyk iac",
    "datree",
    "polaris",
)
_K8S = re.compile(r"^apiVersion:\s*\S", re.MULTILINE)
_CFN = re.compile(r"AWSTemplateFormatVersion")
_IAC_FILES = frozenset({"chart.yaml", "cdk.json", "pulumi.yaml", "azuredeploy.json"})
_ENV_NAME = re.compile(r"^\.env(?:\.[\w.-]+)?$")
_SAFE_ENV = (".example", ".sample", ".template", ".dist", ".defaults")
# ``[ \t]*`` rather than ``\s*`` next to ``^``/``$``: ``\s`` also matches newlines, so on a
# file of blank lines every line start would rescan the whole blank run (quadratic).
_ENV_VALUE = re.compile(
    r"^[ \t]*(?:export[ \t]+)?[A-Za-z_]\w*[ \t]*=[ \t]*[\"']?([^\"'#\s][^\"'#\n]*)",
    re.MULTILINE,
)
_GITIGNORE_ENV = re.compile(
    r"^[ \t]*/?(?:\*\*/)?\.env(?:\*|\.\*)?[ \t]*$|^[ \t]*\*\.env[ \t]*$", re.MULTILINE
)
_USER = re.compile(r"^\s*USER\s+(\S+)", re.IGNORECASE)
_FROM = re.compile(r"^\s*FROM\s+(?:--\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", re.IGNORECASE)
_RUN_LINE = re.compile(r"^\s*(?:CMD|ENTRYPOINT)\b", re.IGNORECASE)
_COPY_ALL = re.compile(r"^\s*(?:COPY|ADD)\s+(?:--\S+\s+){0,4}\.\s+\S", re.IGNORECASE)
_ROOT_USERS = frozenset({"root", "0", "root:root", "0:0"})
_WEB_SIGNALS: dict[str, tuple[str, ...]] = {
    "python": ("from flask", "import flask", "fastapi", "django", "starlette", "aiohttp.web"),
    "js": ("express(", "fastify", "from 'koa'", "@nestjs/", "@hapi/"),
    "java": ("@restcontroller", "spring-boot-starter-web", "@controller"),
    "csharp": ("mapget(", "[apicontroller]", "webapplication.createbuilder"),
    "go": ("http.handlefunc", "gin.default", "echo.new", "fiber.new", "chi.newrouter"),
}
_LIMITERS = (
    "ratelimit",
    "rate_limit",
    "rate-limit",
    "rate-limiter",
    "slowapi",
    "flask_limiter",
    "flask-limiter",
    "default_throttle_classes",
    "throttler",
    "throttling_rate_limit",
    "throttling_burst_limit",
    "rate_based_statement",
    "bucket4j",
    "requestratelimiter",
    "addratelimiter",
    "useratelimiter",
    "x/time/rate",
    "tollbooth",
    "limit_req",
    "limit-rps",
    "limit-rpm",
)
_LIMIT_KINDS = frozenset(
    {"python", "js", "java", "csharp", "go", "config", "yaml", "json", "hcl", "xml", "text"}
)


def _base(path: str) -> str:
    """Return the lowercase base name of a POSIX path.

    Args:
        path: Repository-relative path.

    Returns:
        Base name.
    """
    return path.rsplit("/", 1)[-1].lower()


def _finding(  # noqa: PLR0913 - mirrors Rule.at plus a precision override
    rule_id: str,
    path: str | None,
    line: int | None = None,
    *,
    evidence: str = "",
    key: str = "",
    precision: str | None = None,
) -> Finding:
    """Build a posture finding (optionally with a lower precision).

    Args:
        rule_id: Rule id.
        path: Anchor path or ``None`` for repository-level findings.
        line: Anchor line.
        evidence: Evidence text.
        key: Disambiguator.
        precision: Precision override (``M``/``L``).

    Returns:
        The finding.
    """
    spec = RULES_BY_ID[rule_id]
    found = spec.rule.at(path, line, evidence=evidence, key=key)
    if precision is not None and precision != spec.precision:
        found = replace(found, confidence=CONFIDENCE_OF[precision])
    return found


def _ecosystem_of(path: str) -> str | None:
    """Name the dependency ecosystem a file declares (Dependabot's spelling).

    Args:
        path: Repository-relative path.

    Returns:
        ``npm``, ``pip``, ``github-actions`` ... or ``None``.
    """
    name = _base(path)
    if _REQUIREMENTS.match(name):
        return "pip"
    if name.endswith(".csproj"):
        return "nuget"
    if _WORKFLOW.match(path.lower()):
        return "github-actions"
    return _MANIFESTS.get(name)


def _ecosystems(snap: RepoSnapshot) -> dict[str, str]:
    """Map each dependency ecosystem in the repository to its first manifest.

    GitHub Actions workflows count: their ``uses:`` pins are dependencies too, and
    Dependabot updates them through the ``github-actions`` ecosystem.

    Args:
        snap: Snapshot.

    Returns:
        Ecosystem name to manifest path.
    """
    found: dict[str, str] = {}
    for f in snap.files:
        ecosystem = _ecosystem_of(f.path)
        if ecosystem is not None:
            found.setdefault(ecosystem, f.path)
    return found


def _toml_runtime_dependencies(text: str) -> bool:
    """Tell whether a ``pyproject.toml`` declares runtime dependencies (no TOML parser).

    ``[project] dependencies = [...]`` entries and ``[tool.poetry.dependencies]`` keys
    other than ``python`` count; tool-only files declare none.

    Args:
        text: File content.

    Returns:
        ``True`` when at least one runtime dependency is declared.
    """
    table, in_list = "", False
    for line in text.splitlines():
        heading = _TOML_TABLE.match(line)
        if heading and not in_list:
            table = heading.group(1).strip()
            continue
        if in_list:
            if _TOML_STRING.search(line.split("#", 1)[0]):
                return True
            in_list = "]" not in line
            continue
        key = _TOML_KEY.match(line)
        name = key.group(1).strip("\"'") if key else ""
        if table == "tool.poetry.dependencies" and name and name != "python":
            return True
        if table == "project" and name == "dependencies":
            value = line.split("=", 1)[1].split("#", 1)[0]
            if _TOML_STRING.search(value):
                return True
            in_list = "[" in value and "]" not in value
    return False


def _requirements_runtime(path: str, text: str) -> bool:
    """Tell whether a requirements file lists runtime packages.

    Args:
        path: File path (``requirements-dev.txt`` style names are development-only).
        text: File content.

    Returns:
        ``True`` for a runtime requirements file with at least one requirement.
    """
    if _DEV_REQUIREMENTS.search(_base(path).removeprefix("requirements")):
        return False
    lines = (raw.split("#", 1)[0].strip() for raw in text.splitlines())
    return any(line and not line.startswith("-") for line in lines)


def _declares_runtime_dependencies(snap: RepoSnapshot, path: str) -> bool:
    """Tell whether one manifest may declare runtime dependencies (unknown means yes).

    Args:
        snap: Snapshot.
        path: Manifest path.

    Returns:
        ``False`` only for manifests known to declare none (workflows, dev-only files,
        empty ``package.json``/``pyproject.toml``/``go.mod`` sections).
    """
    name = _base(path)
    if _ecosystem_of(path) == "github-actions":
        return False
    if _REQUIREMENTS.match(name):
        return _requirements_runtime(path, snap.read(path))
    reader = _RUNTIME_READERS.get(name)
    return True if reader is None else reader(snap, path)


def _package_runtime(snap: RepoSnapshot, path: str) -> bool:
    """Tell whether a ``package.json`` declares runtime dependencies.

    Args:
        snap: Snapshot.
        path: Manifest path.

    Returns:
        ``True`` for any runtime section with entries, or an unparseable manifest.
    """
    package = _package(snap, path)
    if not package and snap.read(path).strip() not in ("", "{}"):
        return True  # unparseable: assume the worst
    return any(package.get(section) for section in _RUNTIME_SECTIONS)


_RUNTIME_READERS: dict[str, Callable[[RepoSnapshot, str], bool]] = {
    "pyproject.toml": lambda snap, path: _toml_runtime_dependencies(snap.read(path)),
    "go.mod": lambda snap, path: _GO_REQUIRE.search(snap.read(path)) is not None,
    "package.json": _package_runtime,
}
"""Manifests whose runtime dependencies can be read (Strategy registry); others count."""


def update_automation(snap: RepoSnapshot) -> Iterator[Finding]:
    """No (or partial) Dependabot/Renovate configuration.

    Args:
        snap: Snapshot.

    Yields:
        ``SEC-SUPPLY-010`` or ``SEC-SUPPLY-011`` findings.
    """
    ecosystems = _ecosystems(snap)
    if not ecosystems:
        return
    configs = sorted(p for p in snap.paths if p.lower() in _UPDATE_CONFIGS)
    if not configs and '"renovate"' not in snap.read("package.json"):
        listed = ", ".join(sorted(ecosystems))
        manifests = (p for p in sorted(snap.paths) if _ecosystem_of(p) is not None)
        if any(_declares_runtime_dependencies(snap, p) for p in manifests):
            yield _finding("SEC-SUPPLY-010", None, evidence=f"ecosystems: {listed}", key="updates")
            return
        # Nothing ships to users: updates still matter (CI actions, dev tools), but less.
        evidence = f"ecosystems: {listed} (no runtime dependencies)"
        found = _finding("SEC-SUPPLY-010", None, evidence=evidence, key="updates")
        yield replace(found, severity=Severity.LOW)
        return
    dependabot = next((p for p in configs if "dependabot" in p), None)
    if dependabot is None:
        return
    missing = sorted(set(ecosystems) - set(_ECOSYSTEM.findall(snap.read(dependabot))))
    if missing:
        evidence = f"missing: {', '.join(missing)}"
        yield _finding("SEC-SUPPLY-011", dependabot, evidence=evidence, key=",".join(missing))


def _package(snap: RepoSnapshot, path: str) -> dict[str, object]:
    """Parse a ``package.json`` (empty mapping when invalid).

    Args:
        snap: Snapshot.
        path: Manifest path.

    Returns:
        The parsed object.
    """
    try:
        data = json.loads(snap.read(path) or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _dependencies(package: dict[str, object]) -> dict[str, str]:
    """Collect the declared dependencies of a parsed ``package.json``.

    Args:
        package: Parsed manifest.

    Returns:
        Name to version specification.
    """
    found: dict[str, str] = {}
    for section in _DEP_SECTIONS:
        deps = package.get(section)
        if isinstance(deps, dict):
            found.update({str(k): str(v) for k, v in deps.items()})
    return found


def _ancestors(directory: str) -> list[str]:
    """List a directory and its ancestors up to the repository root (``""``).

    Args:
        directory: Repository-relative directory.

    Returns:
        Directories from ``directory`` up to ``""``.
    """
    chain = [directory]
    while chain[-1]:
        chain.append(posixpath.dirname(chain[-1]))
    return chain


def _depth_first(path: str) -> tuple[int, str]:
    """Sort key placing shallower paths first.

    Args:
        path: Repository-relative path.

    Returns:
        ``(directory depth, path)``.
    """
    return path.count("/"), path


def js_lockfiles(snap: RepoSnapshot) -> Iterator[Finding]:
    """``package.json`` files with dependencies but no lockfile (top-most only).

    Args:
        snap: Snapshot.

    Yields:
        ``SEC-SUPPLY-012`` findings.
    """
    locked = {posixpath.dirname(p) for p in snap.paths if _base(p) in _JS_LOCKS}
    unlocked: list[str] = []
    manifests = sorted((p for p in snap.paths if _base(p) == "package.json"), key=_depth_first)
    for path in manifests:
        ancestors = _ancestors(posixpath.dirname(path))
        if not _dependencies(_package(snap, path)) or locked.intersection(ancestors):
            continue
        if not any(posixpath.dirname(u) in ancestors for u in unlocked):
            unlocked.append(path)
    for path in unlocked:
        yield _finding("SEC-SUPPLY-012", path, key=posixpath.dirname(path) or ".")


def python_pins(snap: RepoSnapshot) -> Iterator[Finding]:
    """Unpinned requirements without any Python lockfile.

    Args:
        snap: Snapshot.

    Yields:
        ``SEC-SUPPLY-013`` findings at the first unpinned requirement of each file.
    """
    if any(_base(p) in _PY_LOCKS for p in snap.paths):
        return
    for path in sorted(p for p in snap.paths if _REQUIREMENTS.match(_base(p))):
        lines = snap.read(path).splitlines()
        if any(line.strip().startswith(("-c ", "--constraint")) for line in lines):
            continue
        for number, raw in enumerate(lines, start=1):
            line = raw.split("#", 1)[0].strip()
            if not line or line.startswith("-") or "://" in line or _PINNED.search(line):
                continue
            yield _finding("SEC-SUPPLY-013", path, number, evidence=raw, key=path)
            break


def floating_versions(snap: RepoSnapshot) -> Iterator[Finding]:
    """Dependencies on ``*``/``latest`` that are not local workspace packages.

    Args:
        snap: Snapshot.

    Yields:
        ``SEC-SUPPLY-014`` findings.
    """
    manifests = sorted(p for p in snap.paths if _base(p) == "package.json")
    packages = {path: _package(snap, path) for path in manifests}
    local = {str(p["name"]) for p in packages.values() if p.get("name")}
    for path, package in packages.items():
        text_lines = snap.read(path).splitlines()
        for name, spec in sorted(_dependencies(package).items()):
            if spec.strip() not in _FLOATING or name in local or spec.startswith(_LOCAL_SPECS):
                continue
            quoted = f'"{name}"'
            number = next((i for i, t in enumerate(text_lines, 1) if quoted in t), None)
            yield _finding("SEC-SUPPLY-014", path, number, evidence=f"{quoted}: {spec!r}", key=name)


def _is_iac(snap: RepoSnapshot, path: str) -> bool:
    """Tell whether a file is infrastructure as code.

    Args:
        snap: Snapshot.
        path: File path.

    Returns:
        ``True`` for Terraform/Bicep/CDK/Pulumi/Helm, Kubernetes and CloudFormation files.
    """
    name = _base(path)
    if name.endswith((".tf", ".bicep")) or name in _IAC_FILES:
        return True
    kinds = file_kinds(path)
    if "yaml" not in kinds or kinds & {"ci", "compose"}:
        return False
    text = snap.read(path)
    return bool(_K8S.search(text) or _CFN.search(text))


def ci_tooling(snap: RepoSnapshot) -> Iterator[Finding]:
    """CI without SCA, SAST/secret scanning or an IaC analyzer.

    Args:
        snap: Snapshot.

    Yields:
        ``SEC-SUPPLY-015``, ``SEC-OTHER-014`` and ``SEC-INFRA-015`` findings anchored at
        the first CI file; nothing when there is no CI at all.
    """
    ci_files = [f.path for f in snap.files if "ci" in file_kinds(f.path)]
    if not ci_files:
        return
    text = "\n".join(snap.read(p) for p in ci_files).lower()
    anchor = ci_files[0]
    automated = any(p.lower() in _UPDATE_CONFIGS for p in snap.paths)
    # Dependency scanners cover package ecosystems, not CI actions.
    packages = set(_ecosystems(snap)) - {"github-actions"}
    if packages and not automated and not any(word in text for word in _SCA):
        yield _finding("SEC-SUPPLY-015", anchor, key="sca")
    if not any(word in text for word in _SAST):
        yield _finding("SEC-OTHER-014", anchor, key="sast")
    iac = next((f.path for f in snap.files if _is_iac(snap, f.path)), None)
    if iac is not None and not any(word in text for word in _IAC_ANALYZERS):
        yield _finding("SEC-INFRA-015", anchor, evidence=f"IaC: {iac}", key="iac")


def _tracked(git: GitRunner | None, paths: list[str]) -> frozenset[str] | None:
    """Ask git which of the given paths are tracked.

    Args:
        git: Git runner, or ``None``.
        paths: Candidate paths.

    Returns:
        Tracked paths, or ``None`` when git is unavailable.
    """
    if git is None or not paths:
        return None
    try:
        output = git(["ls-files", "-z", "--", *paths])
    except GitError:
        return None
    return frozenset(p for p in output.split("\0") if p)


def _has_values(text: str) -> bool:
    """Tell whether an env file assigns at least one real-looking value.

    Args:
        text: File content.

    Returns:
        ``True`` when a non-placeholder value is present.
    """
    return any(not looks_fake(value.strip()) for value in _ENV_VALUE.findall(text))


def env_files(snap: RepoSnapshot, git: GitRunner | None) -> Iterator[Finding]:
    """Committed or unignored ``.env`` files, and ``.gitignore`` not excluding them.

    Args:
        snap: Snapshot.
        git: Git runner (tells tracked from untracked files).

    Yields:
        ``SEC-SECRET-014`` and ``SEC-SECRET-015`` findings.
    """
    gitignore = snap.read(".gitignore")
    ignored = bool(_GITIGNORE_ENV.search(gitignore))
    env_paths = sorted(p for p in snap.paths if _ENV_NAME.match(_base(p)))
    real = [p for p in env_paths if not _base(p).endswith(_SAFE_ENV) and _has_values(snap.read(p))]
    tracked = _tracked(git, real)
    for path in real:
        if tracked is None and ignored:
            continue
        precision = "H" if tracked is not None and path in tracked else "M"
        yield _finding("SEC-SECRET-014", path, key=path, precision=precision)
    if env_paths and not ignored:
        yield _finding("SEC-SECRET-015", ".gitignore" if gitignore else None, key=".env")


def _stages(lines: list[str]) -> list[tuple[int, str, str, list[str]]]:
    """Split a Dockerfile into stages.

    Args:
        lines: Dockerfile lines.

    Returns:
        ``(from_line, image, alias, user values)`` per stage, in order.
    """
    stages: list[tuple[int, str, str, list[str]]] = []
    for number, line in enumerate(lines, start=1):
        start = _FROM.match(line)
        user = _USER.match(line)
        if start:
            stages.append((number, start[1].lower(), (start[2] or "").lower(), []))
        elif user and stages:
            stages[-1][3].append(user[1].lower())
    return stages


def _runs_as_root(stages: list[tuple[int, str, str, list[str]]]) -> bool:
    """Tell whether the final stage of a Dockerfile runs as root.

    Args:
        stages: Output of :func:`_stages` (non-empty).

    Returns:
        ``True`` unless a non-root ``USER`` is set (in the stage or the stage it builds
        on) or the image is ``scratch``/distroless/non-root by design.
    """
    _, image, _, users = stages[-1]
    parent = next((s for s in stages[:-1] if s[2] == image), None)
    effective = (parent[3] if parent else []) + users
    special = image == "scratch" or "nonroot" in image or "distroless" in image
    return not special and (not effective or effective[-1] in _ROOT_USERS)


def dockerfiles(snap: RepoSnapshot) -> Iterator[Finding]:
    """Root containers and ``COPY . .`` without ``.dockerignore``.

    Args:
        snap: Snapshot.

    Yields:
        ``SEC-INFRA-016`` and ``SEC-INFRA-017`` findings.
    """
    for f in snap.files:
        if f.language != "dockerfile":
            continue
        lines = snap.read(f.path).splitlines()
        stages = _stages(lines)
        if stages and _runs_as_root(stages):
            start = stages[-1][0]
            runs = [n for n, t in enumerate(lines, 1) if n > start and _RUN_LINE.match(t)]
            anchor = runs[-1] if runs else start
            yield _finding("SEC-INFRA-016", f.path, anchor, evidence=lines[anchor - 1])
        folder = posixpath.dirname(f.path)
        ignores = {
            ".dockerignore",
            posixpath.join(folder, ".dockerignore"),
            f"{f.path}.dockerignore",
        }
        copy = next((n for n, t in enumerate(lines, 1) if _COPY_ALL.match(t)), None)
        if copy is not None and not ignores & snap.paths:
            yield _finding("SEC-INFRA-017", f.path, copy, evidence=lines[copy - 1])


def rate_limiting(snap: RepoSnapshot) -> Iterator[Finding]:
    """A web application with no rate-limiting signal in code or configuration.

    Args:
        snap: Snapshot.

    Yields:
        One ``SEC-DOS-009`` repository-level finding at most.
    """
    web: str | None = None
    for f in snap.files:
        kinds = file_kinds(f.path)
        if not kinds & _LIMIT_KINDS:
            continue
        lowered = snap.read(f.path).lower()
        if any(word in lowered for word in _LIMITERS):
            return
        signals = [s for kind in sorted(kinds) for s in _WEB_SIGNALS.get(kind, ())]
        if web is None and any(signal in lowered for signal in signals):
            web = f.path
    if web is not None:
        yield _finding("SEC-DOS-009", None, evidence=f"web entry point: {web}", key="rate-limit")


def _ignore_git(check: Callable[[RepoSnapshot], Iterator[Finding]]) -> PostureCheck:
    """Adapt a snapshot-only check to the registry signature.

    Args:
        check: Check taking only the snapshot.

    Returns:
        A registry check.
    """
    return lambda snap, _git: check(snap)


POSTURE_CHECKS: tuple[PostureCheck, ...] = (
    _ignore_git(update_automation),
    _ignore_git(js_lockfiles),
    _ignore_git(python_pins),
    _ignore_git(floating_versions),
    _ignore_git(ci_tooling),
    env_files,
    _ignore_git(dockerfiles),
    _ignore_git(rate_limiting),
)
"""Every posture check (Registry)."""


def posture_findings(snap: RepoSnapshot, git: GitRunner | None) -> tuple[Finding, ...]:
    """Run every repository-level posture check.

    Args:
        snap: Snapshot.
        git: Git runner, or ``None``.

    Returns:
        Findings in check order.
    """
    return tuple(f for check in POSTURE_CHECKS for f in check(snap, git))
