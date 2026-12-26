import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from sqlmodel import Session, col, select

from app.core.config import settings
from app.models import OtpCode
from app.models.tenant import as_utc, utcnow


class OtpError(Exception):
    """Raised with a message that is safe to show to the user."""


def normalize_phone(raw: str) -> str:
    """Turn user input into +<country><number>. Ten digits are treated as Indian numbers."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 10:
        digits = "91" + digits
    elif len(digits) == 11 and digits.startswith("0"):
        digits = "91" + digits[1:]
    if not 11 <= len(digits) <= 15:
        raise OtpError("Enter a valid mobile number.")
    return "+" + digits


def _hash(phone: str, code: str) -> str:
    key = settings.secret_key.encode()
    return hmac.new(key, f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def send_sms(phone: str, message: str) -> None:
    """Development: print the message in the terminal. Production: plug in an SMS provider."""
    if settings.debug:
        print(f"\n[DEV SMS] to {phone}: {message}\n", flush=True)
        return
    raise RuntimeError("No SMS provider configured. Add one in app/services/otp.py (send_sms).")


def request_otp(session: Session, phone: str) -> None:
    now = utcnow()
    rows = session.exec(
        select(OtpCode)
        .where(OtpCode.phone == phone)
        .order_by(col(OtpCode.created_at).desc())
        .limit(20)
    ).all()
    recent = [r for r in rows if as_utc(r.created_at) > now - timedelta(minutes=10)]
    if len(recent) >= settings.otp_max_requests_per_10_min:
        raise OtpError("Too many codes requested. Please try again in a few minutes.")

    code = f"{secrets.randbelow(1_000_000):06d}"
    session.add(
        OtpCode(
            phone=phone,
            code_hash=_hash(phone, code),
            expires_at=now + timedelta(minutes=settings.otp_ttl_minutes),
        )
    )
    session.commit()
    send_sms(phone, f"Your Paint App code is {code}. It expires in {settings.otp_ttl_minutes} minutes.")


def verify_otp(session: Session, phone: str, code: str) -> None:
    now = utcnow()
    row = session.exec(
        select(OtpCode)
        .where(OtpCode.phone == phone, col(OtpCode.used_at).is_(None))
        .order_by(col(OtpCode.created_at).desc())
    ).first()
    if row is None or as_utc(row.expires_at) < now:
        raise OtpError("This code has expired. Please request a new one.")
    if row.attempts >= settings.otp_max_attempts:
        raise OtpError("Too many wrong attempts. Please request a new code.")

    row.attempts += 1
    if not hmac.compare_digest(row.code_hash, _hash(phone, (code or "").strip())):
        session.add(row)
        session.commit()
        raise OtpError("Wrong code. Please check and try again.")

    row.used_at = now
    session.add(row)
    session.commit()
