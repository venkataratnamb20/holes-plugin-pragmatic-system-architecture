from dataclasses import dataclass
from datetime import date, datetime


@dataclass
class Owner:
    id: int
    first_name: str
    last_name: str
    email: str
    mobile_phone: str
    address: str


@dataclass
class Pet:
    id: int
    owner_id: int
    name: str
    species: str
    birth_date: date


@dataclass
class Appointment:
    id: int
    pet_id: int
    owner_id: int
    vet_name: str
    kind: str
    starts_at: datetime
    status: str
    cancel_fee_cents: int = 0


@dataclass
class Invoice:
    id: int
    owner_id: int
    issued_at: datetime
    subtotal_cents: int
    total_cents: int
    status: str


@dataclass
class Slot:
    vet_name: str
    starts_at: datetime
    minutes: int
