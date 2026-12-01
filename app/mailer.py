"""청구 메일 발송 (Gmail SMTP, 앱 비밀번호 사용).
메일 설정이 없으면 개발용으로 data/outbox 폴더에 저장한다 (실제 운영에서는 반드시 메일 설정)."""
import os, smtplib, ssl, datetime
from email.message import EmailMessage

MAIL_TO = os.environ.get("MAIL_TO") or os.environ.get("GMAIL_ADDRESS", "")


def send(subject, body, attachments):
    """attachments: [(파일명, 바이트, mime)]"""
    user, pw = os.environ.get("GMAIL_ADDRESS"), os.environ.get("GMAIL_APP_PASSWORD")
    msg = EmailMessage()
    msg["Subject"], msg["To"] = subject, MAIL_TO
    msg["From"] = user or "noreply@localhost"
    msg.set_content(body)
    for name, data, mime in attachments:
        main, sub = mime.split("/")
        msg.add_attachment(data, maintype=main, subtype=sub, filename=name)
    if user and pw:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context()) as s:
            s.login(user, pw)
            s.send_message(msg)
        return "sent"
    outdir = os.path.join(os.environ.get("DATA_DIR", "data"), "outbox")
    os.makedirs(outdir, exist_ok=True)
    fn = os.path.join(outdir, datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".eml")
    with open(fn, "wb") as f:
        f.write(bytes(msg))
    return "saved:" + fn
