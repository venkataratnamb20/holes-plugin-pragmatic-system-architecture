"""Book Step 2 tooling: discover the business domain and map its bounded contexts.

Pure linters and renderers for the Step-2 artifacts written under
``docs/architecture/domain/`` (SPEC section 1):

Modules:
    lexicon: shared vocabulary (past tense, technical words, stems, fuzzy names).
    coverage: kickoff process lists and the discovery-coverage check.
    mermaid: safe Mermaid identifiers and labels.
    context_map: ``context-map.json`` / ``domain`` block model, parsing, serialisation.
    context_map_lint: the ``CTX-`` rules behind ``pa context-map validate``.
    context_map_render: Mermaid flowchart and Markdown tables (``pa context-map render``).
    board_lint: Event Storming boards (``*.board.md``; ``ES-`` rules).
    story_lint: Domain Storytelling stories (``*.story.md``; ``DS-`` rules).
    workshop: Facade picking the right linter for a file and resolving process lists.
    cli: ``pa context-map validate|render`` and ``pa board lint|render``.

Nothing here touches the disk except ``cli`` (the I/O edge).
"""
