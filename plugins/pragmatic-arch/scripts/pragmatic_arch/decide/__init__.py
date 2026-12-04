"""Decision helpers for book Steps 1, 4 and 5 (``pa decide ...`` and ``pa drivers lint``).

Modules:
    schemas: JSON schemas of the answers files and the validator behind them.
    common: shared value objects (reasons and thresholds tagged ``book`` or
        ``plugin-default``) and small helpers such as the Step 3 majority rule.
    deployment_matrix: Step 4 matrices A/B/C scored into a deployment verdict.
    release_rules: Step 5 elimination rules ranked simplest-sufficient first.
    sla_budget: the one adapter to ``pragmatic_arch.calc.sla`` (with a fallback).
    docs: ``--from-docs`` inference from the ``pragmatic-arch`` artifact blocks.
    drivers_lint: Step 1 drivers-register lint (rule ids ``DRV-...``).
    report: Markdown rendering of verdicts and advice.
    cli: registers ``decide deployment``, ``decide release`` and ``drivers lint``.

Every threshold the helpers apply says where it comes from: ``book`` when the book
states it, ``plugin-default`` when the plugin added it to make the book's guidance
computable. Method: *Master Software Architecture* by Maciej 'MJ' Jedrzejewski.
"""
