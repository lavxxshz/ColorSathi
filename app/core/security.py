import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Request
from sqlmodel import Session

from app.core.config import settings
from app.core.db import get_session
from app.models import Profile

SESSION_COOKIE = "session"
SIGNUP_COOKIE = "signup"


def make_token(payload: dict, expires: timedelta) -> str:
    data = {**payload, "exp": datetime.now(timezone.utc) + expires}
    return jwt.encode(data, settings.secret_key, algorithm="HS256")


def read_token(token: Optional[str], purpose: str) -> Optional[dict]:
    if not token:
        return None
    try:
        data = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    if data.get("purpose") != purpose:
        return None
    return data


def _set_cookie(response, name: str, token: str, max_age: int) -> None:
    response.set_cookie(
        name,
        token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def set_session_cookie(response, profile: Profile) -> None:
    lifetime = timedelta(days=settings.session_days)
    token = make_token({"sub": str(profile.id), "purpose": "session"}, lifetime)
    _set_cookie(response, SESSION_COOKIE, token, int(lifetime.total_seconds()))


def set_signup_cookie(response, phone: str) -> None:
    """Short-lived proof that this phone number was verified, used to finish signup."""
    lifetime = timedelta(minutes=15)
    token = make_token({"phone": phone, "purpose": "signup"}, lifetime)
    _set_cookie(response, SIGNUP_COOKIE, token, int(lifetime.total_seconds()))


def signup_phone(request: Request) -> Optional[str]:
    data = read_token(request.cookies.get(SIGNUP_COOKIE), "signup")
    return data.get("phone") if data else None


def optional_profile(
    request: Request, session: Session = Depends(get_session)
) -> Optional[Profile]:
    """The logged-in user, or None. The company always comes from the database row."""
    data = read_token(request.cookies.get(SESSION_COOKIE), "session")
    if not data:
        return None
    try:
        profile_id = uuid.UUID(data["sub"])
    except (KeyError, ValueError):
        return None
    profile = session.get(Profile, profile_id)
    if profile is None or profile.deleted_at is not None:
        return None
    return profile


def require_profile(
    request: Request, profile: Optional[Profile] = Depends(optional_profile)
) -> Profile:
    if profile is None:
        if request.headers.get("hx-request"):
            raise HTTPException(status_code=401, headers={"HX-Redirect": "/login"})
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return profile


def require_role(*roles: str):
    def checker(profile: Profile = Depends(require_profile)) -> Profile:
        if profile.role not in roles:
            raise HTTPException(status_code=403, detail="Not allowed")
        return profile

    return checker
