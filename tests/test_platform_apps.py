"""App downloads, release management, update feeds, notifications and PWA endpoints."""

import io
import struct
import zipfile

import pytest
from platform_conftest import H, login, logout, make_admin, register


def fake_apk(signed=True) -> bytes:
    buf = io.BytesIO()

    # Fixed timestamps: the same bytes every call (the clock could otherwise tick over between two calls).
    def entry(name):
        return zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))

    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(entry("AndroidManifest.xml"), b"\x03\x00\x08\x00manifest")
        z.writestr(entry("classes.dex"), b"dex\n035\x00")
        if signed:
            z.writestr(entry("META-INF/CERT.RSA"), b"sig")
    return buf.getvalue()


def fake_exe() -> bytes:
    head = bytearray(512)
    head[0:2] = b"MZ"
    struct.pack_into("<I", head, 0x3C, 0x80)
    head[0x80:0x84] = b"PE\0\0"
    return bytes(head) + b"installer payload"


@pytest.fixture
def admin_client(client):
    make_admin()
    assert login(client, "admin@example.com", "AdminPass2026").status_code == 200
    return client


def upload(c, platform, version, content, name, notes="First release"):
    return c.post(
        "/api/admin/apps/releases",
        data={"platform": platform, "version": version, "notes": notes},
        files={"file": (name, content, "application/octet-stream")},
        headers=H,
    )


def test_upload_validates_real_packages(admin_client):
    c = admin_client
    r = upload(c, "android", "1.0.0", fake_apk(), "app.apk")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "draft" and body["file_name"] == "StudentPlatform-android-1.0.0.apk"
    assert len(body["sha256"]) == 64 and body["size_bytes"] > 0
    assert upload(c, "android", "1.0.1", b"just some text", "fake.apk").status_code == 422
    unsigned = upload(c, "android", "1.0.2", fake_apk(signed=False), "unsigned.apk")
    assert unsigned.status_code == 422 and "not signed" in unsigned.json()["detail"]
    assert upload(c, "windows", "1.0.0", b"MZ but nothing else", "x.exe").status_code == 422
    assert upload(c, "windows", "1.0.0", fake_apk(), "renamed.exe").status_code == 422
    assert upload(c, "windows", "1.0.0", fake_exe(), "setup.exe").status_code == 201
    assert upload(c, "android", "1.0.0", fake_apk(), "again.apk").status_code == 409  # same version twice
    assert upload(c, "android", "v2", fake_apk(), "x.apk").status_code == 422  # bad version


def test_external_link_releases_must_be_https(admin_client):
    c = admin_client
    data = {"platform": "android", "version": "2.0.0", "external_url": "http://example.com/app.apk"}
    assert c.post("/api/admin/apps/releases", data=data, headers=H).status_code == 422
    data["external_url"] = "https://example.com/app.apk"
    r = c.post("/api/admin/apps/releases", data=data, headers=H)
    assert r.status_code == 201 and r.json()["storage"] == "url"
    c.post(f"/api/admin/apps/releases/{r.json()['id']}/publish", headers=H)
    d = c.get(f"/api/apps/download/{r.json()['id']}", follow_redirects=False)
    assert d.status_code == 302 and d.headers["location"] == "https://example.com/app.apk"


def test_publish_download_update_and_withdraw_flow(admin_client):
    c = admin_client
    old = upload(c, "android", "1.0.0", fake_apk(), "a.apk").json()
    new = upload(c, "android", "1.1.0", fake_apk(), "b.apk", notes="Faster predictions").json()
    # drafts are invisible to students
    assert c.get("/api/apps").json()["platforms"]["android"]["available"] is False
    assert c.get(f"/api/apps/download/{old['id']}").status_code == 404
    c.post(f"/api/admin/apps/releases/{old['id']}/publish?notify=false", headers=H)
    c.post(f"/api/admin/apps/releases/{new['id']}/publish", headers=H)
    apps = c.get("/api/apps").json()["platforms"]
    assert apps["android"]["latest"]["version"] == "1.1.0"  # highest version wins, not newest upload
    assert apps["windows"]["available"] is False and apps["macos"]["available"] is False
    d = c.get(f"/api/apps/download/{new['id']}")
    assert (
        d.status_code == 200
        and d.content == fake_apk()
        and "StudentPlatform-android-1.1.0.apk" in d.headers["content-disposition"]
    )
    assert c.get("/api/admin/apps/stats").json()["by_platform"]["android"] == 1
    upd = c.get("/api/apps/latest?platform=android&current=1.0.0").json()
    assert upd["update_available"] is True and upd["latest"]["version"] == "1.1.0"
    assert c.get("/api/apps/latest?platform=android&current=1.1.0").json()["update_available"] is False
    assert c.request("DELETE", f"/api/admin/apps/releases/{new['id']}", headers=H).status_code == 409  # published
    c.post(f"/api/admin/apps/releases/{new['id']}/withdraw", headers=H)
    assert c.get("/api/apps").json()["platforms"]["android"]["latest"]["version"] == "1.0.0"
    assert c.get(f"/api/apps/download/{new['id']}").status_code == 404
    assert c.request("DELETE", f"/api/admin/apps/releases/{new['id']}", headers=H).status_code == 204
    from student_platform.db import session_scope
    from student_platform.models import Notification

    with session_scope() as db:
        titles = [n.title for n in db.query(Notification).all()]
    assert "New Android app: version 1.1.0" not in titles  # the deleted release's message is removed too


def test_platform_switched_off_hides_downloads(admin_client):
    c = admin_client
    r = upload(c, "windows", "1.0.0", fake_exe(), "s.exe").json()
    c.post(f"/api/admin/apps/releases/{r['id']}/publish", headers=H)
    c.put("/api/admin/settings", json={"apps_windows_enabled": False}, headers=H)
    assert c.get("/api/apps").json()["platforms"]["windows"]["available"] is False
    assert c.get(f"/api/apps/download/{r['id']}").status_code == 404


def test_windows_update_feed_for_electron_updater(admin_client):
    c = admin_client
    assert c.get("/api/apps/update/windows/latest.yml").status_code == 404
    r = upload(c, "windows", "1.2.0", fake_exe(), "s.exe").json()
    c.post(f"/api/admin/apps/releases/{r['id']}/publish", headers=H)
    feed = c.get("/api/apps/update/windows/latest.yml").text
    assert (
        "version: 1.2.0" in feed and "sha512: " in feed and f"url: {r['id']}/StudentPlatform-windows-1.2.0.exe" in feed
    )
    f = c.get(f"/api/apps/update/windows/{r['id']}/StudentPlatform-windows-1.2.0.exe")
    assert f.status_code == 200 and f.content == fake_exe()
    import base64
    import hashlib

    assert base64.b64encode(hashlib.sha512(fake_exe()).digest()).decode() in feed  # verifiable by the updater


def test_students_cannot_manage_releases(client):
    register(client)
    assert client.get("/api/admin/apps/releases").status_code == 403
    assert client.get("/api/admin/apps/stats").status_code == 403
    r = client.post(
        "/api/admin/apps/releases",
        data={"platform": "android", "version": "9.9.9"},
        files={"file": ("a.apk", fake_apk(), "application/octet-stream")},
        headers=H,
    )
    assert r.status_code == 403
    assert client.post("/api/admin/notifications", json={"title": "Hello all"}, headers=H).status_code == 403
    assert client.get("/api/apps").status_code == 200  # the download page itself is public


def test_notifications_flow(admin_client):
    c = admin_client
    logout(c)
    register(c, email="s@example.com")
    assert c.get("/api/notifications/unread-count").json()["unread"] == 0  # nothing older than the account
    logout(c)
    login(c, "admin@example.com", "AdminPass2026")
    assert (
        c.post(
            "/api/admin/notifications",
            json={"title": "Exam timetable", "body": "Posted on the board", "link": "#/dashboard"},
            headers=H,
        ).status_code
        == 201
    )
    assert (
        c.post("/api/admin/notifications", json={"title": "Bad", "link": "https://evil.example"}, headers=H).status_code
        == 422
    )
    r = upload(c, "android", "1.0.0", fake_apk(), "a.apk").json()
    c.post(f"/api/admin/apps/releases/{r['id']}/publish", headers=H)  # notify=true by default
    logout(c)
    login(c, "s@example.com")
    count = c.get("/api/notifications/unread-count").json()
    assert count["unread"] == 2 and count["latest"]["kind"] == "update"
    items = c.get("/api/notifications").json()["items"]
    assert [i["title"] for i in items][:2] == ["New Android app: version 1.0.0", "Exam timetable"]
    c.post("/api/notifications/read-all", headers=H)
    assert c.get("/api/notifications/unread-count").json()["unread"] == 0
    logout(c)
    assert c.get("/api/notifications").status_code == 401


def test_pwa_manifest_and_service_worker(client):
    m = client.get("/manifest.webmanifest")
    assert m.status_code == 200 and m.headers["content-type"].startswith("application/manifest+json")
    manifest = m.json()
    assert manifest["display"] == "standalone" and manifest["start_url"].startswith("/")
    sizes = {i["sizes"] for i in manifest["icons"]}
    assert {"192x192", "512x512"} <= sizes and any(i.get("purpose") == "maskable" for i in manifest["icons"])
    for icon in manifest["icons"] + manifest["screenshots"]:
        assert client.get(icon["src"]).status_code == 200, icon["src"]
    sw = client.get("/sw.js")
    assert sw.status_code == 200 and sw.headers["service-worker-allowed"] == "/"
    assert "__VERSION__" not in sw.text and 'url.pathname.startsWith("/api/")) return' in sw.text
    assert client.get("/static/offline.html").status_code == 200
    index = client.get("/").text
    assert 'rel="manifest"' in index and "apple-touch-icon" in index


def test_web_scripts_run_on_older_android_webviews():
    """Regression: Android 11's built-in WebView is Chromium 83, which rejects ||= ??= &&= (Chromium 85+)."""
    import re
    from pathlib import Path

    static = Path(__file__).resolve().parents[1] / "src" / "student_platform" / "static"
    for path in [*static.glob("js/*.js"), static / "sw.js"]:
        code = path.read_text(encoding="utf-8")
        assert not re.search(r"(\|\||\?\?|&&)=", code), f"{path.name} uses a logical assignment operator"
    # replaceChildren() arrived in Chromium 86: pwa.js polyfills it, and app.js must import pwa.js first.
    assert "proto.replaceChildren = function" in (static / "js" / "pwa.js").read_text(encoding="utf-8")
    app = (static / "js" / "app.js").read_text(encoding="utf-8")
    assert app.index('import * as pwa from "./pwa.js"') < app.index("replaceChildren")
