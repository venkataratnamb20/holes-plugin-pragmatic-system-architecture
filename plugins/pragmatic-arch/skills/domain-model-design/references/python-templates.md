# Python templates (stdlib only, Python 3.10+)

Book case: the Prescription aggregate of the Drug Prescription module. Copy the shapes, not
the names. Each block starts with its file path. Inject the clock (`now`) and outside
knowledge (insurance, drug interactions) as parameters so invariants stay unit-testable.

## Value objects

```python
# prescriptions/domain/values.py
from __future__ import annotations

import re
from dataclasses import dataclass


class DomainError(ValueError):
    """A business rule or a value constraint was violated."""


_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_SSN = re.compile(r"[A-Z]{2}-\d{4}-\d{5}-\d{3}")  # country-4-5-3 digits


@dataclass(frozen=True)
class PatientEmail:
    """E-mail address; normalised to lower case, invalid input rejected."""

    value: str

    def __post_init__(self) -> None:
        normalised = self.value.strip().lower()
        if not _EMAIL.fullmatch(normalised):
            raise DomainError("invalid e-mail address")
        object.__setattr__(self, "value", normalised)  # still immutable afterwards


@dataclass(frozen=True)
class SocialSecurityNumber:
    """National number in the CC-1234-12345-123 shape; never printed in full."""

    value: str

    def __post_init__(self) -> None:
        if not _SSN.fullmatch(self.value):
            raise DomainError("malformed social security number")

    def __repr__(self) -> str:
        return f"SocialSecurityNumber('{self.value[:2]}-****')"


@dataclass(frozen=True)
class Drug:
    """A drug identified by its catalogue code; equal by value."""

    code: str
    name: str

    def __post_init__(self) -> None:
        if not self.code.strip() or not self.name.strip():
            raise DomainError("a drug needs a code and a name")
```

## Aggregate root with guarded methods and pending events

```python
# prescriptions/domain/prescription.py
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Protocol
from uuid import UUID, uuid4

from prescriptions.domain.values import DomainError, Drug

MAX_DRUGS = 10
CANCEL_WINDOW = timedelta(hours=1)


class Status(Enum):
    DRAFT = "draft"
    PROVIDED = "provided"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class PrescriptionPrepared:
    prescription_id: UUID
    doctor_id: UUID
    patient_id: UUID


@dataclass(frozen=True)
class DrugAdded:
    prescription_id: UUID
    drug: Drug


@dataclass(frozen=True)
class PrescriptionProvided:
    prescription_id: UUID
    provided_at: datetime


@dataclass(frozen=True)
class PrescriptionCancelled:
    prescription_id: UUID
    cancelled_at: datetime


DomainEvent = PrescriptionPrepared | DrugAdded | PrescriptionProvided | PrescriptionCancelled


class InteractionPolicy(Protocol):
    """Domain service: tells whether a drug conflicts with drugs already taken."""

    def conflicts(self, drug: Drug, current: frozenset[Drug]) -> bool: ...


class Prescription:
    """Aggregate root. The only way to change a prescription and its drugs."""

    def __init__(
        self,
        prescription_id: UUID,
        doctor_id: UUID,
        patient_id: UUID,
        *,
        drugs: tuple[Drug, ...] = (),
        status: Status = Status.DRAFT,
        provided_at: datetime | None = None,
    ) -> None:
        # Also used by the repository to restore state; new ones go through prepare().
        self._id, self._doctor_id, self._patient_id = prescription_id, doctor_id, patient_id
        self._drugs, self._status, self._provided_at = list(drugs), status, provided_at
        self._events: list[DomainEvent] = []

    @classmethod
    def prepare(cls, *, doctor_id: UUID, patient_id: UUID) -> Prescription:
        prescription = cls(uuid4(), doctor_id, patient_id)
        prescription._events.append(PrescriptionPrepared(prescription._id, doctor_id, patient_id))
        return prescription

    @property
    def id(self) -> UUID:
        return self._id

    @property
    def patient_id(self) -> UUID:
        return self._patient_id

    @property
    def status(self) -> Status:
        return self._status

    @property
    def drugs(self) -> tuple[Drug, ...]:
        return tuple(self._drugs)  # a copy: callers cannot mutate the inner list

    def add_drug(
        self,
        drug: Drug,
        *,
        by: UUID,
        patient_drugs: frozenset[Drug],
        interactions: InteractionPolicy,
    ) -> None:
        _require(by == self._doctor_id, "only the preparing doctor may change it")
        _require(self._status is Status.DRAFT, "a provided prescription is immutable")
        _require(len(self._drugs) < MAX_DRUGS, f"at most {MAX_DRUGS} drugs")
        _require(
            not interactions.conflicts(drug, patient_drugs | frozenset(self._drugs)),
            "adverse interaction with current drugs",
        )
        self._drugs.append(drug)
        self._events.append(DrugAdded(self._id, drug))

    def provide(self, *, insurance_valid: bool, now: datetime) -> None:
        _require(self._status is Status.DRAFT, "already provided or cancelled")
        _require(insurance_valid, "valid insurance required")
        self._status, self._provided_at = Status.PROVIDED, now
        self._events.append(PrescriptionProvided(self._id, now))

    def cancel(self, *, by: UUID, now: datetime) -> None:
        provided_at = self._provided_at
        _require(by == self._doctor_id, "only the issuing doctor may cancel")
        if self._status is not Status.PROVIDED or provided_at is None:
            raise DomainError("only a provided prescription can be cancelled")
        _require(now - provided_at <= CANCEL_WINDOW, "the one-hour cancel window has passed")
        self._status = Status.CANCELLED
        self._events.append(PrescriptionCancelled(self._id, now))

    def pull_events(self) -> tuple[DomainEvent, ...]:
        events, self._events = tuple(self._events), []
        return events


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise DomainError(message)
```

## Repository and application service

```python
# prescriptions/application.py
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from prescriptions.domain.prescription import DomainEvent, Prescription


class NotFound(LookupError):
    """The aggregate does not exist (the endpoint maps this to 404)."""


class PrescriptionRepository(Protocol):
    def get(self, prescription_id: UUID) -> Prescription | None: ...
    def save(self, prescription: Prescription, events: Sequence[DomainEvent]) -> None: ...


class InsuranceChecker(Protocol):
    def is_valid(self, patient_id: UUID, on: datetime) -> bool: ...


@dataclass(frozen=True)
class ProvidePrescription:
    prescription_id: UUID


def provide_prescription(
    command: ProvidePrescription,
    *,
    repository: PrescriptionRepository,
    insurance: InsuranceChecker,
    now: Callable[[], datetime],
) -> None:
    """Load one aggregate, call one method, save it with its events (one transaction)."""
    prescription = repository.get(command.prescription_id)
    if prescription is None:
        raise NotFound(str(command.prescription_id))
    at = now()
    prescription.provide(insurance_valid=insurance.is_valid(prescription.patient_id, at), now=at)
    # save() writes the state and the events (outbox rows) in the same transaction;
    # a relay publishes them afterwards. Endpoint: 204 on success, DomainError -> 409.
    repository.save(prescription, prescription.pull_events())
```

Invariant tests for this aggregate: `invariant-tests.md`.
