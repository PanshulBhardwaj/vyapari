"""Pydantic request/response schemas. Requests forbid unknown fields so clients
cannot smuggle in e.g. `role`, `is_platform_admin` or computed totals."""
import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

T = TypeVar("T")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


_TAG_RE = re.compile(r"[<>]")


def no_markup(v: str | None) -> str | None:
    """Reject angle brackets in free-text identity fields (defence in depth; the UI also escapes)."""
    if v is not None and _TAG_RE.search(v):
        raise ValueError("must not contain < or >")
    return v


# ---------------------------------------------------------------- auth
class RegisterIn(Strict):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)

    _n = field_validator("name")(no_markup)


class LoginIn(Strict):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class ForgotIn(Strict):
    email: EmailStr


class ResetIn(Strict):
    token: str = Field(min_length=10, max_length=200)
    new_password: str = Field(min_length=10, max_length=128)


class VerifyIn(Strict):
    token: str = Field(min_length=10, max_length=200)


class ChangePasswordIn(Strict):
    current_password: str
    new_password: str = Field(min_length=10, max_length=128)


class MfaChallenge(BaseModel):
    mfa_required: bool = True
    mfa_token: str
    expires_in: int


class MfaVerifyIn(Strict):
    mfa_token: str = Field(min_length=10, max_length=2000)
    code: str = Field(min_length=6, max_length=20)


class MfaCodeIn(Strict):
    code: str = Field(min_length=6, max_length=20)


class MfaDisableIn(Strict):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=20)


class DeleteAccountIn(Strict):
    password: str = Field(min_length=1, max_length=128)
    confirm: Literal["DELETE"]


class DeleteOrgIn(Strict):
    confirm_name: str = Field(min_length=1, max_length=200)


class UserOut(ORM):
    id: uuid.UUID
    name: str
    email: str
    email_verified: bool
    mfa_enabled: bool = False
    is_platform_admin: bool
    preferred_language: str
    created_at: datetime


class ProfileIn(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    preferred_language: Literal["en", "hi", "hinglish"] | None = None
    _n = field_validator("name")(no_markup)


class SessionOut(ORM):
    id: uuid.UUID
    user_agent: str | None
    ip_address: str | None
    created_at: datetime
    last_used_at: datetime
    expires_at: datetime
    current: bool = False


# ---------------------------------------------------------------- organisations
GSTIN_PATTERN = r"^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]Z[0-9A-Z]$"


class OrgIn(Strict):
    name: str = Field(min_length=1, max_length=200)
    gstin: str | None = Field(default=None, max_length=15)
    business_type: Literal["business", "ca_firm"] = "business"
    state_code: str | None = Field(default=None, pattern=r"^[0-9]{2}$")
    _n = field_validator("name")(no_markup)

    @field_validator("gstin")
    @classmethod
    def _g(cls, v):
        if v:
            v = v.upper().replace(" ", "")
            if not re.match(GSTIN_PATTERN, v):
                raise ValueError("GSTIN format is invalid")
        return v or None


class OrgUpdate(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    settings: dict | None = None
    _n = field_validator("name")(no_markup)


class OrgOut(ORM):
    id: uuid.UUID
    name: str
    gstin: str | None
    state_code: str | None
    business_type: str
    settings: dict
    created_at: datetime


class MyOrgOut(OrgOut):
    role: str
    access: Literal["member", "ca_client"] = "member"
    permissions: list[str] = []


class MemberIn(Strict):
    email: EmailStr
    role: Literal["org_admin", "employee", "client_reviewer", "ca_admin", "ca_staff"]


class MemberUpdate(Strict):
    role: Literal["org_admin", "employee", "client_reviewer", "ca_admin", "ca_staff"] | None = None
    status: Literal["active", "disabled"] | None = None


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    email: str
    role: str
    status: str


class CAGrantIn(Strict):
    ca_organization_id: uuid.UUID
    permission_scope: Literal["read", "review", "full"] = "review"


class CARelOut(ORM):
    id: uuid.UUID
    ca_organization_id: uuid.UUID
    client_organization_id: uuid.UUID
    permission_scope: str
    authorisation_status: str
    created_at: datetime
    revoked_at: datetime | None
    ca_name: str | None = None
    client_name: str | None = None


# ---------------------------------------------------------------- invoices
Money = Decimal


class ItemIn(Strict):
    description: str | None = Field(default=None, max_length=500)
    hsn: str | None = Field(default=None, pattern=r"^[0-9]{2,8}$")
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=16, decimal_places=4)
    unit: str | None = Field(default=None, max_length=20)
    rate: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    discount: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    gst_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=6, decimal_places=3)
    taxable_value: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    _d = field_validator("description", "unit")(no_markup)


class InvoicePatch(Strict):
    """Reviewer corrections. Stated amounts are what the document says; the server
    independently recomputes from line items and flags any disagreement."""

    vendor_name: str | None = Field(default=None, max_length=200)
    vendor_gstin: str | None = Field(default=None, max_length=15)
    buyer_gstin: str | None = Field(default=None, max_length=15)
    place_of_supply: str | None = Field(default=None, pattern=r"^[0-9]{2}$")
    invoice_number: str | None = Field(default=None, max_length=60)
    invoice_date: date | None = None
    due_date: date | None = None
    po_reference: str | None = Field(default=None, max_length=60)
    category: str | None = Field(default=None, max_length=80)
    taxable_value: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    cgst: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    sgst: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    igst: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    cess: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    other_charges: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    round_off: Decimal | None = Field(default=None, ge=-10, le=10, max_digits=6, decimal_places=2)
    total: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    items: list[ItemIn] | None = Field(default=None, max_length=500)

    _t = field_validator("vendor_name", "invoice_number", "po_reference", "category")(no_markup)

    @field_validator("vendor_gstin", "buyer_gstin")
    @classmethod
    def _g(cls, v):
        return v.upper().replace(" ", "") if v else v


class ConfirmIn(Strict):
    override_reason: str | None = Field(default=None, max_length=1000)


class RejectIn(Strict):
    reason: str = Field(min_length=1, max_length=1000)


class ItemOut(ORM):
    id: uuid.UUID
    position: int
    description: str | None
    hsn: str | None
    quantity: Decimal | None
    unit: str | None
    rate: Decimal | None
    discount: Decimal | None
    taxable_value: Decimal | None
    gst_rate: Decimal | None


class ValidationOut(ORM):
    rule_id: str
    status: str
    explanation: str
    rule_version: str
    details: dict


class ExtractionOut(ORM):
    field_name: str
    extracted_value: str | None
    confidence: float | None
    confidence_category: str | None
    reviewed_value: str | None
    source: str | None
    created_at: datetime


class DuplicateOut(ORM):
    id: uuid.UUID
    duplicate_of_id: uuid.UUID
    score: float
    reasons: list
    status: str
    duplicate_of_number: str | None = None


class InvoiceSummary(ORM):
    id: uuid.UUID
    status: str
    status_message: str | None
    vendor_id: uuid.UUID | None
    vendor_name: str | None
    vendor_gstin: str | None
    invoice_number: str | None
    invoice_date: date | None
    due_date: date | None
    category: str | None
    taxable_value: Decimal | None
    total: Decimal | None
    validation_status: str | None
    is_demo: bool
    created_at: datetime
    has_duplicates: bool = False
    open_anomalies: int = 0


class InvoiceDetail(InvoiceSummary):
    buyer_gstin: str | None
    place_of_supply: str | None
    po_reference: str | None
    cgst: Decimal | None
    sgst: Decimal | None
    igst: Decimal | None
    cess: Decimal | None
    other_charges: Decimal | None
    round_off: Decimal | None
    computed_taxable_value: Decimal | None
    computed_tax: Decimal | None
    computed_total: Decimal | None
    confirmed_at: datetime | None
    override_reason: str | None
    items: list[ItemOut] = []
    validations: list[ValidationOut] = []
    extraction: list[ExtractionOut] = []
    duplicates: list[DuplicateOut] = []
    document: dict | None = None
    payment: dict | None = None
    anomalies: list[dict] = []


class JobOut(BaseModel):
    invoice_id: uuid.UUID
    status: str
    stage: str
    progress: int
    error: str | None
    llm_provider: str | None


class DuplicateDecisionIn(Strict):
    decision: Literal["not_duplicate", "confirmed_duplicate"]


class PaymentIn(Strict):
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    paid_date: date
    reference: str | None = Field(default=None, max_length=120)
    _r = field_validator("reference")(no_markup)


# ---------------------------------------------------------------- gst
class ReconReviewIn(Strict):
    decision: Literal["accepted", "rejected"]
    note: str | None = Field(default=None, max_length=1000)
    invoice_id: uuid.UUID | None = None


# ---------------------------------------------------------------- assistant
class AssistantIn(Strict):
    query: str = Field(min_length=1, max_length=500)
    language: Literal["auto", "en", "hi", "hinglish"] = "auto"


class AlertUpdate(Strict):
    status: Literal["open", "dismissed", "resolved"]
