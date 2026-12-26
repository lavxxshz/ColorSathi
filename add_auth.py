#!/usr/bin/env python3
"""
Adds phone-OTP login, company signup, sessions and company isolation to the project
created by setup_project.py.

Usage (from inside the project folder):
    python add_auth.py
or from anywhere:
    python add_auth.py path/to/paint_app

Files that already exist and differ are backed up as <name>.bak before being replaced.
No new packages are needed.
"""
import shutil
import sys
from pathlib import Path

FILES = {}

FILES["app/core/config.py"] = r'''
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Paint App"
    debug: bool = True
    secret_key: str = "change-me"
    database_url: str = "sqlite:///./dev.db"

    # Login codes
    otp_ttl_minutes: int = 5
    otp_max_attempts: int = 5
    otp_max_requests_per_10_min: int = 5

    # Sessions
    session_days: int = 30
    cookie_secure: bool = False  # set COOKIE_SECURE=true once the site runs on https

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
'''

FILES["app/models/__init__.py"] = r'''
from app.models.tenant import Company, Profile, Site
from app.models.auth import OtpCode

__all__ = ["Company", "Profile", "Site", "OtpCode"]
'''

FILES["app/models/tenant.py"] = r'''
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt: datetime) -> datetime:
    """SQLite returns naive datetimes. Treat them as UTC so comparisons work everywhere."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class Company(SQLModel, table=True):
    """One contractor business = one tenant."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    deleted_at: Optional[datetime] = None


class Profile(SQLModel, table=True):
    """One row per user. role: owner | contractor | employee | client."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    company_id: uuid.UUID = Field(foreign_key="company.id", index=True)
    role: str = "owner"
    full_name: str
    phone: Optional[str] = Field(default=None, index=True)
    preferred_language: str = "en"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    deleted_at: Optional[datetime] = None


class Site(SQLModel, table=True):
    """Pattern for every business table: company_id + timestamps + soft delete."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    company_id: uuid.UUID = Field(foreign_key="company.id", index=True)
    name: str
    address: Optional[str] = None
    client_name: Optional[str] = None
    client_phone: Optional[str] = None
    status: str = "lead"  # lead | quoted | active | done
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    deleted_at: Optional[datetime] = None
'''

FILES["app/models/auth.py"] = r'''
import uuid
from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel

from app.models.tenant import utcnow


class OtpCode(SQLModel, table=True):
    """A one-time login code. Only a hash is stored, never the code itself."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    phone: str = Field(index=True)
    code_hash: str
    attempts: int = 0
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime
    used_at: Optional[datetime] = None
'''

FILES["app/core/security.py"] = r'''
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
'''

FILES["app/services/otp.py"] = r'''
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
'''

FILES["app/routers/web/auth.py"] = r'''
from typing import Optional

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, col, select

from app.core.config import settings
from app.core.db import get_session
from app.core.security import (
    SESSION_COOKIE,
    SIGNUP_COOKIE,
    optional_profile,
    set_session_cookie,
    set_signup_cookie,
    signup_phone,
)
from app.core.templates import templates
from app.models import Company, Profile
from app.services.otp import OtpError, normalize_phone, request_otp, verify_otp

router = APIRouter()


def _login_page(request: Request, error: Optional[str] = None, status_code: int = 200):
    return templates.TemplateResponse(
        request, "login.html", {"profile": None, "error": error}, status_code=status_code
    )


def _verify_page(request: Request, phone: str, error: Optional[str] = None, status_code: int = 200):
    context = {"profile": None, "phone": phone, "error": error, "debug": settings.debug}
    return templates.TemplateResponse(request, "verify.html", context, status_code=status_code)


@router.get("/login")
def login_page(request: Request, profile: Optional[Profile] = Depends(optional_profile)):
    if profile:
        return RedirectResponse("/sites", status_code=303)
    return _login_page(request)


@router.post("/login")
def login_submit(
    request: Request,
    phone: str = Form(...),
    session: Session = Depends(get_session),
):
    try:
        normalized = normalize_phone(phone)
        request_otp(session, normalized)
    except OtpError as exc:
        return _login_page(request, str(exc), 400)
    return _verify_page(request, normalized)


@router.post("/verify")
def verify_submit(
    request: Request,
    phone: str = Form(...),
    code: str = Form(...),
    session: Session = Depends(get_session),
):
    try:
        normalized = normalize_phone(phone)
        verify_otp(session, normalized, code)
    except OtpError as exc:
        return _verify_page(request, phone, str(exc), 400)

    profile = session.exec(
        select(Profile).where(Profile.phone == normalized, col(Profile.deleted_at).is_(None))
    ).first()
    if profile:
        response = RedirectResponse("/sites", status_code=303)
        set_session_cookie(response, profile)
        return response

    response = RedirectResponse("/signup", status_code=303)
    set_signup_cookie(response, normalized)
    return response


@router.get("/signup")
def signup_page(request: Request):
    phone = signup_phone(request)
    if not phone:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(
        request, "signup.html", {"profile": None, "phone": phone, "error": None}
    )


@router.post("/signup")
def signup_submit(
    request: Request,
    company_name: str = Form(...),
    full_name: str = Form(...),
    session: Session = Depends(get_session),
):
    phone = signup_phone(request)
    if not phone:
        return RedirectResponse("/login", status_code=303)

    company_name, full_name = company_name.strip(), full_name.strip()
    if not company_name or not full_name:
        return templates.TemplateResponse(
            request,
            "signup.html",
            {"profile": None, "phone": phone, "error": "Please fill in both fields."},
            status_code=400,
        )

    existing = session.exec(
        select(Profile).where(Profile.phone == phone, col(Profile.deleted_at).is_(None))
    ).first()
    if existing:
        return RedirectResponse("/login", status_code=303)

    company = Company(name=company_name)
    profile = Profile(company_id=company.id, role="owner", full_name=full_name, phone=phone)
    session.add(company)
    session.add(profile)
    session.commit()
    session.refresh(profile)

    response = RedirectResponse("/sites", status_code=303)
    set_session_cookie(response, profile)
    response.delete_cookie(SIGNUP_COOKIE, path="/")
    return response


@router.post("/logout")
def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response
'''

FILES["app/routers/web/pages.py"] = r'''
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session, col, select

from app.core.db import get_session
from app.core.security import optional_profile, require_profile
from app.core.templates import templates
from app.models import Profile, Site

router = APIRouter()


def company_sites(profile: Profile):
    """Every site query starts here, so it can never leave the user's own company."""
    return select(Site).where(
        Site.company_id == profile.company_id, col(Site.deleted_at).is_(None)
    )


@router.get("/", response_class=HTMLResponse)
def home(request: Request, profile: Optional[Profile] = Depends(optional_profile)):
    return templates.TemplateResponse(request, "index.html", {"profile": profile})


@router.get("/sites", response_class=HTMLResponse)
def list_sites(
    request: Request,
    profile: Profile = Depends(require_profile),
    session: Session = Depends(get_session),
):
    sites = session.exec(company_sites(profile).order_by(col(Site.created_at).desc())).all()
    return templates.TemplateResponse(request, "sites.html", {"profile": profile, "sites": sites})


@router.post("/sites", response_class=HTMLResponse)
def create_site(
    request: Request,
    name: str = Form(...),
    address: str = Form(""),
    client_name: str = Form(""),
    profile: Profile = Depends(require_profile),
    session: Session = Depends(get_session),
):
    site = Site(
        company_id=profile.company_id,
        name=name.strip(),
        address=address.strip() or None,
        client_name=client_name.strip() or None,
    )
    session.add(site)
    session.commit()
    session.refresh(site)
    return templates.TemplateResponse(request, "partials/site_row.html", {"site": site})


@router.get("/sites/{site_id}", response_class=HTMLResponse)
def site_detail(
    site_id: uuid.UUID,
    request: Request,
    profile: Profile = Depends(require_profile),
    session: Session = Depends(get_session),
):
    site = session.exec(company_sites(profile).where(Site.id == site_id)).first()
    if site is None:
        raise HTTPException(status_code=404, detail="Site not found")
    return templates.TemplateResponse(
        request, "site_detail.html", {"profile": profile, "site": site}
    )
'''

FILES["app/main.py"] = r'''
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import models  # noqa: F401  (registers tables)
from app.core.config import settings
from app.core.db import init_db
from app.routers.api import health
from app.routers.web import auth, pages

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings.debug and settings.secret_key == "change-me":
        raise RuntimeError("Set a strong SECRET_KEY in .env before running with DEBUG=false")
    init_db()
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.include_router(health.router, prefix="/api/v1")
app.include_router(auth.router)
app.include_router(pages.router)


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    """Served from the site root so the service worker can control every page."""
    return FileResponse(
        BASE_DIR / "static" / "js" / "sw.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )
'''

FILES["app/templates/base.html"] = r'''
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#0f766e">
  <title>{% block title %}Paint App{% endblock %}</title>
  <link rel="manifest" href="/static/manifest.webmanifest">
  <link rel="icon" href="/static/icons/icon-192.png">
  <!-- Development only: build Tailwind properly before launch -->
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://unpkg.com/htmx.org@1.9.12"></script>
</head>
<body class="bg-slate-50 text-slate-900">
  <header class="bg-teal-700 text-white">
    <nav class="mx-auto flex max-w-xl items-center gap-4 p-4">
      <a href="/" class="font-semibold">Paint App</a>
      {% if profile %}
        <a href="/sites" class="text-sm opacity-90">Sites</a>
        <span class="ml-auto text-xs opacity-80">{{ profile.full_name }}</span>
        <form method="post" action="/logout" data-logout>
          <button class="text-sm underline">Log out</button>
        </form>
      {% else %}
        <a href="/login" class="ml-auto text-sm">Log in</a>
      {% endif %}
    </nav>
  </header>
  <main class="mx-auto max-w-xl p-4">
    {% block content %}{% endblock %}
  </main>
  <script src="/static/js/app.js"></script>
</body>
</html>
'''

FILES["app/templates/login.html"] = r'''
{% extends "base.html" %}
{% block title %}Log in{% endblock %}
{% block content %}
<h1 class="mb-4 text-2xl font-semibold">Log in</h1>
{% if error %}
  <p class="mb-3 rounded-lg bg-red-100 p-3 text-sm text-red-800">{{ error }}</p>
{% endif %}
<form method="post" action="/login" class="space-y-3 rounded-xl bg-white p-4 shadow-sm">
  <label for="phone" class="block text-sm text-slate-600">Mobile number</label>
  <input id="phone" name="phone" type="tel" inputmode="tel" autocomplete="tel" required
         placeholder="98765 43210" class="w-full rounded-lg border border-slate-300 p-2">
  <button class="w-full rounded-lg bg-teal-700 p-2 font-medium text-white">Send code</button>
</form>
<p class="mt-3 text-sm text-slate-500">
  New here? Enter your number. After the code you will be asked to create your company.
</p>
{% endblock %}
'''

FILES["app/templates/verify.html"] = r'''
{% extends "base.html" %}
{% block title %}Enter code{% endblock %}
{% block content %}
<h1 class="mb-1 text-2xl font-semibold">Enter the code</h1>
<p class="mb-4 text-sm text-slate-600">We sent a 6-digit code to {{ phone }}.</p>
{% if error %}
  <p class="mb-3 rounded-lg bg-red-100 p-3 text-sm text-red-800">{{ error }}</p>
{% endif %}
<form method="post" action="/verify" class="space-y-3 rounded-xl bg-white p-4 shadow-sm">
  <input type="hidden" name="phone" value="{{ phone }}">
  <input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" required
         placeholder="123456"
         class="w-full rounded-lg border border-slate-300 p-2 text-center text-xl tracking-widest">
  <button class="w-full rounded-lg bg-teal-700 p-2 font-medium text-white">Verify</button>
</form>
{% if debug %}
  <p class="mt-3 text-sm text-amber-700">
    Development mode: the code is printed in the terminal where uvicorn is running.
  </p>
{% endif %}
<p class="mt-3 text-sm"><a href="/login" class="text-teal-700 underline">Use a different number</a></p>
{% endblock %}
'''

FILES["app/templates/signup.html"] = r'''
{% extends "base.html" %}
{% block title %}Create company{% endblock %}
{% block content %}
<h1 class="mb-1 text-2xl font-semibold">Create your company</h1>
<p class="mb-4 text-sm text-slate-600">{{ phone }} is verified.</p>
{% if error %}
  <p class="mb-3 rounded-lg bg-red-100 p-3 text-sm text-red-800">{{ error }}</p>
{% endif %}
<form method="post" action="/signup" class="space-y-3 rounded-xl bg-white p-4 shadow-sm">
  <input name="company_name" required placeholder="Company name"
         class="w-full rounded-lg border border-slate-300 p-2">
  <input name="full_name" required placeholder="Your name"
         class="w-full rounded-lg border border-slate-300 p-2">
  <button class="w-full rounded-lg bg-teal-700 p-2 font-medium text-white">Create and continue</button>
</form>
{% endblock %}
'''

FILES["app/templates/site_detail.html"] = r'''
{% extends "base.html" %}
{% block title %}{{ site.name }}{% endblock %}
{% block content %}
<a href="/sites" class="text-sm text-teal-700">&larr; All sites</a>
<h1 class="mb-3 mt-2 text-2xl font-semibold">{{ site.name }}</h1>
<dl class="space-y-2 rounded-xl bg-white p-4 shadow-sm text-sm">
  <div><dt class="text-slate-500">Status</dt><dd>{{ site.status }}</dd></div>
  <div><dt class="text-slate-500">Address</dt><dd>{{ site.address or "-" }}</dd></div>
  <div><dt class="text-slate-500">Client</dt><dd>{{ site.client_name or "-" }}</dd></div>
</dl>
<p class="mt-4 text-sm text-slate-500">Quotation, payments, materials and warranty will appear here.</p>
{% endblock %}
'''

FILES["app/templates/partials/site_row.html"] = r'''
<li class="rounded-xl bg-white p-4 shadow-sm">
  <div class="flex items-center justify-between">
    <a href="/sites/{{ site.id }}" class="font-medium text-teal-800">{{ site.name }}</a>
    <span class="rounded-full bg-teal-100 px-2 py-0.5 text-xs text-teal-800">{{ site.status }}</span>
  </div>
  {% if site.address %}<div class="text-sm text-slate-600">{{ site.address }}</div>{% endif %}
  {% if site.client_name %}<div class="text-sm text-slate-500">Client: {{ site.client_name }}</div>{% endif %}
</li>
'''

FILES["app/static/js/sw.js"] = r'''
// Network first, fall back to the cache when offline.
// Only real page and file responses are cached (never redirects), and the cache is
// cleared on logout (see app.js) so a shared phone does not keep the previous user's pages.
const CACHE = 'paint-app-shell-v2';
const SHELL = ['/static/js/app.js', '/static/manifest.webmanifest'];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (response.ok && !response.redirected && response.type === 'basic') {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(event.request, copy));
        }
        return response;
      })
      .catch(() => caches.match(event.request))
  );
});
'''

FILES["app/static/js/app.js"] = r'''
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch((err) => console.warn('SW failed', err));
  });
}

// On logout, wipe cached pages first so the next person on this phone sees nothing of yours.
document.addEventListener('submit', async (event) => {
  const form = event.target;
  if (!form.matches || !form.matches('form[data-logout]')) return;
  event.preventDefault();
  try {
    const keys = await caches.keys();
    await Promise.all(keys.map((key) => caches.delete(key)));
  } catch (err) {
    console.warn('Cache clear failed', err);
  }
  form.submit();
});
'''

FILES["tests/conftest.py"] = r'''
import os

# Must be set before the app is imported so tests never touch your real dev.db.
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["DEBUG"] = "true"
os.environ["SECRET_KEY"] = "test-secret-key-only-for-tests-0123456789abcdef"

import pytest  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

from app.core.db import engine  # noqa: E402
from app.main import app  # noqa: E402,F401  (imports all models)


@pytest.fixture(autouse=True)
def fresh_db():
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)
    yield


@pytest.fixture
def sms(monkeypatch):
    """Captures the last SMS per phone number instead of printing it."""
    sent = {}

    def fake_send_sms(phone, message):
        sent[phone] = message

    monkeypatch.setattr("app.services.otp.send_sms", fake_send_sms)
    return sent
'''

FILES["tests/test_auth_isolation.py"] = r'''
import re

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.db import engine
from app.main import app
from app.models import Site
from app.services.otp import OtpError, normalize_phone


def code_for(sms, phone):
    return re.search(r"\b(\d{6})\b", sms[phone]).group(1)


def sign_up(client, sms, raw_phone, company, name):
    phone = normalize_phone(raw_phone)
    response = client.post("/login", data={"phone": raw_phone})
    assert response.status_code == 200
    response = client.post(
        "/verify", data={"phone": phone, "code": code_for(sms, phone)}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/signup"
    response = client.post(
        "/signup", data={"company_name": company, "full_name": name}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/sites"


def test_normalize_phone():
    assert normalize_phone("98765 43210") == "+919876543210"
    assert normalize_phone("+91 98765-43210") == "+919876543210"
    assert normalize_phone("098765 43210") == "+919876543210"
    with pytest.raises(OtpError):
        normalize_phone("12345")


def test_sites_requires_login():
    with TestClient(app) as client:
        response = client.get("/sites", follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/login"


def test_garbage_cookie_is_not_a_login():
    with TestClient(app) as client:
        client.cookies.set("session", "not-a-real-token")
        response = client.get("/sites", follow_redirects=False)
        assert response.status_code == 303


def test_signup_then_login_again(sms):
    with TestClient(app) as first:
        sign_up(first, sms, "9876543210", "Rang Painters", "Ravi")
        assert first.get("/sites").status_code == 200

    # A new browser with the same phone goes straight to /sites after the code.
    with TestClient(app) as second:
        phone = normalize_phone("9876543210")
        second.post("/login", data={"phone": "9876543210"})
        response = second.post(
            "/verify",
            data={"phone": phone, "code": code_for(sms, phone)},
            follow_redirects=False,
        )
        assert response.headers["location"] == "/sites"
        assert second.get("/sites").status_code == 200


def test_wrong_code_rejected(sms):
    with TestClient(app) as client:
        client.post("/login", data={"phone": "9876543210"})
        phone = normalize_phone("9876543210")
        real = code_for(sms, phone)
        wrong = "000000" if real != "000000" else "111111"
        response = client.post(
            "/verify", data={"phone": phone, "code": wrong}, follow_redirects=False
        )
        assert response.status_code == 400
        assert client.get("/sites", follow_redirects=False).status_code == 303


def test_code_cannot_be_reused(sms):
    with TestClient(app) as client:
        client.post("/login", data={"phone": "9876543210"})
        phone = normalize_phone("9876543210")
        code = code_for(sms, phone)
        first = client.post("/verify", data={"phone": phone, "code": code}, follow_redirects=False)
        assert first.status_code == 303
        second = client.post("/verify", data={"phone": phone, "code": code}, follow_redirects=False)
        assert second.status_code == 400


def test_too_many_wrong_attempts_locks_the_code(sms):
    with TestClient(app) as client:
        client.post("/login", data={"phone": "9876543210"})
        phone = normalize_phone("9876543210")
        real = code_for(sms, phone)
        wrong = "000000" if real != "000000" else "111111"
        for _ in range(5):
            client.post("/verify", data={"phone": phone, "code": wrong}, follow_redirects=False)
        response = client.post(
            "/verify", data={"phone": phone, "code": real}, follow_redirects=False
        )
        assert response.status_code == 400


def test_code_requests_are_rate_limited(sms):
    with TestClient(app) as client:
        statuses = [
            client.post("/login", data={"phone": "9876543210"}).status_code for _ in range(6)
        ]
        assert statuses[:5] == [200] * 5
        assert statuses[5] == 400


def test_logout_ends_the_session(sms):
    with TestClient(app) as client:
        sign_up(client, sms, "9876543210", "Rang Painters", "Ravi")
        response = client.post("/logout", follow_redirects=False)
        assert response.status_code == 303
        assert client.get("/sites", follow_redirects=False).status_code == 303


def test_company_isolation(sms):
    with TestClient(app) as a, TestClient(app) as b:
        sign_up(a, sms, "9876543210", "Company A", "Alice")
        sign_up(b, sms, "9123456780", "Company B", "Bob")

        a.post("/sites", data={"name": "Secret A site"})
        b.post("/sites", data={"name": "Plain B site"})

        assert "Secret A site" in a.get("/sites").text
        page_b = b.get("/sites").text
        assert "Plain B site" in page_b
        assert "Secret A site" not in page_b

        with Session(engine) as session:
            a_site = session.exec(select(Site).where(Site.name == "Secret A site")).one()
        assert a.get(f"/sites/{a_site.id}").status_code == 200
        assert b.get(f"/sites/{a_site.id}").status_code == 404
'''


def write(root: Path, relative: str, content: str) -> None:
    path = root / relative
    new_text = content.lstrip("\n")
    if path.exists():
        if path.read_text(encoding="utf-8") == new_text:
            print(f"  same     {relative}")
            return
        backup = path.with_name(path.name + ".bak")
        shutil.copy(path, backup)
        print(f"  replace  {relative}  (old version saved as {backup.name})")
    else:
        print(f"  create   {relative}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new_text, encoding="utf-8")


def update_gitignore(root: Path) -> None:
    path = root / ".gitignore"
    existing = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    missing = [line for line in ("test.db", "*.bak") if line not in existing]
    if missing:
        with path.open("a", encoding="utf-8") as handle:
            handle.write("\n" + "\n".join(missing) + "\n")
        print(f"  update   .gitignore  (added {', '.join(missing)})")


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    if not (root / "app" / "main.py").exists():
        sys.exit(
            f"{root} does not look like the project folder (app/main.py not found).\n"
            "Run this from inside paint_app, or pass the folder path."
        )

    print(f"\nAdding login and company isolation to {root}\n")
    for relative, content in FILES.items():
        write(root, relative, content)
    update_gitignore(root)

    print(
        "\nDone. Next steps:\n"
        "  1. Delete the old dev.db (it holds demo sites that belong to no user).\n"
        "  2. In .env set a strong SECRET_KEY, for example:\n"
        '       python -c "import secrets; print(secrets.token_urlsafe(48))"\n'
        "  3. pytest\n"
        "  4. uvicorn app.main:app --reload\n"
        "     Open http://127.0.0.1:8000/login. The login code is printed in this terminal.\n"
    )


if __name__ == "__main__":
    main()