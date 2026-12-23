import time

import pytest
from itsdangerous import URLSafeSerializer
from werkzeug.security import generate_password_hash

import app as app_module
from app import AUTH_TOKEN_SERIALIZER, app, issue_auth_token

PASSWORD = "test-password-only"
ROLES = {1: "admin", 2: "warden", 3: "security", 4: "technician", 5: "student", 6: "student"}
PASSWORD_HASH = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")


@pytest.fixture(autouse=True)
def users(db):
    for user_id, role in ROLES.items():
        db.users[user_id] = {
            "id": user_id,
            "name": f"User {user_id}",
            "email": f"user{user_id}@example.com",
            "password": PASSWORD_HASH,
            "role": role,
            "status": "active",
            "staff_id": None,
            "roll_number": None,
        }
    app_module.LOGIN_ATTEMPT_STATE.clear()


@pytest.fixture
def client():
    return app.test_client()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def auth(user_id):
    return bearer(issue_auth_token(user_id, PASSWORD_HASH)[0])


def assert_login_required(response):
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "AUTH_REQUIRED"


def concrete_url(rule):
    """Fill every path parameter with 1."""
    return "/".join("1" if part.startswith("<") else part for part in rule.rule.split("/"))


def all_routes():
    for rule in app.url_map.iter_rules():
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            yield pytest.param(method, rule.endpoint, concrete_url(rule), id=f"{method} {rule.rule}")


# --- identity comes only from the token ---


@pytest.mark.parametrize("method,endpoint,url", all_routes())
def test_every_route_needs_login_unless_listed_public(client, method, endpoint, url):
    if (method, endpoint) in app_module.PUBLIC_ROUTES:
        pytest.skip("deliberately public")
    forged = {"X-User-Id": "1", "X-User-Role": "admin"}
    assert_login_required(client.open(url, method=method, headers=forged, json={"user_id": 1}))


def test_public_route_list_is_deliberate():
    """Changing what is public must be a visible decision."""
    public = {
        f"{method} {rule.rule}"
        for method, endpoint in app_module.PUBLIC_ROUTES
        for rule in app.url_map.iter_rules(endpoint)
        if method in rule.methods
    }
    assert public == {
        "GET /health",
        "GET /api/test",
        "POST /api/login",
        "POST /api/logout",
        "GET /api/settings/colleges",
        "GET /api/settings/branches",
        "GET /api/blocks",
        "POST /api/upload/payment-proof",
        "POST /api/student/register",
        "GET /api/student/registration-status",
    }


@pytest.mark.parametrize("query,body", [("?user_id=1", None), ("?userId=1", None), ("", {"user_id": 1})])
def test_user_id_in_query_or_body_is_not_a_login(client, query, body):
    assert_login_required(client.open(f"/api/admin/users{query}", method="GET", json=body))


def test_forged_headers_do_not_change_a_logged_in_user(client):
    headers = {**auth(5), "X-User-Id": "1", "X-User-Role": "admin"}
    assert client.get("/api/admin/users", headers=headers).status_code == 403


# --- bad credentials ---


def test_expired_token_is_rejected(client, monkeypatch):
    headers = auth(1)
    assert client.get("/api/mess/menu", headers=headers).status_code == 200
    later = time.time() + app_module.AUTH_TOKEN_TTL_MINUTES * 60 + 1
    monkeypatch.setattr(app_module.time_module, "time", lambda: later)
    assert_login_required(client.get("/api/mess/menu", headers=headers))


def test_tampered_token_is_rejected(client):
    token, _ = issue_auth_token(5, PASSWORD_HASH)
    payload, signature = token.rsplit(".", 1)
    admin_payload = issue_auth_token(1, PASSWORD_HASH)[0].rsplit(".", 1)[0]
    flipped = ("A" if signature[0] != "A" else "B") + signature[1:]
    for bad in (f"{admin_payload}.{signature}", f"{payload}.{flipped}", payload, "garbage"):
        assert_login_required(client.get("/api/mess/menu", headers=bearer(bad)))


def test_token_signed_with_another_key_is_rejected(client):
    payload = AUTH_TOKEN_SERIALIZER.loads(issue_auth_token(1, PASSWORD_HASH)[0])
    forged = URLSafeSerializer(
        "x" * 48, salt="hostelconnect-login", signer_kwargs=AUTH_TOKEN_SERIALIZER.signer_kwargs
    ).dumps(payload)
    assert_login_required(client.get("/api/mess/menu", headers=bearer(forged)))


@pytest.mark.parametrize("header", ["", "Bearer", "Bearer ", "Basic abc"])
def test_malformed_authorization_header_is_rejected(client, header):
    assert_login_required(client.get("/api/mess/menu", headers={"Authorization": header}))


def test_deactivated_and_deleted_users_lose_access(client, db):
    headers = auth(1)
    db.users[1]["status"] = "inactive"
    assert_login_required(client.get("/api/mess/menu", headers=headers))
    del db.users[1]
    assert_login_required(client.get("/api/mess/menu", headers=headers))


def test_role_change_applies_to_existing_login(client, db):
    headers = auth(1)
    db.users[1]["role"] = "student"
    assert client.get("/api/admin/users", headers=headers).status_code == 403


def test_database_outage_refuses_without_claiming_login_expired(client, db):
    db.available = False
    assert client.get("/api/mess/menu", headers=auth(1)).status_code == 503


# --- login, logout, password change ---


@pytest.mark.parametrize("user_id,url", [
    (1, "/api/admin/profile/1"),
    (2, "/api/warden/profile/2"),
    (3, "/api/security/profile/3"),
    (4, "/api/technician/profile/4"),
    (5, "/api/student/profile/5"),
])
def test_login_works_for_every_role(client, db, user_id, url):
    db.results.append(("WHERE u.id = %s AND u.role", {"id": user_id}))
    db.results.append(("WHERE s.user_id = %s", {"id": user_id}))
    login = client.post("/api/login", json={"email": f"user{user_id}@example.com", "password": PASSWORD})
    assert login.status_code == 200
    data = login.get_json()["data"]
    assert data["role"] == ROLES[user_id]
    assert data["expiresAt"] > time.time()
    assert client.get(url, headers=bearer(data["token"])).status_code == 200


def test_wrong_password_gives_no_token(client):
    response = client.post("/api/login", json={"email": "user1@example.com", "password": "wrong"})
    assert response.status_code == 401
    assert response.get_json()["data"] is None


def test_logout_revokes_only_that_login(client):
    first, second = auth(5), auth(5)
    assert client.post("/api/logout", headers=first).status_code == 200
    assert_login_required(client.get("/api/mess/menu", headers=first))
    assert client.get("/api/mess/menu", headers=second).status_code == 200


def test_logout_without_valid_login_succeeds(client, db):
    assert client.post("/api/logout").status_code == 200
    assert db.revoked == set()


def test_logout_reports_when_it_could_not_revoke(client, db):
    headers = auth(5)
    db.available = False
    assert client.post("/api/logout", headers=headers).status_code == 503


def test_password_change_affects_only_caller_and_ends_old_logins(client, db):
    headers = auth(5)
    response = client.post(
        "/api/user/change-password",
        headers=headers,
        json={"user_id": 6, "current_password": PASSWORD, "new_password": "another-test-only"},
    )
    assert response.status_code == 200
    assert db.users[6]["password"] == PASSWORD_HASH
    assert db.users[5]["password"] != PASSWORD_HASH
    assert_login_required(client.get("/api/mess/menu", headers=headers))
    assert client.get("/api/mess/menu", headers=bearer(response.get_json()["data"]["token"])).status_code == 200


def test_wrong_current_password_is_not_reported_as_expired_login(client):
    response = client.post(
        "/api/user/change-password",
        headers=auth(5),
        json={"current_password": "wrong", "new_password": "another-test-only"},
    )
    assert response.status_code == 400


# --- roles ---


@pytest.mark.parametrize("prefix,url", [
    ("admin", "/api/admin/users"),
    ("warden", "/api/warden/students"),
    ("security", "/api/security/students"),
    ("technician", "/api/technician/complaints/pending"),
    ("student", "/api/student/profile/{id}"),
])
def test_role_prefixes_reject_other_roles(client, prefix, url):
    for user_id, role in ROLES.items():
        if role != prefix:
            response = client.get(url.format(id=user_id), headers=auth(user_id))
            assert response.status_code == 403, role


@pytest.mark.parametrize("method,url,allowed", [
    ("POST", "/api/settings/colleges", {"admin", "warden"}),
    ("PUT", "/api/settings/colleges/1", {"admin", "warden"}),
    ("DELETE", "/api/settings/colleges/1", {"admin", "warden"}),
    ("POST", "/api/settings/branches", {"admin", "warden"}),
    ("PUT", "/api/settings/branches/1", {"admin", "warden"}),
    ("DELETE", "/api/settings/branches/1", {"admin", "warden"}),
    ("POST", "/api/mess/menu", {"admin", "warden"}),
    ("POST", "/api/system/holiday-mode", {"admin", "warden"}),
    ("GET", "/api/rooms/all", {"admin", "warden"}),
    ("GET", "/api/files/payment-proof/missing.pdf", {"admin", "warden"}),
    ("GET", "/api/debug/student/1", {"admin"}),
])
def test_shared_routes_are_limited_by_role(client, method, url, allowed):
    for user_id, role in ROLES.items():
        status = client.open(url, method=method, headers=auth(user_id), json={}).status_code
        assert (status != 403) == (role in allowed), (role, status)


# --- other users' data ---


@pytest.mark.parametrize("user_id,url", [
    (5, "/api/student/profile/6"),
    (5, "/api/student/room/6"),
    (5, "/api/student/outpasses/6"),
    (5, "/api/student/complaints/6"),
    (5, "/api/student/leaves/6"),
    (5, "/api/student/parcels/6"),
    (4, "/api/technician/44/complaints"),
    (4, "/api/technician/profile/44"),
    (3, "/api/security/profile/33"),
    (2, "/api/warden/profile/22"),
    (1, "/api/admin/profile/11"),
])
def test_cannot_read_another_users_data(client, user_id, url):
    assert client.get(url, headers=auth(user_id)).status_code == 403


@pytest.mark.parametrize("url,body", [
    ("/api/student/complaint", {"student_id": 6, "issue_type": "other", "description": "Test"}),
    ("/api/student/leave", {"student_id": 6, "leave_type": "home", "from_date": "2999-01-01", "to_date": "2999-01-02"}),
    ("/api/student/outpass", {
        "student_id": 6, "reason": "r", "destination": "d",
        "departure_date": "2999-01-01", "departure_time": "10:00",
        "return_date": "2999-01-01", "return_time": "12:00",
    }),
    ("/api/student/room-change", {"userId": 6, "preferredBlock": "A", "detailedReason": "Test"}),
])
def test_student_writes_are_recorded_for_the_logged_in_student(client, db, url, body):
    db.results.append(("FROM students WHERE user_id", {"id": 500, "room_id": None}))
    response = client.post(url, headers=auth(5), json=body)
    assert response.status_code == 201, response.get_json()
    assert db.calls("FROM students WHERE user_id") == [(5,)]


@pytest.mark.parametrize("action", ["send-otp", "verify-otp"])
def test_outpass_otp_is_limited_to_the_owner(client, db, action):
    response = client.post(f"/api/student/outpass/77/{action}", headers=auth(5), json={"otp": "123456"})
    assert response.status_code == 404
    assert db.calls("o.status = 'pending_otp' AND s.user_id = %s") == [(77, 5)]


@pytest.mark.parametrize("url", [
    "/api/technician/complaint/9/assign",
    "/api/technician/complaint/9/resolve",
    "/api/technician/9/update-status",
])
def test_technician_cannot_change_a_complaint_assigned_to_someone_else(client, db, url):
    response = client.post(url, headers=auth(4), json={"status": "resolved", "technician_id": 44})
    assert response.status_code == 404
    assert any(4 in params for params in db.calls("assigned_technician_id = %s"))


def test_approval_is_recorded_as_the_logged_in_warden(client, db):
    response = client.post("/api/warden/outpass/7/reject", headers=auth(2), json={"approved_by": 1})
    assert response.status_code == 200, response.get_json()
    assert db.calls("SET status = 'rejected'")[0][0] == 2


@pytest.mark.parametrize("method,suffix,body", [
    ("PUT", "", {"name": "x"}),
    ("DELETE", "", {}),
    ("PUT", "/status", {"status": "inactive"}),
    ("PUT", "/password", {"password": "another-test-only"}),
])
def test_warden_cannot_manage_non_student_accounts(client, db, method, suffix, body):
    response = client.open(f"/api/warden/user/1{suffix}", method=method, headers=auth(2), json=body)
    assert response.status_code == 404
    assert not [sql for sql, _ in db.executed if sql.startswith(("UPDATE", "DELETE"))]


def test_warden_can_still_manage_students(client):
    response = client.put("/api/warden/user/5/status", headers=auth(2), json={"status": "inactive"})
    assert response.status_code == 200


def test_cors_preflight_needs_no_login(client):
    response = client.options("/api/admin/users", headers={
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    })
    assert response.status_code == 200
    assert "authorization" in response.headers["Access-Control-Allow-Headers"].lower()


# --- password resets ---


@pytest.mark.parametrize("actor_id,target_id,url", [
    (1, 5, "/api/admin/user/5/password"),
    (1, 2, "/api/admin/user/2/password"),
    (1, 1, "/api/admin/user/1/password"),
    (2, 5, "/api/warden/user/5/password"),
    (2, 4, "/api/warden/technicians/40/password"),
])
def test_password_reset_works_and_ends_old_logins(client, db, actor_id, target_id, url):
    db.users[2]["staff_id"] = "WRD001"
    db.users[4]["staff_id"] = "TEC001"
    db.results.append(("SELECT user_id FROM technicians", {"user_id": 4}))
    old_login = auth(target_id)

    response = client.put(url, headers=auth(actor_id), json={"password": "another-test-only"})

    assert response.status_code == 200, response.get_json()
    assert_login_required(client.get("/api/mess/menu", headers=old_login))
    login = client.post(
        "/api/login", json={"email": f"user{target_id}@example.com", "password": "another-test-only"}
    )
    assert login.status_code == 200
