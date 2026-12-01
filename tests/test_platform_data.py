"""Predictions, student data privacy, admin permissions and admin features."""

import pytest
from platform_conftest import SAMPLE, H, login, logout, make_admin, register


def test_prediction_saved_and_listed(client):
    register(client)
    r = client.post("/api/predictions", json={**SAMPLE, "label": "Term 1"}, headers=H)
    assert r.status_code == 201
    body = r.json()
    assert 0 <= body["predicted_score"] <= 100 and body["risk_level"] in {"at_risk", "borderline", "on_track"}
    assert body["what_if"] and body["prediction"]["label"] == "Term 1"
    listing = client.get("/api/predictions").json()
    assert listing["total"] == 1 and listing["items"][0]["inputs"]["attendance_pct"] == 85
    dash = client.get("/api/dashboard").json()
    assert dash["prediction_count"] == 1 and len(dash["trend"]) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"attendance_pct": 150},
        {"sleep_hours": 1},
        {"motivation_level": "Extreme"},
        {"unknown_field": 1},
        {"study_hours_per_week": "lots"},
    ],
)
def test_prediction_input_validation(client, change):
    register(client)
    r = client.post("/api/predict", json={**SAMPLE, **change}, headers=H)
    assert r.status_code == 422
    assert r.json()["detail"].startswith("Please check")


def test_students_cannot_see_each_others_data(client):
    register(client, email="a@example.com")
    pid = client.post("/api/predictions", json=SAMPLE, headers=H).json()["prediction"]["id"]
    logout(client)
    register(client, email="b@example.com", name="Ben Ross")
    assert client.get(f"/api/predictions/{pid}").status_code == 404
    assert client.request("DELETE", f"/api/predictions/{pid}", headers=H).status_code == 404
    assert client.get("/api/predictions").json()["total"] == 0
    assert client.get("/api/dashboard").json()["prediction_count"] == 0
    logout(client)
    login(client, "a@example.com")
    assert client.get(f"/api/predictions/{pid}").status_code == 200  # still intact for its owner


def test_anonymous_users_are_blocked(client):
    for path in ["/api/me", "/api/predictions", "/api/dashboard", "/api/model/insights", "/api/admin/stats"]:
        assert client.get(path).status_code == 401, path
    assert client.get("/api/health").json()["status"] == "ok"


ADMIN_GETS = [
    "/api/admin/users",
    "/api/admin/stats",
    "/api/admin/health",
    "/api/admin/logs",
    "/api/admin/audit",
    "/api/admin/settings",
    "/api/admin/backups",
    "/api/admin/doctor/reports",
]


def test_students_are_blocked_from_every_admin_endpoint(client):
    register(client)
    for path in ADMIN_GETS:
        assert client.get(path).status_code == 403, path
    assert client.post("/api/admin/backups", headers=H).status_code == 403
    assert client.put("/api/admin/settings", json={"registration_open": False}, headers=H).status_code == 403
    assert client.patch("/api/admin/users/1", json={"is_active": False}, headers=H).status_code == 403


@pytest.fixture
def admin_client(client):
    register(client, email="s1@example.com", name="Student One")
    client.post("/api/predictions", json=SAMPLE, headers=H)
    logout(client)
    make_admin()
    assert login(client, "admin@example.com", "AdminPass2026").status_code == 200
    return client


def test_admin_pages_work(admin_client):
    c = admin_client
    for path in ADMIN_GETS:
        assert c.get(path).status_code == 200, path
    users = c.get("/api/admin/users?search=one").json()
    assert users["total"] == 1 and users["items"][0]["prediction_count"] == 1
    assert "inputs" not in str(users)  # admins see counts, not students' private details
    stats = c.get("/api/admin/stats").json()
    assert stats["students_total"] == 1 and stats["predictions_total"] == 1 and len(stats["signups_by_day"]) == 30


def test_admin_deactivation_blocks_and_signs_out(admin_client, client):
    c = admin_client
    sid = c.get("/api/admin/users?search=s1").json()["items"][0]["id"]
    me = c.get("/api/me").json()["id"]
    assert c.patch(f"/api/admin/users/{me}", json={"is_active": False}, headers=H).status_code == 400
    assert c.patch(f"/api/admin/users/{sid}", json={"is_active": False}, headers=H).json()["is_active"] is False
    logout(c)
    assert login(c, "s1@example.com").status_code == 403
    login(c, "admin@example.com", "AdminPass2026")
    c.patch(f"/api/admin/users/{sid}", json={"is_active": True}, headers=H)
    logout(c)
    assert login(c, "s1@example.com").status_code == 200
    logout(c)
    login(c, "admin@example.com", "AdminPass2026")
    events = [e["event"] for e in c.get("/api/admin/audit").json()["items"]]
    assert "account_deactivated" in events and "account_activated" in events


def test_admin_settings_control_registration_and_banner(admin_client):
    c = admin_client
    r = c.put("/api/admin/settings", json={"registration_open": False, "announcement": "Exams soon"}, headers=H)
    assert r.json()["registration_open"] is False
    assert c.get("/api/public-config").json()["announcement"] == "Exams soon"
    logout(c)
    assert register(c, email="new@example.com").status_code == 403
    assert c.put("/api/admin/settings", json={"bogus": 1}, headers=H).status_code in (401, 422)


def test_admin_backups_and_path_traversal(admin_client):
    c = admin_client
    r = c.post("/api/admin/backups", headers=H)
    assert r.status_code == 201
    name = r.json()["name"]
    assert c.get("/api/admin/backups").json()["items"][0]["name"] == name
    content = c.get(f"/api/admin/backups/{name}").content
    assert content[:15] == b"SQLite format 3" if name.endswith(".db") else b"CREATE TABLE" in content
    assert c.get("/api/admin/backups/..%2F..%2Fsecret.db").status_code == 404
    assert c.get("/api/admin/backups/backup-2026.db").status_code == 404


def test_admin_batch_predict(admin_client):
    c = admin_client
    csv = "student_id," + ",".join(SAMPLE) + "\nS1," + ",".join(str(v) for v in SAMPLE.values()) + "\n"
    r = c.post("/api/admin/batch-predict", files={"file": ("class.csv", csv, "text/csv")}, headers=H)
    assert r.status_code == 200 and r.headers["x-rows"] == "1"
    assert "predicted_score" in r.text.splitlines()[0]
    bad = c.post("/api/admin/batch-predict", files={"file": ("x.csv", "a,b\n1,2\n", "text/csv")}, headers=H)
    assert bad.status_code == 422 and "Missing required columns" in bad.json()["detail"]


def test_admin_can_see_error_logs(admin_client):
    import logging

    logging.getLogger("student_platform.test").error("Synthetic failure for the log viewer")
    items = admin_client.get("/api/admin/logs?level=ERROR").json()["items"]
    assert any("Synthetic failure" in i["message"] for i in items)


def test_explore_the_data(client):
    """The data exploration merged from the former Streamlit dashboard (aggregates only, no student records)."""
    assert client.get("/api/model/explore").status_code == 401
    register(client)
    ex = client.get("/api/model/explore").json()
    from student_performance import config

    assert set(ex["features"]) == set(config.FEATURES)
    for rows in ex["features"].values():
        assert rows and all(0 <= r["pass_rate"] <= 1 and r["n"] > 0 for r in rows)
    assert ex["correlations"][0]["feature"] == "previous_score"  # strongest relationship in this data
    assert sum(b["count"] for b in ex["score_histogram"]) == ex["quality"]["clean_rows"]
    assert 0 < ex["within_5_points_pct"] <= 100
    assert "student_id" not in str(ex)  # never individual records
