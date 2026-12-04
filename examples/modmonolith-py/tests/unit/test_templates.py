import pytest

from toolshed.notifications.templates import UnknownTemplate, render


def test_render_fills_placeholders():
    subject, body = render("loan_overdue", tool_name="tile saw", due_on="2026-06-08")
    assert subject == "Your loan is overdue"
    assert "tile saw" in body and "2026-06-08" in body


def test_unknown_template():
    with pytest.raises(UnknownTemplate):
        render("birthday")


def test_missing_placeholder_is_an_error():
    with pytest.raises(KeyError):
        render("loan_started", tool_id=3)
