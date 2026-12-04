"""Core contracts shared by every pragmatic-arch feature (SPEC section 4.1).

Modules:
    model: findings, analyzer results and reports (immutable value objects).
    fs: fast repository snapshot with lazy cached reads.
    config: ``.pragmatic-arch.json`` parsing and validation.
    gitio: git access through an injected runner.
    graph: dependency-graph algorithms (Tarjan SCC, cycles, fan-in/out).
    suppress: inline ``pa-ignore`` comments, baselines and ignore paths.
    render: stable JSON and Markdown rendering.
    registry: analyzer protocol and execution context.
    textutil: secret redaction and small text helpers.
"""
