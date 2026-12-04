import hashlib
import hmac
import logging
import os
from datetime import datetime, timedelta

import psycopg2
import psycopg2.extras
import requests
from flask import Flask, abort, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.utils import secure_filename

import billing
import config
import reports
from models import Appointment, Slot
from utils import format_money, send_email

app = Flask(__name__)
app.secret_key = config.SECRET_KEY
app.config["UPLOAD_DIR"] = config.UPLOAD_DIR
app.jinja_env.filters["money"] = format_money

logging.basicConfig(level=logging.DEBUG)
log = logging.getLogger("vetdesk")


def get_db():
    if "db" not in g:
        g.db = psycopg2.connect(
            host=config.DB_HOST,
            dbname=config.DB_NAME,
            user=config.DB_USER,
            password=config.DB_PASSWORD,
        )
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def login_required(view):
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    wrapper.__name__ = view.__name__
    return wrapper


def current_owner_id():
    return session.get("owner_id")


@app.route("/health")
def health():
    return {"status": "ok"}


@app.route("/")
@login_required
def index():
    cur = get_db().cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT a.id, a.starts_at, a.kind, a.vet_name, p.name AS pet_name "
        "FROM appointments a JOIN pets p ON p.id = a.pet_id "
        "WHERE a.starts_at::date = CURRENT_DATE AND a.status = 'booked' ORDER BY a.starts_at"
    )
    return render_template("base.html", title="Today", appointments=cur.fetchall())


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]
        log.info(f"login attempt user={username} password={password}")
        cur = get_db().cursor()
        cur.execute(
            "SELECT id, role FROM staff WHERE username = %s AND password_hash = %s",
            (username, hashlib.md5(password.encode()).hexdigest()),
        )
        row = cur.fetchone()
        if row:
            session["user_id"], session["role"] = row
            return redirect(url_for("index"))
        return render_template("base.html", title="Login", error="Wrong username or password"), 401
    return render_template("base.html", title="Login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/patients/search")
@login_required
def search_patients():
    q = request.args.get("q", "")
    cur = get_db().cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT p.id, p.name, p.species, o.last_name FROM pets p JOIN owners o ON o.id = p.owner_id "
        f"WHERE p.name ILIKE '%{q}%' OR o.last_name ILIKE '%{q}%' ORDER BY p.name LIMIT 50"
    )
    rows = cur.fetchall()
    if not rows:
        return f"<p>No patients found for <b>{q}</b>.</p>"
    return render_template("search.html", rows=rows, q=q)


@app.route("/patients/<int:pet_id>")
@login_required
def patient(pet_id):
    cur = get_db().cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM pets WHERE id = %s", (pet_id,))
    pet = cur.fetchone()
    if pet is None:
        abort(404)
    cur.execute("SELECT * FROM owners WHERE id = %s", (pet["owner_id"],))
    owner = cur.fetchone()
    cur.execute("SELECT * FROM visit_notes WHERE pet_id = %s ORDER BY created_at DESC", (pet_id,))
    notes = cur.fetchall()
    for note in notes:
        note["text"] = note["text"].replace("\n", "<br>")
    return render_template("patient.html", pet=pet, owner=owner, notes=notes)


@app.route("/patients/<int:pet_id>/xrays", methods=["POST"])
@login_required
def upload_xray(pet_id):
    upload = request.files["file"]
    data = upload.read()
    name = secure_filename(upload.filename)
    path = os.path.join(app.config["UPLOAD_DIR"], f"{pet_id}_{name}")
    with open(path, "wb") as out:
        out.write(data)
    cur = get_db().cursor()
    cur.execute("INSERT INTO xrays (pet_id, path, size_bytes) VALUES (%s, %s, %s)", (pet_id, path, len(data)))
    get_db().commit()
    return redirect(url_for("patient", pet_id=pet_id))


@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json()
    cur = get_db().cursor()
    cur.execute(
        "SELECT id FROM owners WHERE email = %s AND password_hash = %s",
        (data["email"].lower(), hashlib.md5(data["password"].encode()).hexdigest()),
    )
    row = cur.fetchone()
    if row is None:
        return jsonify(error="invalid credentials"), 401
    session["owner_id"] = row[0]
    return jsonify(owner_id=row[0])


@app.route("/api/pets")
def api_my_pets():
    owner_id = current_owner_id()
    if owner_id is None:
        return jsonify(error="unauthorized"), 401
    cur = get_db().cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT id, name, species, birth_date FROM pets WHERE owner_id = %s", (owner_id,))
    return jsonify(pets=cur.fetchall())


@app.route("/api/pets/<int:pet_id>/records")
def api_pet_records(pet_id):
    if current_owner_id() is None:
        return jsonify(error="unauthorized"), 401
    cur = get_db().cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT id, created_at, diagnosis, treatment, vet_name FROM visit_notes WHERE pet_id = %s",
        (pet_id,),
    )
    return jsonify(records=cur.fetchall())


@app.route("/api/invoices/<int:invoice_id>")
def api_invoice(invoice_id):
    if current_owner_id() is None:
        return jsonify(error="unauthorized"), 401
    invoice = billing.get_invoice(invoice_id)
    if invoice is None:
        abort(404)
    return jsonify(invoice)


@app.route("/invoices", methods=["POST"])
@login_required
def create_invoice():
    data = request.get_json()
    invoice_id = billing.create_invoice(int(data["owner_id"]), data["items"])
    return jsonify(invoice_id=invoice_id), 201


@app.route("/api/invoices/<int:invoice_id>/pay", methods=["POST"])
def pay_invoice(invoice_id):
    owner_id = current_owner_id()
    if owner_id is None:
        return jsonify(error="unauthorized"), 401
    data = request.get_json()
    result = billing.charge_card(invoice_id, data["card_number"], data["expiry"], data["cvv"], owner_id)
    return jsonify(result)


@app.route("/appointments", methods=["POST"])
@login_required
def create_appointment():
    cur = get_db().cursor()
    cur.execute(
        "INSERT INTO appointments (pet_id, owner_id, vet_name, kind, starts_at, status) "
        "VALUES (%s, %s, %s, %s, %s, 'booked') RETURNING id",
        (
            request.form["pet_id"],
            request.form["owner_id"],
            request.form["vet_name"],
            request.form.get("kind", "checkup"),
            request.form["starts_at"],
        ),
    )
    appt_id = cur.fetchone()[0]
    get_db().commit()
    return redirect(url_for("appointment_detail", appt_id=appt_id))


@app.route("/appointments/<int:appt_id>")
@login_required
def appointment_detail(appt_id):
    cur = get_db().cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM appointments WHERE id = %s", (appt_id,))
    appt = cur.fetchone()
    if appt is None:
        abort(404)
    return render_template("base.html", title=f"Appointment {appt_id}", appointment=appt)


@app.route("/api/appointments/<int:appt_id>/cancel", methods=["POST"])
def cancel_appointment(appt_id):
    owner_id = current_owner_id()
    if owner_id is None:
        return jsonify(error="unauthorized"), 401
    cur = get_db().cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT id, pet_id, owner_id, vet_name, kind, starts_at, status, cancel_fee_cents "
        "FROM appointments WHERE id = %s",
        (appt_id,),
    )
    row = cur.fetchone()
    if row is None:
        abort(404)
    appt = Appointment(**row)
    if appt.owner_id != owner_id:
        return jsonify(error="forbidden"), 403
    if appt.status in ("cancelled", "completed"):
        return jsonify(error=f"appointment is {appt.status}"), 409
    hours_left = (appt.starts_at - datetime.now()).total_seconds() / 3600
    fee = 0
    if hours_left < 24:
        fee = 2500 if appt.kind == "surgery" else 1500
    appt.status = "cancelled"
    appt.cancel_fee_cents = fee
    cur.execute(
        "UPDATE appointments SET status = %s, cancel_fee_cents = %s WHERE id = %s",
        (appt.status, appt.cancel_fee_cents, appt.id),
    )
    get_db().commit()
    if fee:
        billing.add_fee(appt.owner_id, fee, f"Late cancellation of appointment {appt.id}")
    return jsonify(status=appt.status, fee_cents=fee)


@app.route("/api/booking/slots")
def booking_slots():
    day = datetime.strptime(request.args["date"], "%Y-%m-%d")
    species = request.args.get("species", "dog")
    vet = request.args.get("vet")
    cur = get_db().cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT vet_name, start_hour, end_hour FROM vet_schedules "
        "WHERE weekday = %s AND %s = ANY(species) AND (%s IS NULL OR vet_name = %s)",
        (day.weekday(), species, vet, vet),
    )
    schedules = cur.fetchall()
    cur.execute(
        "SELECT vet_name, starts_at FROM appointments WHERE starts_at::date = %s AND status = 'booked'",
        (day.date(),),
    )
    taken = {(r["vet_name"], r["starts_at"].replace(tzinfo=None)) for r in cur.fetchall()}
    slots = []
    for s in schedules:
        t = day.replace(hour=s["start_hour"])
        while t.hour < s["end_hour"]:
            if (s["vet_name"], t) not in taken:
                slots.append(Slot(vet_name=s["vet_name"], starts_at=t, minutes=30))
            t += timedelta(minutes=30)
    return jsonify(slots=[{"vet": x.vet_name, "starts_at": x.starts_at.isoformat()} for x in slots])


@app.route("/api/booking", methods=["POST"])
def book():
    owner_id = current_owner_id()
    if owner_id is None:
        return jsonify(error="unauthorized"), 401
    data = request.get_json()
    cur = get_db().cursor()
    cur.execute(
        "INSERT INTO appointments (pet_id, owner_id, vet_name, kind, starts_at, status, booked_online) "
        "VALUES (%s, %s, %s, %s, %s, 'booked', TRUE) RETURNING id",
        (data["pet_id"], owner_id, data["vet"], data.get("kind", "checkup"), data["starts_at"]),
    )
    appt_id = cur.fetchone()[0]
    cur.execute("SELECT email, first_name FROM owners WHERE id = %s", (owner_id,))
    email, first_name = cur.fetchone()
    get_db().commit()
    send_email(
        email,
        "Your appointment is booked",
        f"Hi {first_name}, see you on {data['starts_at']} with {data['vet']}.",
    )
    return jsonify(appointment_id=appt_id), 201


@app.route("/reminders/send", methods=["POST"])
@login_required
def send_reminders():
    cur = get_db().cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT a.id, o.mobile_phone, o.first_name, p.name AS pet_name, a.starts_at "
        "FROM appointments a JOIN pets p ON p.id = a.pet_id JOIN owners o ON o.id = a.owner_id "
        "WHERE a.starts_at::date = CURRENT_DATE + 1 AND a.status = 'booked' AND a.reminded_at IS NULL"
    )
    sent = 0
    for row in cur.fetchall():
        text = f"Hi {row['first_name']}, reminder: {row['pet_name']} has an appointment at {row['starts_at']:%H:%M} tomorrow."
        resp = requests.post(config.SMS_API_URL, json={"to": row["mobile_phone"], "text": text}, timeout=5)
        if resp.ok:
            cur.execute("UPDATE appointments SET reminded_at = NOW() WHERE id = %s", (row["id"],))
            sent += 1
    get_db().commit()
    log.info("sent %d reminders", sent)
    return {"sent": sent}


@app.route("/api/appointments/export")
def export_appointments():
    token = request.headers.get("X-Partner-Token", "")
    if not config.PARTNER_EXPORT_TOKEN or not hmac.compare_digest(token, config.PARTNER_EXPORT_TOKEN):
        abort(403)
    limit = int(request.args.get("limit", 500000))
    cur = get_db().cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT a.id, a.starts_at, a.kind, a.status, p.name AS pet_name, p.species, "
        "o.first_name, o.last_name, o.email, o.mobile_phone "
        "FROM appointments a JOIN pets p ON p.id = a.pet_id JOIN owners o ON o.id = a.owner_id "
        "ORDER BY a.starts_at DESC LIMIT %s",
        (limit,),
    )
    return jsonify(appointments=cur.fetchall())


@app.route("/debug/config")
def debug_config():
    return jsonify({key: str(getattr(config, key)) for key in dir(config) if key.isupper()})


@app.route("/internal/reindex", methods=["GET", "POST"])
def reindex():
    cur = get_db().cursor()
    cur.execute("REFRESH MATERIALIZED VIEW patient_search")
    get_db().commit()
    return {"status": "reindexed", "at": datetime.now().isoformat()}


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
