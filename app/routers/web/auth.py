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
