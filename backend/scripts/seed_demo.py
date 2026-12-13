"""Seed a clearly labelled DEMO organisation with eight months of synthetic history.

    python -m scripts.seed_demo            # creates demo users/orgs if missing

Logins (demo only):
    owner@demo.vyaparai.dev / DemoOwner#2026   - business owner of "Shree Ganesh Traders (DEMO)"
    ca@demo.vyaparai.dev    / DemoCA#2026x     - CA firm "Mehta & Associates (DEMO)", authorised for the business
"""
import random
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.db import SessionLocal
from app.models import (
    BusinessType, CAClientRelationship, Invoice, InvoiceItem, InvoiceStatus, Membership, Organization, Payment, Role, User,
)
from app.security import hash_password
from app.services.extraction import normalize_invoice_number
from app.services.invoices import run_validation, upsert_vendor
from scripts.demo_invoices import BUYER, history

OWNER = ("owner@demo.vyaparai.dev", "DemoOwner#2026", "Riya Sharma (demo)")
CA = ("ca@demo.vyaparai.dev", "DemoCA#2026x", "CA Arjun Mehta (demo)")


def _user(db, email, pw, name):
    u = db.scalar(select(User).where(User.email == email))
    if not u:
        u = User(email=email, password_hash=hash_password(pw), name=name, email_verified=True)
        db.add(u)
        db.flush()
    return u


def main():
    db = SessionLocal()
    owner = _user(db, *OWNER)
    ca_user = _user(db, *CA)
    org = db.scalar(select(Organization).where(Organization.name == BUYER["name"]))
    if org:
        print("Demo organisation already exists; nothing to do.")
        return
    org = Organization(name=BUYER["name"], gstin=BUYER["gstin"], state_code="27", business_type=BusinessType.business,
                       settings={"demo": True, "opening_cash_balance": 2500000})
    ca_org = Organization(name="Mehta & Associates (DEMO)", business_type=BusinessType.ca_firm, settings={"demo": True})
    db.add_all([org, ca_org])
    db.flush()
    db.add_all([Membership(user_id=owner.id, organization_id=org.id, role=Role.org_owner),
                Membership(user_id=ca_user.id, organization_id=ca_org.id, role=Role.ca_admin),
                CAClientRelationship(ca_organization_id=ca_org.id, client_organization_id=org.id, permission_scope="review", granted_by=owner.id)])
    rnd = random.Random(11)
    today = date.today()
    for h in history(today):
        a = h.amounts()
        inv = Invoice(organization_id=org.id, uploaded_by=owner.id, status=InvoiceStatus.needs_review, vendor_name=h.v["name"], vendor_gstin=h.v["gstin"],
                      buyer_gstin=BUYER["gstin"], place_of_supply="27", invoice_number=h.number, invoice_number_normalized=normalize_invoice_number(h.number),
                      invoice_date=h.date, due_date=h.date + timedelta(days=h.due_days), taxable_value=a["taxable"], cgst=a["cgst"] or None,
                      sgst=a["sgst"] or None, igst=a["igst"] or None, round_off=a["round_off"] or None, total=a["total"], is_demo=True,
                      status_message="Synthetic demo history")
        for i, l in enumerate(h.lines):
            inv.items.append(InvoiceItem(position=i, description=l.desc, hsn=l.hsn, quantity=l.qty, unit=l.unit, rate=l.rate, discount=l.disc,
                                         taxable_value=l.taxable, gst_rate=l.gst))
        db.add(inv)
        db.flush()
        run_validation(db, inv)
        upsert_vendor(db, inv)
        inv.status, inv.confirmed_by, inv.confirmed_at = InvoiceStatus.confirmed, owner.id, datetime.now(timezone.utc)
        due = inv.due_date
        p = Payment(organization_id=org.id, invoice_id=inv.id, amount=inv.total, due_date=due)
        if due < today - timedelta(days=5) or rnd.random() < 0.3:
            late = rnd.random() < 0.2
            paid_on = min(due + timedelta(days=rnd.randint(3, 20)) if late else due - timedelta(days=rnd.randint(0, 6)), today)
            p.amount_paid, p.paid_date, p.status = inv.total, paid_on, "paid"
        db.add(p)
    db.commit()
    print(f"Seeded demo org {org.name} ({org.id}) with synthetic history.\nLogin: {OWNER[0]} / {OWNER[1]}\nCA login: {CA[0]} / {CA[1]}")


if __name__ == "__main__":
    main()
