import logging
from datetime import datetime

import psycopg2.extras
import requests

import config
from app import get_db

log = logging.getLogger("vetdesk.billing")

VAT_RATE = 0.19


def _apply_loyalty_discount(total_cents, pet_count):
    if pet_count >= 5:
        return int(total_cents * 0.85)
    if pet_count >= 3:
        return int(total_cents * 0.9)
    return total_cents


def create_invoice(owner_id, items):
    subtotal = sum(int(item["price_cents"]) * int(item.get("qty", 1)) for item in items)
    total = int(round(subtotal * (1 + VAT_RATE)))
    cur = get_db().cursor()
    cur.execute(
        "INSERT INTO invoices (owner_id, issued_at, subtotal_cents, total_cents, status) "
        "VALUES (%s, %s, %s, %s, 'open') RETURNING id",
        (owner_id, datetime.now(), subtotal, total),
    )
    invoice_id = cur.fetchone()[0]
    for item in items:
        cur.execute(
            "INSERT INTO invoice_items (invoice_id, description, price_cents, qty) VALUES (%s, %s, %s, %s)",
            (invoice_id, item["description"], item["price_cents"], item.get("qty", 1)),
        )
    get_db().commit()
    return invoice_id


def get_invoice(invoice_id):
    cur = get_db().cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM invoices WHERE id = %s", (invoice_id,))
    invoice = cur.fetchone()
    if invoice is None:
        return None
    cur.execute("SELECT description, price_cents, qty FROM invoice_items WHERE invoice_id = %s", (invoice_id,))
    invoice["items"] = cur.fetchall()
    return invoice


def add_fee(owner_id, amount_cents, description):
    return create_invoice(owner_id, [{"description": description, "price_cents": amount_cents}])


def charge_card(invoice_id, card_number, expiry, cvv, owner_id):
    invoice = get_invoice(invoice_id)
    log.info("charging card %s exp %s cvv %s for owner %s invoice %s", card_number, expiry, cvv, owner_id, invoice_id)
    resp = requests.post(
        config.PAYMENT_API_URL,
        headers={"Authorization": f"Bearer {config.PAYMENT_API_KEY}"},
        json={"amount": invoice["total_cents"], "currency": "eur", "card": card_number, "exp": expiry, "cvc": cvv},
        timeout=15,
    )
    cur = get_db().cursor()
    cur.execute(
        "INSERT INTO payment_methods (owner_id, card_number, expiry) VALUES (%s, %s, %s) "
        "ON CONFLICT (owner_id) DO UPDATE SET card_number = EXCLUDED.card_number, expiry = EXCLUDED.expiry",
        (owner_id, card_number, expiry),
    )
    if resp.status_code == 200:
        cur.execute("UPDATE invoices SET status = 'paid', paid_at = NOW() WHERE id = %s", (invoice_id,))
    get_db().commit()
    return {"status": "paid" if resp.status_code == 200 else "failed", "invoice_id": invoice_id}
