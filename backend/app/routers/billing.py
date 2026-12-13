"""Subscription billing webhook (P2 integration boundary).

Payment events are only trusted after HMAC-SHA256 signature verification with the provider's
webhook secret (Razorpay-style `X-Razorpay-Signature`). A client can never mark anything as
paid by calling the API directly. Commercial billing itself is not implemented yet."""
import hashlib
import hmac
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import audit, client_ip

router = APIRouter(prefix="/billing", tags=["billing"])


def verify_signature(body: bytes, signature: str | None, secret: str) -> bool:
    if not signature:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


@router.post("/webhook")
async def webhook(request: Request, db: Session = Depends(get_db), x_razorpay_signature: str | None = Header(default=None)):
    secret = get_settings().billing_webhook_secret
    if not secret:
        raise HTTPException(503, "Billing is not configured")
    body = await request.body()
    if not verify_signature(body, x_razorpay_signature, secret):
        audit(db, "billing.webhook_rejected", ip=client_ip(request))
        db.commit()
        raise HTTPException(400, "Invalid signature")
    event = json.loads(body or b"{}")
    audit(db, "billing.webhook_accepted", ip=client_ip(request), details={"event": str(event.get("event", ""))[:60]})
    db.commit()
    return {"ok": True}
