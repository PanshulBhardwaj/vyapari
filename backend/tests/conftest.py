import os
import uuid
from pathlib import Path

os.environ["APP_ENV"] = "test"
os.environ.setdefault("TEST_DATABASE_URL", "postgresql+psycopg://vyapar:vyapar@localhost:5432/vyaparai_test")
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ["LLM_PROVIDER"] = "rules"  # deterministic tests; no network
os.environ["STORAGE_LOCAL_DIR"] = "/tmp/vyaparai-test-storage"
os.environ["BILLING_WEBHOOK_SECRET"] = "test-webhook-secret"
os.environ["RATE_LIMIT_DEFAULT_PER_MINUTE"] = "100000"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app import jobs  # noqa: E402
from app.security import rate_limiter  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]
DEMO = BACKEND.parent / "demo_data"


@pytest.fixture(scope="session", autouse=True)
def database():
    url = os.environ["DATABASE_URL"]
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(cfg, "head")
    jobs.SYNC_FOR_TESTS = True
    if not (DEMO / "01_normal_invoice.pdf").exists():
        from scripts.demo_invoices import main

        main(DEMO)
    yield


@pytest.fixture(autouse=True)
def _reset_limits():
    rate_limiter.reset()
    yield


@pytest.fixture
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


def demo_file(name: str) -> bytes:
    return (DEMO / name).read_bytes()


class Tenant:
    """A registered user with their own business organisation."""

    def __init__(self, client: TestClient, kind="business", gstin=None):
        self.c = client
        self.email = f"user-{uuid.uuid4().hex[:10]}@example.com"
        self.password = "Str0ng-Passw0rd!"
        r = client.post("/api/auth/register", json={"name": "Test User", "email": self.email, "password": self.password})
        assert r.status_code == 201, r.text
        self.user_id = r.json()["id"]
        self.login()
        from app.services.gst import make_gstin

        body = {"name": f"Org {uuid.uuid4().hex[:6]}", "business_type": kind}
        if kind == "business":
            body["gstin"] = gstin or "27AAKFS4821M1ZQ"
        r = client.post("/api/organizations", json=body, headers=self.auth)
        assert r.status_code == 201, r.text
        self.org = r.json()
        self.org_id = self.org["id"]

    def login(self):
        r = self.c.post("/api/auth/login", json={"email": self.email, "password": self.password})
        assert r.status_code == 200, r.text
        self.token = r.json()["access_token"]

    @property
    def auth(self):
        return {"Authorization": f"Bearer {self.token}"}

    @property
    def h(self):
        return {**self.auth, "X-Org-Id": self.org_id}

    def upload(self, name: str, data: bytes | None = None, mime="application/pdf", headers=None):
        return self.c.post("/api/invoices/upload", files={"file": (name, data if data is not None else demo_file(name), mime)},
                           headers={**self.h, **(headers or {})})

    def upload_ok(self, name: str) -> dict:
        r = self.upload(name)
        assert r.status_code == 202, r.text
        inv = self.c.get(f"/api/invoices/{r.json()['invoice_id']}", headers=self.h).json()
        return inv


@pytest.fixture
def tenant(client):
    return Tenant(client)


@pytest.fixture
def other_tenant(client):
    return Tenant(client)
