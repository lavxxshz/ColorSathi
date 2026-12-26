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
