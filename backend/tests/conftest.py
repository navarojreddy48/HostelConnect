import os
import secrets
import sys
from pathlib import Path

import pytest

# Set before importing app, which refuses to start without a signing key.
os.environ["AUTH_SECRET_KEY"] = secrets.token_urlsafe(48)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as app_module  # noqa: E402


class FakeDatabase:
    """In-memory stand-in for the few queries the login checks make."""

    def __init__(self):
        self.users = {}
        self.revoked = set()
        self.results = []  # (text in the SQL, row to return)
        self.executed = []
        self.available = True

    def connect(self):
        return FakeConnection(self) if self.available else None

    def calls(self, text):
        return [params for sql, params in self.executed if text in sql]


class FakeConnection:
    def __init__(self, db):
        self.db = db

    def cursor(self, **_kwargs):
        return FakeCursor(self.db)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class FakeCursor:
    lastrowid = 1

    def __init__(self, db):
        self.db = db
        self.row = None
        self.rowcount = 0

    def execute(self, sql, params=()):
        sql = " ".join(sql.split())
        self.db.executed.append((sql, params))
        self.row = None
        self.rowcount = 0

        if "FROM revoked_tokens WHERE jti" in sql:
            jti, user_id = params
            user = self.db.users.get(user_id)
            if user and user["status"] == "active":
                self.row = {**user, "revoked": int(jti in self.db.revoked)}
        elif "INTO revoked_tokens" in sql:
            self.db.revoked.add(params[0])
        elif "LOWER(TRIM(u.email))" in sql:
            self.row = next(
                (u for u in self.db.users.values() if u["email"] == params[0] and u["status"] == "active"),
                None,
            )
        elif sql.startswith("SELECT password FROM users"):
            self.row = self.db.users.get(params[0])
        elif sql.startswith("SELECT role FROM users"):
            self.row = self.db.users.get(params[0])
        elif sql.startswith("SELECT u.id,") and sql.endswith("WHERE u.id = %s"):
            # Return only the selected columns, as MySQL does.
            user = self.db.users.get(params[0])
            columns = [c for c in ("id", "name", "email", "role", "staff_id") if f"u.{c}," in sql]
            self.row = user and {**{c: user[c] for c in columns}, "roll_number": user["roll_number"]}
        elif sql.startswith("UPDATE users SET password"):
            self.db.users[params[1]]["password"] = params[0]
        else:
            for text, row in self.db.results:
                if text in sql:
                    self.row = row
                    self.rowcount = 1
                    break

    def fetchone(self):
        return self.row

    def fetchall(self):
        return [self.row] if self.row else []

    def close(self):
        pass


@pytest.fixture(autouse=True)
def db(monkeypatch):
    """Replace MySQL in every test, so no test can reach a real database."""
    fake = FakeDatabase()
    monkeypatch.setattr(app_module, "get_db_connection", fake.connect)
    return fake
