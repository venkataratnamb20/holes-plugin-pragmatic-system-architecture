"""Unit tests for the shared Step-2 vocabulary (past tense, technical words, stems, names)."""

from __future__ import annotations

import pytest

from pragmatic_arch.domain import lexicon as lx


@pytest.mark.parametrize(
    "text",
    [
        "Appointment scheduled",
        "Invoice sent to patient",
        "Prescription copy SENT",
        "Drug prescription provided",
        "Fee paid",
        "Treatment plan agreed",
        "Order resent",
        "Goods bought",
        "Contract withdrawn",
        "Card applied",
    ],
)
def test_past_tense_events_are_recognised(text: str) -> None:
    assert lx.has_past_tense(text)


@pytest.mark.parametrize(
    "text",
    ["Schedule appointment", "Send invoice", "Red bed", "Need speed", "", "Hundred seed"],
)
def test_non_past_tense_texts_are_rejected(text: str) -> None:
    assert not lx.has_past_tense(text)


def test_words_lowercases_and_splits() -> None:
    assert lx.words("Invoice exported-to PDF, row #42") == (
        "invoice",
        "exported-to",
        "pdf",
        "row",
        "42",
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Review button clicked", ("button", "clicked")),
        ("Confirmation request sent to API", ("api", "request sent")),
        ("Invoice exported to PDF", ("exported", "pdf")),
        ("Appointment requested", ()),
        ("Row inserted", ("row", "row inserted")),
    ],
)
def test_technical_terms(text: str, expected: tuple[str, ...]) -> None:
    assert lx.technical_terms(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Invoice sent", "sent"),
        ("Treatment plan agreed", "agreed"),
        ("Appointment requested", None),
    ],
)
def test_irreversible_verb(text: str, expected: str | None) -> None:
    assert lx.irreversible_verb(text) == expected


@pytest.mark.parametrize(
    ("word", "stem"),
    [
        ("prepared", "prepar"),
        ("prepare", "prepar"),
        ("scheduling", "schedul"),
        ("schedules", "schedul"),
        ("stopped", "stop"),
        ("called", "call"),
        ("applied", "apply"),
        ("studies", "study"),
        ("sent", "send"),
        ("paid", "pay"),
        ("process", "process"),
        ("processes", "process"),
        ("status", "status"),
        ("records", "record"),
        ("is", "is"),
        ("us", "us"),
        ("Invoicing", "invoic"),
    ],
)
def test_stem(word: str, stem: str) -> None:
    assert lx.stem(word) == stem


def test_stems_drop_stopwords() -> None:
    assert lx.stems("Send the invoice to a patient") == frozenset({"send", "invoic", "patient"})


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("Medical records management", "Medical Records", True),
        ("Drug prescription", "Prescriptions", True),
        ("Invoicing", "Invoice", True),
        ("Appointment scheduling", "Appointment Scheduling", True),
        ("Patient onboarding", "Patient treatment", False),
        ("Appointment scheduling", "Follow-up scheduling", False),
        ("Billing", "Bilingual", False),
        ("Order fulfilment", "Order fulfillment", True),
        ("Claims", "Claim intake triage", True),
        ("", "", False),
        ("the", "a", False),
        ("A", "a", True),
    ],
)
def test_names_match(a: str, b: str, expected: bool) -> None:
    assert lx.names_match(a, b) is expected


def test_similarity_is_case_insensitive() -> None:
    assert lx.similarity("Appointment Scheduled", "appointment scheduled") == 1.0
    assert lx.similarity("abc", "xyz") == 0.0


@pytest.mark.parametrize(
    ("actor", "expected"),
    [("James", True), ("Dr. Sophie", True), ("Front desk", False), ("Doctor", False), ("", False)],
)
def test_personal_names(actor: str, expected: bool) -> None:
    assert lx.looks_like_personal_name(actor) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("If the treatment fails, the doctor adjusts it", ("if", "fails")),
        ("Front desk does not confirm the slot", ("does not",)),
        ("Patient pays the invoice", ()),
        ("Insurer rejected the claim; otherwise pay", ("rejected", "otherwise")),
    ],
)
def test_conditional_words(text: str, expected: tuple[str, ...]) -> None:
    assert lx.conditional_words(text) == expected


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("schedules", True),
        ("sends", True),
        ("review", True),
        ("auscultates", True),
        ("called", True),
        ("sent", True),
        ("desk", False),
        ("Desk", False),
        ("Schedules", False),
        ("process", True),
        ("status", False),
        ("analysis", False),
        ("famous", False),
        ("is", False),
        ("", False),
        ("speed", False),
    ],
)
def test_is_verb_like(word: str, expected: bool) -> None:
    assert lx.is_verb_like(word) is expected


def test_is_known_verb_only_uses_the_list() -> None:
    assert lx.is_known_verb("Schedules")
    assert lx.is_known_verb("carries")
    assert lx.is_known_verb("fixes")
    assert not lx.is_known_verb("auscultates")


def test_strip_markup() -> None:
    assert lx.strip_markup("**Front desk** _sends_ `invoice`.") == "Front desk sends invoice"
