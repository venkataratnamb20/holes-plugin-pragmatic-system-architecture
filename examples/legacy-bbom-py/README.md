# VetDesk

Clinic back-office for the Paws & Claws veterinary practice: appointments, patients, invoices,
SMS reminders, and the API used by the pet-owner mobile app.

## Run locally

    pip install -r requirements.txt
    python app.py

You need a local Postgres database called `vetdesk`. Apply the SQL files in `migrations/` by hand,
in order.

## Tests

    pytest

The tests talk to the database configured in `config.py`, so run them against your local copy.
