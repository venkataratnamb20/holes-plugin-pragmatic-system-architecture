"""Plain-text message templates."""

from __future__ import annotations

from string import Template

TEMPLATES: dict[str, tuple[str, str]] = {
    "loan_started": (
        "You borrowed a tool",
        "Enjoy your project! Please bring tool #$tool_id back by $due_on.",
    ),
    "loan_returned": (
        "Thanks for bringing it back",
        "We received tool #$tool_id on $returned_on. Your invoice follows separately.",
    ),
    "loan_overdue": (
        "Your loan is overdue",
        "The $tool_name you borrowed was due on $due_on. Late fees apply from today.",
    ),
}


class UnknownTemplate(KeyError):
    pass


def render(template: str, **context: object) -> tuple[str, str]:
    try:
        subject, body = TEMPLATES[template]
    except KeyError as exc:
        raise UnknownTemplate(template) from exc
    return subject, Template(body).substitute({k: str(v) for k, v in context.items()})
