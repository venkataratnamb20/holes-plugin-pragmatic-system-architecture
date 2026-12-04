"""Language knowledge shared by analyzers: module discovery and import extraction.

The package sits between ``core`` and ``analyzers`` (``core <- lang <- analyzers``):

* :mod:`pragmatic_arch.lang.discovery` turns a repository snapshot plus configuration into
  a :class:`~pragmatic_arch.core.facts.ModuleMap` (Chain of Responsibility over declared
  modules and several inference strategies);
* :mod:`pragmatic_arch.lang.imports` extracts import edges per source file with one
  parser Strategy per language (Python, TypeScript/JavaScript, Java/Kotlin, C# and MSBuild
  project files) behind a Registry, and resolves them to repository files.

Both are wired into every review through ``pragmatic_arch.facts_impl.LazyFacts`` so module
names and import edges are computed once and shared by all analyzers (Book Steps 2, 4
and 7: modules mirror bounded contexts, and their dependencies are the architecture).
"""
