"""Registration, login, sessions, password reset and account management."""

from datetime import UTC, datetime, timedelta

from platform_conftest import SAMPLE, H, login, logout, register, reset_link_token


def test_register_logs_in_with_httponly_cookie(client):
    r = register(client)
    assert r.status_code == 201
    assert r.json()["role"] == "student"
    assert "password" not in r.text and "hash" not in r.text
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert client.get("/api/me").json()["email"] == "asha@example.com"


def test_register_rejects_duplicates_weak_passwords_and_bad_input(client):
    assert register(client).status_code == 201
    logout(client)
    assert register(client, name="Other").status_code == 409
    assert register(client, email="ASHA@example.com").status_code == 409  # case-insensitive
    weak = register(client, email="b@example.com", password="password")
    assert weak.status_code == 422 and "number" in weak.json()["detail"]
    assert register(client, email="not-an-email").status_code == 422
    assert register(client, email="c@example.com", name="<script>").status_code == 422


def test_password_is_hashed_never_stored_plain(client):
    register(client)
    from student_platform.db import session_scope
    from student_platform.models import User

    with session_scope() as db:
        stored = db.query(User).one().password_hash
    assert stored.startswith("scrypt$") and "Learning2026" not in stored


def test_login_logout_and_session_revocation(client):
    register(client)
    old_cookie = dict(client.cookies)
    assert logout(client).status_code == 204
    assert client.get("/api/me").status_code == 401
    client.cookies.update(old_cookie)  # replaying the old cookie must not work
    assert client.get("/api/me").status_code == 401
    client.cookies.clear()
    assert login(client, "asha@example.com", "wrong-pass1").status_code == 401
    assert login(client, "nobody@example.com").status_code == 401
    assert login(client, "Asha@Example.com").status_code == 200


def test_account_lockout_after_repeated_failures(client):
    register(client)
    logout(client)
    for _ in range(5):
        assert login(client, "asha@example.com", "wrong-pass1").status_code == 401
    r = login(client, "asha@example.com")  # correct password, but locked
    assert r.status_code == 429


def test_rate_limit_on_login_attempts(client):
    for _ in range(10):
        login(client, "ghost@example.com", "x1")
    assert login(client, "ghost@example.com", "x1").status_code == 429


def test_csrf_header_and_origin_are_enforced(client):
    r = client.post("/api/auth/login", json={"email": "a@example.com", "password": "x"})
    assert r.status_code == 403
    r = client.post(
        "/api/auth/login",
        json={"email": "a@example.com", "password": "x"},
        headers={**H, "Origin": "https://evil.example"},
    )
    assert r.status_code == 403


def test_forgot_and_reset_password_flow(client):
    register(client)
    logout(client)
    unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"}, headers=H)
    known = client.post("/api/auth/forgot-password", json={"email": "asha@example.com"}, headers=H)
    assert unknown.status_code == known.status_code == 202
    assert unknown.json() == known.json()  # no account enumeration
    token = reset_link_token(client.tmp_path)

    bad = client.post("/api/auth/reset-password", json={"token": token, "password": "short"}, headers=H)
    assert bad.status_code == 422
    ok = client.post("/api/auth/reset-password", json={"token": token, "password": "NewPass2026"}, headers=H)
    assert ok.status_code == 200
    again = client.post("/api/auth/reset-password", json={"token": token, "password": "Other2026x"}, headers=H)
    assert again.status_code == 400  # single use
    assert login(client, "asha@example.com", "Learning2026").status_code == 401
    assert login(client, "asha@example.com", "NewPass2026").status_code == 200


def test_reset_revokes_sessions_and_expired_tokens_fail(client):
    register(client)
    session_cookie = dict(client.cookies)
    client.post("/api/auth/forgot-password", json={"email": "asha@example.com"}, headers=H)
    token = reset_link_token(client.tmp_path)
    client.post("/api/auth/reset-password", json={"token": token, "password": "NewPass2026"}, headers=H)
    client.cookies.clear()
    client.cookies.update(session_cookie)
    assert client.get("/api/me").status_code == 401  # logged out everywhere after a reset

    client.cookies.clear()
    client.post("/api/auth/forgot-password", json={"email": "asha@example.com"}, headers=H)
    token = reset_link_token(client.tmp_path)
    from student_platform.db import session_scope
    from student_platform.models import PasswordResetToken

    with session_scope() as db:
        for t in db.query(PasswordResetToken).all():
            t.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    r = client.post("/api/auth/reset-password", json={"token": token, "password": "Third2026x"}, headers=H)
    assert r.status_code == 400


def test_profile_update_and_change_password(client):
    register(client)
    r = client.patch("/api/me", json={"full_name": "Asha K", "class_name": "10-B"}, headers=H)
    assert r.status_code == 200 and r.json()["class_name"] == "10-B"
    assert (
        client.post(
            "/api/me/password", json={"current_password": "nope1234", "new_password": "Fresh2026x"}, headers=H
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/me/password", json={"current_password": "Learning2026", "new_password": "Fresh2026x"}, headers=H
        ).status_code
        == 200
    )
    assert client.get("/api/me").status_code == 200  # current device stays signed in
    logout(client)
    assert login(client, "asha@example.com", "Fresh2026x").status_code == 200


def test_delete_account_removes_all_personal_data(client):
    register(client)
    client.post("/api/predictions", json=SAMPLE, headers=H)
    assert client.request("DELETE", "/api/me", json={"password": "wrong123x"}, headers=H).status_code == 400
    assert client.request("DELETE", "/api/me", json={"password": "Learning2026"}, headers=H).status_code == 204
    from student_platform.db import session_scope
    from student_platform.models import Prediction, User, UserSession

    with session_scope() as db:
        assert db.query(User).count() == 0
        assert db.query(Prediction).count() == 0
        assert db.query(UserSession).count() == 0


def test_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200 and 'id="app"' in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert client.get("/api/health").headers["cache-control"] == "no-store"
