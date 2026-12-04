"""pragmatic-arch: stdlib-only tooling behind the ``pragmatic-arch`` Claude Code plugin.

The package applies the 8-step method from *Master Software Architecture* by
Maciej 'MJ' Jedrzejewski: calculators, ADR tooling, decision helpers, repository
analyzers, the review pipeline and the hook runtime. Nothing here may import a
third-party package because hooks and analyzers run on users' machines without
an installation step.

Examples:
    >>> import pragmatic_arch
    >>> pragmatic_arch.__version__
    '0.1.0'
"""

__version__ = "0.1.0"
