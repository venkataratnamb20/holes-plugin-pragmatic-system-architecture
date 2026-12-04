"""Smoke tests. They need the vetdesk Postgres database from config.py to be running."""

import pytest

from app import app, get_db


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        with app.app_context():
            db = get_db()
            cur = db.cursor()
            cur.execute("DELETE FROM invoice_items; DELETE FROM invoices; DELETE FROM appointments;")
            cur.execute("DELETE FROM pets; DELETE FROM owners; DELETE FROM staff;")
            cur.execute("INSERT INTO staff (username, password_hash, role) VALUES ('test', md5('test'), 'vet')")
            cur.execute(
                "INSERT INTO owners (id, first_name, last_name, email, mobile_phone, password_hash) "
                "VALUES (1, 'Ada', 'Lovelace', 'ada@example.org', '+4915100000000', md5('secret'))"
            )
            db.commit()
        yield client


def test_staff_login_shows_today(client):
    response = client.post("/login", data={"username": "test", "password": "test"}, follow_redirects=True)
    assert response.status_code == 200
    assert b"Today" in response.data


def test_owner_can_see_invoice_total(client):
    client.post("/login", data={"username": "test", "password": "test"})
    created = client.post("/invoices", json={"owner_id": 1, "items": [{"description": "Checkup", "price_cents": 4200}]})
    invoice_id = created.get_json()["invoice_id"]
    client.post("/api/login", json={"email": "ada@example.org", "password": "secret"})
    response = client.get(f"/api/invoices/{invoice_id}")
    assert response.status_code == 200
    assert response.get_json()["total_cents"] == 4998
