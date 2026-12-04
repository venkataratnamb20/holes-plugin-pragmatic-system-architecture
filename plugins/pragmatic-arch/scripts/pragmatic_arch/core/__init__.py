"""Core contracts shared by every pragmatic-arch feature (SPEC section 4.1, v1.1 section B).

``core`` imports nothing from the rest of the package.

Modules:
    model: findings, analyzer results and reports (immutable value objects).
    rules: ``Rule`` records; every finding is built with ``Rule.at``.
    metrics: typed metric contracts per analyzer.
    fs: repository snapshot (git or directory listing) and safe text sources.
    globs: the single glob implementation.
    paths: plugin data, per-repository cache and hook state locations.
    config: ``.pragmatic-arch.json`` parsing and validation.
    policy: organisation floors applied on top of project configuration.
    errors: shared exceptions.
    gitio: hardened git access through an injected runner.
    graph: dependency-graph algorithms (Tarjan SCC, cycles, fan-in/out).
    facts: module map, import edges and the facts protocol shared by analyzers.
    registry: analyzer specification and execution context.
    suppress: inline ``pa-ignore`` comments, baselines and ignore paths.
    render: stable JSON and Markdown rendering.
    artifacts: machine-readable blocks inside architecture artifacts.
    clikit: shared CLI parent parser, envelope writer and clock.
    textutil: secret redaction, sanitising and small text helpers.
    version: the package version.
"""
