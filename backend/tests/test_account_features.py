"""Two-factor login, SMTP email, data export/deletion/retention and Tally export."""
import io
import socket
import threading
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET

from sqlalchemy import select, text

from app.config import get_settings
from app.db import SessionLocal, get_engine
from app.models import Document, User
from app.services import mfa
from app.services.data_controls import purge_expired
from app.services.email import outbox, send_email
from tests.conftest import Tenant


def _enable_mfa(client, t: Tenant) -> tuple[str, list[str]]:
    setup = client.post("/api/auth/mfa/setup", headers=t.auth).json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/VyaparAI:")
    r = client.post("/api/auth/mfa/enable", json={"code": mfa.current_code(setup["secret"])}, headers=t.auth)
    assert r.status_code == 200, r.text
    return setup["secret"], r.json()["recovery_codes"]


def _login(client, t):
    return client.post("/api/auth/login", json={"email": t.email, "password": t.password})


# ---------------------------------------------------------------- TOTP
def test_totp_matches_rfc6238_vector():
    # RFC 6238 appendix B, SHA-1, T=59 → 94287082 (8 digits); its last 6 digits = 287082
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # base32 of "12345678901234567890"
    assert mfa.current_code(secret, at=59) == "287082"
    assert mfa.verify(secret, "287082", None, at=59) is not None
    assert mfa.verify(secret, "287082", 1, at=59) is None  # replay of the same step refused


def test_mfa_login_flow_replay_lockout_recovery_and_disable(client, tenant):
    secret, codes = _enable_mfa(client, tenant)
    assert len(codes) == 10 and client.get("/api/auth/me", headers=tenant.auth).json()["mfa_enabled"]
    with get_engine().connect() as c:
        stored = c.execute(text("SELECT mfa_secret_enc, mfa_recovery_hashes FROM users WHERE id=:i"), {"i": tenant.user_id}).one()
    assert secret not in stored[0] and codes[0] not in str(stored[1])  # encrypted / hashed at rest

    r = _login(client, tenant).json()
    assert r["mfa_required"] and "access_token" not in r
    # The challenge token is not an access token
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {r['mfa_token']}"}).status_code == 401
    code = mfa.current_code(secret)
    # The code used at enable time is the same step: refused as a replay; wait for the next step if needed
    ok = client.post("/api/auth/mfa/verify", json={"mfa_token": r["mfa_token"], "code": code})
    if ok.status_code == 401:
        time.sleep(31 - time.time() % 30)
        ok = client.post("/api/auth/mfa/verify", json={"mfa_token": r["mfa_token"], "code": mfa.current_code(secret)})
    assert ok.status_code == 200 and ok.json()["access_token"]
    used = mfa.current_code(secret)
    r2 = _login(client, tenant).json()
    assert client.post("/api/auth/mfa/verify", json={"mfa_token": r2["mfa_token"], "code": used}).status_code == 401  # replay

    # Recovery code works once
    assert client.post("/api/auth/mfa/verify", json={"mfa_token": r2["mfa_token"], "code": codes[0].upper()}).status_code == 200
    r3 = _login(client, tenant).json()
    assert client.post("/api/auth/mfa/verify", json={"mfa_token": r3["mfa_token"], "code": codes[0]}).status_code == 401
    assert outbox[-1]["subject"].startswith("A recovery code was used")

    # Failures accumulate (the reused recovery code above was one); a valid code resets the count
    for _ in range(3):
        client.post("/api/auth/mfa/verify", json={"mfa_token": r3["mfa_token"], "code": "000000"})
    assert client.post("/api/auth/mfa/verify", json={"mfa_token": r3["mfa_token"], "code": codes[1]}).status_code == 200  
    from app.security import rate_limiter

    rate_limiter.reset()  # the per-IP rate limit would answer 429 first; this checks the per-account lockout
    r4 = _login(client, tenant).json()
    for _ in range(5):
        client.post("/api/auth/mfa/verify", json={"mfa_token": r4["mfa_token"], "code": "000000"})
    assert client.post("/api/auth/mfa/verify", json={"mfa_token": r4["mfa_token"], "code": codes[2]}).status_code == 423

    # Disable needs password + a valid code (unlock first for the test)
    with get_engine().begin() as c:
        c.execute(text("UPDATE users SET mfa_locked_until=NULL WHERE id=:i"), {"i": tenant.user_id})
    assert client.post("/api/auth/mfa/disable", json={"password": "wrong", "code": codes[3]}, headers=tenant.auth).status_code == 400
    assert client.post("/api/auth/mfa/disable", json={"password": tenant.password, "code": codes[3]}, headers=tenant.auth).json() == {"enabled": False}
    assert "access_token" in _login(client, tenant).json()


def test_mfa_challenge_invalid_after_password_reset(client, tenant):
    secret, codes = _enable_mfa(client, tenant)
    challenge = _login(client, tenant).json()["mfa_token"]
    client.post("/api/auth/forgot-password", json={"email": tenant.email})
    token = outbox[-1]["body"].split("token=")[1].split()[0]
    client.post("/api/auth/reset-password", json={"token": token, "new_password": "Brand-New-Pass1"})
    assert client.post("/api/auth/mfa/verify", json={"mfa_token": challenge, "code": codes[0]}).status_code == 401


# ---------------------------------------------------------------- SMTP
class FakeSMTP:
    """Minimal SMTP server that records one message."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.data = b""
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        conn, _ = self.sock.accept()
        f = conn.makefile("rwb")
        f.write(b"220 fake\r\n"); f.flush()
        in_data = False
        for line in f:
            if in_data:
                if line == b".\r\n":
                    in_data = False
                    f.write(b"250 ok\r\n")
                else:
                    self.data += line
            elif line.upper().startswith(b"EHLO"):
                f.write(b"250-fake\r\n250 AUTH PLAIN\r\n")
            elif line.upper().startswith(b"DATA"):
                in_data = True
                f.write(b"354 go\r\n")
            elif line.upper().startswith(b"QUIT"):
                f.write(b"221 bye\r\n"); f.flush()
                break
            elif line.upper().startswith(b"AUTH"):
                f.write(b"235 ok\r\n")
            else:
                f.write(b"250 ok\r\n")
            f.flush()
        conn.close()


def test_smtp_backend_sends_text_and_html():
    srv = FakeSMTP()
    s = get_settings()
    old = (s.email_backend, s.smtp_host, s.smtp_port, s.smtp_starttls, s.smtp_username)
    s.email_backend, s.smtp_host, s.smtp_port, s.smtp_starttls, s.smtp_username = "smtp", "127.0.0.1", srv.port, False, "user"
    try:
        send_email("someone@example.com", "Reset your password", ["Hi <Riya>,", "Click below."], ("Reset", "http://x/reset?token=abc"))
    finally:
        s.email_backend, s.smtp_host, s.smtp_port, s.smtp_starttls, s.smtp_username = old
    body = srv.data.decode()
    assert "Subject: Reset your password" in body and "text/html" in body and "text/plain" in body
    assert "&lt;Riya&gt;" in body  # HTML-escaped in the HTML part


# ---------------------------------------------------------------- data controls
def test_export_contains_records_and_files(client, tenant):
    inv = tenant.upload_ok("01_normal_invoice.pdf")
    r = client.get(f"/api/organizations/{tenant.org_id}/export", headers=tenant.auth)
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "data/invoices.json" in names and any(n.startswith("documents/") for n in names)
    assert inv["id"] in z.read("data/invoices.json").decode()
    assert "storage_key" not in z.read("data/documents.json").decode()
    other = Tenant(client)
    assert client.get(f"/api/organizations/{tenant.org_id}/export", headers=other.auth).status_code == 404


def test_delete_org_requires_owner_and_exact_name(client, tenant):
    tenant.upload_ok("01_normal_invoice.pdf")
    emp = Tenant(client)
    client.post(f"/api/organizations/{tenant.org_id}/members", json={"email": emp.email, "role": "org_admin"}, headers=tenant.auth)
    assert client.request("DELETE", f"/api/organizations/{tenant.org_id}", json={"confirm_name": tenant.org["name"]}, headers=emp.auth).status_code == 403
    assert client.request("DELETE", f"/api/organizations/{tenant.org_id}", json={"confirm_name": "wrong"}, headers=tenant.auth).status_code == 422
    r = client.request("DELETE", f"/api/organizations/{tenant.org_id}", json={"confirm_name": tenant.org["name"]}, headers=tenant.auth)
    assert r.status_code == 200 and r.json()["invoices"] == 1 and r.json()["files"] == 1
    assert client.get(f"/api/organizations/{tenant.org_id}", headers=tenant.auth).status_code == 404
    with get_engine().connect() as c:
        assert c.execute(text("SELECT count(*) FROM invoices WHERE organization_id=:o"), {"o": tenant.org_id}).scalar() == 0
        assert c.execute(text("SELECT count(*) FROM audit_logs WHERE organization_id=:o AND action='org.deleted'"), {"o": tenant.org_id}).scalar() == 1


def test_account_deletion_anonymises_and_blocks_sole_owner(client, tenant):
    r = client.request("DELETE", "/api/auth/me", json={"password": tenant.password, "confirm": "DELETE"}, headers=tenant.auth)
    assert r.status_code == 409  # sole owner of an organisation
    member = Tenant(client)
    client.request("DELETE", f"/api/organizations/{member.org_id}", json={"confirm_name": member.org["name"]}, headers=member.auth)
    r = client.request("DELETE", "/api/auth/me", json={"password": member.password, "confirm": "DELETE"}, headers=member.auth)
    assert r.status_code == 200
    assert client.get("/api/auth/me", headers=member.auth).status_code == 401
    assert client.post("/api/auth/login", json={"email": member.email, "password": member.password}).status_code == 401
    with get_engine().connect() as c:
        row = c.execute(text("SELECT name, email FROM users WHERE id=:i"), {"i": member.user_id}).one()
    assert row[0] == "Deleted user" and member.email not in row[1]


def test_retention_purges_old_files_but_keeps_invoice_data(client, tenant):
    inv = tenant.upload_ok("01_normal_invoice.pdf")
    assert client.patch(f"/api/organizations/{tenant.org_id}", json={"settings": {"document_retention_months": 0}}, headers=tenant.auth).status_code == 422
    assert client.patch(f"/api/organizations/{tenant.org_id}", json={"settings": {"document_retention_months": 12}}, headers=tenant.auth).status_code == 200
    db = SessionLocal()
    out = purge_expired(db, now=datetime.now(timezone.utc) + timedelta(days=400))
    db.close()
    assert out["documents"] >= 1
    assert client.get(f"/api/invoices/{inv['id']}/document", headers=tenant.h).status_code == 410
    detail = client.get(f"/api/invoices/{inv['id']}", headers=tenant.h).json()
    assert detail["total"] == "17888.00"


# ---------------------------------------------------------------- Tally
def test_tally_export_balances_and_skips_unbalanced(client, tenant):
    a = tenant.upload_ok("01_normal_invoice.pdf")
    client.post(f"/api/invoices/{a['id']}/confirm", json={}, headers=tenant.h)
    b = tenant.upload_ok("02_gst_arithmetic_discrepancy.pdf")
    client.post(f"/api/invoices/{b['id']}/confirm", json={"override_reason": "credit note pending"}, headers=tenant.h)
    client.patch(f"/api/organizations/{tenant.org_id}", json={"settings": {"tally_purchase_ledger": "Purchase @ GST"}}, headers=tenant.auth)
    r = client.get("/api/invoices/export?format=tally", headers=tenant.h)
    assert r.status_code == 200 and r.headers["X-Tally-Vouchers"] == "2"
    root = ET.fromstring(r.content)
    vouchers = root.findall(".//VOUCHER")
    assert len(vouchers) == 2
    for v in vouchers:
        amounts = [float(e.find("AMOUNT").text) for e in v.findall("ALLLEDGERENTRIES.LIST")]
        assert abs(sum(amounts)) < 0.005  # debits and credits balance
        for e in v.findall("ALLLEDGERENTRIES.LIST"):
            assert (e.find("ISDEEMEDPOSITIVE").text == "Yes") == (float(e.find("AMOUNT").text) < 0)
    v1 = [v for v in vouchers if v.find("REFERENCE").text == "PGS/2627/0418"][0]
    ledgers = {e.find("LEDGERNAME").text: e.find("AMOUNT").text for e in v1.findall("ALLLEDGERENTRIES.LIST")}
    assert ledgers == {"Pragati Office Supplies Pvt Ltd": "17888.00", "Purchase @ GST": "-15800.00", "Input CGST": "-1044.00", "Input SGST": "-1044.00"}
    assert v1.find("DATE").text.isdigit()
