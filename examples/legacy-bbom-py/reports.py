import csv
import os
from datetime import date

from flask import request, send_file, send_from_directory
from werkzeug.utils import secure_filename

import billing
from app import app, get_db, login_required

EXPORT_DIR = "/srv/vetdesk/exports"


@app.route("/reports/revenue")
@login_required
def revenue_report():
    sort = request.args.get("sort", "month")
    cur = get_db().cursor()
    cur.execute(
        "SELECT to_char(date_trunc('month', issued_at), 'YYYY-MM') AS month, SUM(total_cents) AS revenue "
        "FROM invoices GROUP BY 1 ORDER BY " + sort
    )
    path = os.path.join(EXPORT_DIR, f"revenue-{date.today():%Y-%m}.csv")
    with open(path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["month", "revenue_cents"])
        writer.writerows(cur.fetchall())
    return {"file": path}


@app.route("/reports/download")
@login_required
def download_report():
    path = request.args.get("file")
    return send_file(path, as_attachment=True)


@app.route("/reports/monthly/<month>")
@login_required
def monthly_report(month):
    return send_from_directory(EXPORT_DIR, secure_filename(f"revenue-{month}.csv"), as_attachment=True)


def apply_loyalty_credits():
    """Run by cron on the 1st of the month."""
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT owner_id, COUNT(*) FROM pets GROUP BY owner_id HAVING COUNT(*) >= 3")
    for owner_id, pet_count in cur.fetchall():
        cur.execute("SELECT id, total_cents FROM invoices WHERE owner_id = %s AND status = 'open'", (owner_id,))
        for invoice_id, total in cur.fetchall():
            new_total = billing._apply_loyalty_discount(total, pet_count)
            cur.execute("UPDATE invoices SET total_cents = %s WHERE id = %s", (new_total, invoice_id))
    db.commit()
