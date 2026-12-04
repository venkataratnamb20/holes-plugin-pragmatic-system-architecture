# Toolshed

Back-office for a neighbourhood tool library. Members borrow tools (drills, ladders, tile saws,
pressure washers) for up to 14 days, pay a small daily fee, and get reminders when a loan is overdue.

## Architecture in one paragraph

Toolshed is a **modular monolith** (see `docs/adr/0001-modular-monolith.md`). It is one Python
process with four business modules:

| Module | Responsibility | Schema |
|---|---|---|
| `catalog` | Tools, their condition and daily fee | `catalog` |
| `loans` | Borrowing and returning tools, overdue tracking | `loans` |
| `billing` | Invoices for finished loans, late fees, payments | `billing` |
| `notifications` | Member contact details and an outbox of messages to send | `notifications` |

Each module exposes `api.py` (facade) and `events.py` (published events). Everything else in a module
is private. Modules talk to each other through those facades or through the in-process event bus in
`toolshed/shared/events.py`. Each module owns a database schema; migrations live in
`migrations/<module>/`.

## Running the tests

```bash
python3 -m pip install -e ".[test]"   # only pytest is needed
python3 -m pytest -q
```

Tests are split into `tests/unit` (no I/O), `tests/integration` (in-memory SQLite) and `tests/e2e`
(whole application through `toolshed.app.create_app`).
