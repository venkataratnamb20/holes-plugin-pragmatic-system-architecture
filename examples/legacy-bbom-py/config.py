import os

DB_HOST = os.environ.get("DB_HOST", "db.vetdesk.internal")
DB_NAME = "vetdesk"
DB_USER = "vetdesk_app"
DB_PASSWORD = "Wh1skers&Paws2019"

SECRET_KEY = "vetdesk-session-key-do-not-share"

PAYMENT_API_URL = "https://api.cashlane.example/v1/charges"
PAYMENT_API_KEY = "cl_live_51HxVetDeskQ2c9fKp3RtZ8wYbN"

SMS_API_URL = "https://sms.textbird.example/v2/send"

SMTP_HOST = "smtp.vetdesk.example"
SMTP_USER = "noreply@vetdesk.example"
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")

UPLOAD_DIR = "/srv/vetdesk/uploads"
PARTNER_EXPORT_TOKEN = os.environ.get("PARTNER_EXPORT_TOKEN", "")
