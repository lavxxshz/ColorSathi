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
