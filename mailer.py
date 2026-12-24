import base64
from email.message import EmailMessage
from email.policy import SMTP
import hashlib
from io import BytesIO
from pathlib import Path

import requests

from integrations import IntegrationError, open_db, valid_email


GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.send"


def application_email(recipient, subject, body, upload, sender=""):
    if not valid_email(recipient) or not subject or not body:
        raise ValueError("Completá un destinatario válido, el asunto y el mensaje.")
    if "\r" in subject or "\n" in subject:
        raise ValueError("El asunto debe ocupar una sola línea.")
    message = EmailMessage(policy=SMTP)
    message["To"] = recipient
    if valid_email(sender):
        message["From"] = sender
    message["Subject"] = subject
    message.set_content(body)
    has_pdf = bool(upload and upload.filename)
    if has_pdf:
        data = upload.read(8 * 1024 * 1024 + 1)
        try:
            from pypdf import PdfReader
            if len(data) > 8 * 1024 * 1024 or not data.startswith(b"%PDF-") or not PdfReader(BytesIO(data)).pages:
                raise ValueError()
        except Exception as error:
            raise ValueError("Elegí un PDF válido de hasta 8 MB.") from error
        name = Path(upload.filename.replace("\\", "/")).name.replace("\r", "").replace("\n", "")[:160]
        message.add_attachment(data, maintype="application", subtype="pdf", filename=name or "CV.pdf")
    return message, has_pdf


def send_with_gmail(instance, headers, message, offer_id):
    # Reserve the content before the network call. A lost response must not trigger a second send.
    digest = hashlib.sha256()
    digest.update(offer_id.encode())
    for header in ("From", "To", "Subject"):
        digest.update(str(message[header]).encode())
        digest.update(b"\x00")
    for part in message.walk():
        if not part.is_multipart():
            digest.update(part.get_payload(decode=True) or b"")
    key = digest.hexdigest()
    with open_db(instance) as db:
        db.execute("CREATE TABLE IF NOT EXISTS email_attempts (fingerprint TEXT PRIMARY KEY, status TEXT NOT NULL)")
        inserted = db.execute("INSERT OR IGNORE INTO email_attempts VALUES (?, 'pending')", (key,)).rowcount
        if not inserted:
            status = db.execute("SELECT status FROM email_attempts WHERE fingerprint = ?", (key,)).fetchone()[0]
            if status == "sent":
                raise ValueError("Este correo ya se envió. Revisá Enviados en Gmail.")
            raise ValueError("Hay un envío sin confirmar. Revisá Enviados en Gmail antes de volver a postular.")
    try:
        response = requests.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", headers=headers,
                                 json={"raw": base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")}, timeout=25)
    except requests.RequestException as error:
        raise IntegrationError("Gmail no confirmó el envío. Revisá Enviados en Gmail.") from error
    if 400 <= response.status_code < 500:
        with open_db(instance) as db:
            db.execute("DELETE FROM email_attempts WHERE fingerprint = ?", (key,))
        raise ValueError(f"Gmail rechazó el correo ({response.status_code}). Revisá la configuración de Gmail y el destinatario.")
    if not response.ok:
        raise IntegrationError("Gmail no confirmó el envío. Revisá Enviados en Gmail.")
    with open_db(instance) as db:
        db.execute("UPDATE email_attempts SET status = 'sent' WHERE fingerprint = ?", (key,))

