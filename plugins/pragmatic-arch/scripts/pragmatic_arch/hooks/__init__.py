"""Claude Code hook handlers: quiet, fast, fail-open guardrails (SPEC 5 + SPEC v1.1 C).

``hooks/hooks.json`` runs ``sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" hook <event>``; the CLI
fast path imports only :mod:`pragmatic_arch.hooks.runtime`, which reads stdin, arms a
watchdog and calls one pure handler (Template Method around Strategy handlers):

=============  =====================  ===============================================
event          module                 behaviour
=============  =====================  ===============================================
session-start  :mod:`.session_start`  facts about the last review, ADRs, journey
user-prompt    :mod:`.user_prompt`    one pragmatism nudge per topic per session
pre-write      :mod:`.pre_write`      deny secrets (or any H finding) in NEW text
pre-bash       :mod:`.pre_bash`       deny/ask for risky shell commands
post-write     :mod:`.post_write`     ≤ 3 findings on the edited file, ADR reminders
stop           :mod:`.stop`           one ADR reminder when architecture changed
=============  =====================  ===============================================

Security hooks (pre-write, pre-bash) run everywhere; the others only in opted-in
projects (:mod:`.profiles`). Session state is append-only JSONL (:mod:`.state`).

Analyzer helpers are imported lazily inside handlers through
:meth:`pragmatic_arch.hooks.io.HookEnv.helper`; a missing or broken analyzer just skips
its check. Contracts used (owned by the analyzer agents):

* ``analyzers.security.scan_text(path, text, *, min_precision="H") -> tuple[Finding, ...]``
* ``analyzers.security.is_secret_finding(finding) -> bool``
* ``analyzers.security.bash_guard.check_command(cmd) -> tuple[str, str] | None``
* ``analyzers.modules.check_file(rel_path, text, modules: ModuleMap, cfg) -> tuple[Finding, ...]``
* ``analyzers.release.lint_migration(path, text) -> tuple[Finding, ...]``
* ``analyzers.tests_shape.pitfalls(path, text) -> tuple[Finding, ...]``
* ``analyzers.deployment.infra_additions(path, old_text, new_text) -> tuple[str, ...]``
  (component names; findings are accepted too and named by their ``key``)

Hooks never import :mod:`pragmatic_arch.review`.
"""
