# Invariant tests

Every guard in an aggregate method is a business rule; each gets one unit test that needs
no database, no framework and no clock (inject `now`). They run in milliseconds, document
the rules in the business's words and catch the regressions that made the module complex
in the first place. Write the test before or together with the guard.

Rules of thumb:
- Name tests after the rule ("only the preparing doctor may change it"), not the method.
- Test both sides of a boundary (60 minutes allowed, 61 rejected).
- Build aggregates through their public factory and methods, never by poking state.
- Fake only outside knowledge passed into methods (interaction policy, insurance), never
  the aggregate itself; integration tests against the real database cover repositories.
- Assert raised domain events as values (frozen dataclasses compare by value).

The tests below target the templates in `python-templates.md`
(`prescriptions/domain/...`); run them with `python -m pytest tests/unit`.


```python
# tests/unit/test_prescription.py
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from prescriptions.domain.prescription import Prescription, PrescriptionProvided, Status
from prescriptions.domain.values import DomainError, Drug, PatientEmail, SocialSecurityNumber

DOCTOR, OTHER_DOCTOR, PATIENT = uuid4(), uuid4(), uuid4()
NOW = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)


class Interactions:
    def __init__(self, *pairs: tuple[str, str]) -> None:
        self.pairs = {frozenset(p) for p in pairs}

    def conflicts(self, drug: Drug, current: frozenset[Drug]) -> bool:
        return any(frozenset({drug.code, c.code}) in self.pairs for c in current)


def drug(n: int) -> Drug:
    return Drug(f"D{n:02}", f"Drug {n}")


def draft(*codes: int) -> Prescription:
    rx = Prescription.prepare(doctor_id=DOCTOR, patient_id=PATIENT)
    for n in codes:
        rx.add_drug(drug(n), by=DOCTOR, patient_drugs=frozenset(), interactions=Interactions())
    rx.pull_events()
    return rx


def test_at_most_ten_drugs() -> None:
    rx = draft(*range(10))
    with pytest.raises(DomainError, match="at most 10"):
        rx.add_drug(drug(10), by=DOCTOR, patient_drugs=frozenset(), interactions=Interactions())


def test_rejects_adverse_interaction_with_current_drugs() -> None:
    with pytest.raises(DomainError, match="adverse"):
        draft().add_drug(
            drug(2),
            by=DOCTOR,
            patient_drugs=frozenset({drug(1)}),
            interactions=Interactions(("D01", "D02")),
        )


def test_only_the_preparing_doctor_may_change_it() -> None:
    with pytest.raises(DomainError, match="preparing doctor"):
        draft().add_drug(
            drug(1), by=OTHER_DOCTOR, patient_drugs=frozenset(), interactions=Interactions()
        )


def test_provide_requires_valid_insurance() -> None:
    with pytest.raises(DomainError, match="insurance"):
        draft(1).provide(insurance_valid=False, now=NOW)


def test_provided_prescription_is_immutable_and_raises_event() -> None:
    rx = draft(1)
    rx.provide(insurance_valid=True, now=NOW)
    assert rx.pull_events() == (PrescriptionProvided(rx.id, NOW),)
    with pytest.raises(DomainError, match="immutable"):
        rx.add_drug(drug(2), by=DOCTOR, patient_drugs=frozenset(), interactions=Interactions())


@pytest.mark.parametrize(("minutes", "allowed"), [(60, True), (61, False)])
def test_issuing_doctor_may_cancel_within_one_hour(minutes: int, allowed: bool) -> None:
    rx = draft(1)
    rx.provide(insurance_valid=True, now=NOW)
    later = NOW + timedelta(minutes=minutes)
    if allowed:
        rx.cancel(by=DOCTOR, now=later)
        assert rx.status is Status.CANCELLED
    else:
        with pytest.raises(DomainError, match="window"):
            rx.cancel(by=DOCTOR, now=later)


@pytest.mark.parametrize("bad", ["PL-123-12345-123", "12345678901", ""])
def test_social_security_number_rejects_malformed_input(bad: str) -> None:
    with pytest.raises(DomainError):
        SocialSecurityNumber(bad)


def test_email_is_normalised() -> None:
    assert PatientEmail(" Ann@Example.COM ") == PatientEmail("ann@example.com")
```
