"""Deterministic GST validation engine.

Rules are pure functions over an InvoiceData snapshot. RULESET_VERSION is stored with
every result so historical validations stay explainable after rules change.
LLMs never participate in these calculations.
"""
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

RULESET_VERSION = "2026.12.1"
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# Standard rates incl. 40% introduced with the 2025 rate rationalisation; 0.1/0.25/1.5/3/7.5 are special-case rates.
VALID_GST_RATES = {Decimal(x) for x in ["0", "0.1", "0.25", "1", "1.5", "3", "5", "6", "7.5", "12", "18", "28", "40"]}
LINE_TOLERANCE = Decimal("1.00")
TOTAL_TOLERANCE = Decimal("1.00")
CENT = Decimal("0.01")

STATE_CODES = {
    "01": "Jammu & Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra & Nagar Haveli and Daman & Diu", "27": "Maharashtra", "29": "Karnataka", "30": "Goa",
    "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman & Nicobar Islands",
    "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}


def q2(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def gstin_check_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        val = GSTIN_CHARS.index(ch)
        prod = val * (2 if i % 2 else 1)
        total += prod // 36 + prod % 36
    return GSTIN_CHARS[(36 - total % 36) % 36]


def gstin_format_ok(g: str | None) -> bool:
    return bool(g) and bool(GSTIN_RE.match(g))


def gstin_checksum_ok(g: str | None) -> bool:
    return gstin_format_ok(g) and gstin_check_char(g[:14]) == g[14]


def make_gstin(state: str, pan: str, entity: str = "1") -> str:
    """Build a checksum-valid GSTIN (used for synthetic demo data and tests)."""
    body = f"{state}{pan}{entity}Z"
    return body + gstin_check_char(body)


@dataclass
class LineData:
    description: str | None = None
    hsn: str | None = None
    quantity: Decimal | None = None
    rate: Decimal | None = None
    discount: Decimal | None = None
    taxable_value: Decimal | None = None
    gst_rate: Decimal | None = None


@dataclass
class InvoiceData:
    vendor_name: str | None = None
    vendor_gstin: str | None = None
    buyer_gstin: str | None = None
    buyer_state_code: str | None = None  # from the organisation profile when buyer GSTIN is absent
    place_of_supply: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    taxable_value: Decimal | None = None
    cgst: Decimal | None = None
    sgst: Decimal | None = None
    igst: Decimal | None = None
    cess: Decimal | None = None
    other_charges: Decimal | None = None
    round_off: Decimal | None = None
    total: Decimal | None = None
    items: list[LineData] = field(default_factory=list)


@dataclass
class RuleResult:
    rule_id: str
    status: str  # validated | warning | failed | needs_review
    explanation: str
    details: dict = field(default_factory=dict)


@dataclass
class Computed:
    taxable_value: Decimal | None
    tax: Decimal | None
    total: Decimal | None
    line_values: list[Decimal | None]


def _d(v) -> Decimal:
    return v if v is not None else Decimal("0")


def compute(inv: InvoiceData) -> Computed:
    """Server-side recomputation from line items. Never uses client-supplied totals."""
    line_values: list[Decimal | None] = []
    for it in inv.items:
        if it.quantity is not None and it.rate is not None:
            line_values.append(q2(it.quantity * it.rate - _d(it.discount)))
        else:
            line_values.append(it.taxable_value)
    taxable = q2(sum(v for v in line_values if v is not None)) if line_values and all(v is not None for v in line_values) else inv.taxable_value
    tax = None
    if inv.items and all(it.gst_rate is not None for it in inv.items) and all(v is not None for v in line_values):
        tax = q2(sum(v * it.gst_rate / 100 for v, it in zip(line_values, inv.items)))
    elif any(x is not None for x in (inv.cgst, inv.sgst, inv.igst)):
        tax = q2(_d(inv.cgst) + _d(inv.sgst) + _d(inv.igst))
    total = None
    if taxable is not None and tax is not None:
        total = q2(taxable + tax + _d(inv.cess) + _d(inv.other_charges) + _d(inv.round_off))
    return Computed(taxable, tax, total, line_values)


def is_intra_state(inv: InvoiceData) -> bool | None:
    supplier = inv.vendor_gstin[:2] if gstin_format_ok(inv.vendor_gstin) else None
    pos = inv.place_of_supply or (inv.buyer_gstin[:2] if gstin_format_ok(inv.buyer_gstin) else inv.buyer_state_code)
    if not supplier or not pos:
        return None
    return supplier == pos


def validate(inv: InvoiceData) -> tuple[list[RuleResult], Computed]:
    r: list[RuleResult] = []
    comp = compute(inv)

    # GST-001 vendor GSTIN format + checksum
    if not inv.vendor_gstin:
        r.append(RuleResult("GST-001", "needs_review", "Vendor GSTIN is missing. Unregistered suppliers have no GSTIN, but input tax credit cannot be claimed without one."))
    elif not gstin_format_ok(inv.vendor_gstin):
        r.append(RuleResult("GST-001", "failed", f"Vendor GSTIN '{inv.vendor_gstin}' does not match the 15-character GSTIN format."))
    elif not gstin_checksum_ok(inv.vendor_gstin):
        r.append(RuleResult("GST-001", "failed", "Vendor GSTIN check digit is wrong, so it is probably mistyped or misread.",
                            {"expected_check_char": gstin_check_char(inv.vendor_gstin[:14])}))
    else:
        st = STATE_CODES.get(inv.vendor_gstin[:2])
        r.append(RuleResult("GST-001", "validated" if st else "warning",
                            f"Vendor GSTIN format and check digit are valid (state: {st or 'unknown code'}). "
                            "This does not confirm the registration is currently active.", {"state": st}))

    # GST-002 buyer GSTIN (optional but checked if present)
    if inv.buyer_gstin:
        ok = gstin_checksum_ok(inv.buyer_gstin)
        r.append(RuleResult("GST-002", "validated" if ok else "failed",
                            "Buyer GSTIN format and check digit are valid." if ok else "Buyer GSTIN format or check digit is invalid."))

    # GST-003 required fields
    missing = [n for n, v in (("vendor name", inv.vendor_name), ("invoice number", inv.invoice_number),
                              ("invoice date", inv.invoice_date), ("invoice total", inv.total)) if not v]
    r.append(RuleResult("GST-003", "failed" if missing else "validated",
                        f"Missing required fields: {', '.join(missing)}." if missing else "All required invoice fields are present.",
                        {"missing": missing}))
    if inv.invoice_number and len(inv.invoice_number) > 16:
        r.append(RuleResult("GST-003B", "warning", "GST rules limit invoice numbers to 16 characters; this one is longer."))
    if inv.invoice_date and inv.invoice_date > date.today():
        r.append(RuleResult("GST-003C", "warning", "Invoice date is in the future."))

    # GST-004 line arithmetic: qty × rate − discount = taxable value
    bad_lines = []
    for i, (it, computed) in enumerate(zip(inv.items, comp.line_values)):
        if it.quantity is not None and it.rate is not None and it.taxable_value is not None and computed is not None:
            if abs(computed - it.taxable_value) > LINE_TOLERANCE:
                bad_lines.append({"line": i + 1, "stated": str(it.taxable_value), "computed": str(computed)})
        if it.quantity is not None and it.quantity <= 0:
            bad_lines.append({"line": i + 1, "error": "quantity must be positive"})
    if inv.items:
        r.append(RuleResult("GST-004", "failed" if bad_lines else "validated",
                            f"{len(bad_lines)} line item(s) where quantity × rate − discount does not equal the taxable value."
                            if bad_lines else "Every line item's quantity × rate − discount equals its taxable value.",
                            {"lines": bad_lines}))

    # GST-005 GST rates are legal
    bad_rates = sorted({str(it.gst_rate) for it in inv.items if it.gst_rate is not None and it.gst_rate not in VALID_GST_RATES})
    if bad_rates:
        r.append(RuleResult("GST-005", "failed", f"GST rate(s) {', '.join(bad_rates)}% are not valid GST rates.", {"rates": bad_rates}))
    elif inv.items and any(it.gst_rate is not None for it in inv.items):
        r.append(RuleResult("GST-005", "validated", "All line GST rates are valid GST rate slabs."))

    # GST-006 sum of line taxable values = stated taxable total
    if inv.taxable_value is not None and comp.taxable_value is not None and inv.items:
        diff = q2(inv.taxable_value - comp.taxable_value)
        r.append(RuleResult("GST-006", "failed" if abs(diff) > TOTAL_TOLERANCE else "validated",
                            f"Stated taxable value ₹{inv.taxable_value} differs from the line-item sum ₹{comp.taxable_value} by ₹{diff}."
                            if abs(diff) > TOTAL_TOLERANCE else "Taxable value matches the sum of line items.",
                            {"stated": str(inv.taxable_value), "computed": str(comp.taxable_value), "difference": str(diff)}))

    # GST-007 CGST/SGST vs IGST split depends on intra- vs inter-state supply
    intra = is_intra_state(inv)
    has_cs = bool(_d(inv.cgst) or _d(inv.sgst))
    has_i = bool(_d(inv.igst))
    if not has_cs and not has_i:
        r.append(RuleResult("GST-007", "needs_review", "No CGST, SGST or IGST amount is recorded, so the tax split cannot be checked."))
    elif intra is None:
        r.append(RuleResult("GST-007", "needs_review", "Cannot tell whether this is an intra- or inter-state supply (supplier GSTIN or place of supply missing)."))
    elif intra:
        if has_i:
            r.append(RuleResult("GST-007", "failed", "Supplier and buyer are in the same state, so CGST + SGST apply, but IGST is charged."))
        elif has_cs and q2(_d(inv.cgst)) != q2(_d(inv.sgst)):
            r.append(RuleResult("GST-007", "failed", f"CGST (₹{_d(inv.cgst)}) and SGST (₹{_d(inv.sgst)}) should be equal for an intra-state supply."))
        else:
            r.append(RuleResult("GST-007", "validated", "Intra-state supply with equal CGST and SGST, as expected."))
    else:
        if has_cs:
            r.append(RuleResult("GST-007", "failed", "Supplier and buyer are in different states, so IGST applies, but CGST/SGST is charged."))
        else:
            r.append(RuleResult("GST-007", "validated", "Inter-state supply charged as IGST, as expected."))

    # GST-008 tax amount = taxable × rate
    stated_tax = q2(_d(inv.cgst) + _d(inv.sgst) + _d(inv.igst)) if any(x is not None for x in (inv.cgst, inv.sgst, inv.igst)) else None
    if stated_tax is not None and comp.tax is not None and inv.items and all(it.gst_rate is not None for it in inv.items):
        diff = q2(stated_tax - comp.tax)
        r.append(RuleResult("GST-008", "failed" if abs(diff) > TOTAL_TOLERANCE else "validated",
                            f"Tax charged ₹{stated_tax} differs from taxable value × GST rate ₹{comp.tax} by ₹{diff}."
                            if abs(diff) > TOTAL_TOLERANCE else "Tax charged equals taxable value × GST rate.",
                            {"stated": str(stated_tax), "computed": str(comp.tax), "difference": str(diff)}))
    elif stated_tax is None:
        r.append(RuleResult("GST-008", "needs_review", "No GST amounts were found on this invoice."))

    # GST-009 grand total = taxable + taxes + cess + other charges + round-off
    if inv.total is not None and inv.taxable_value is not None and stated_tax is not None:
        expected = q2(inv.taxable_value + stated_tax + _d(inv.cess) + _d(inv.other_charges) + _d(inv.round_off))
        diff = q2(inv.total - expected)
        r.append(RuleResult("GST-009", "failed" if abs(diff) > TOTAL_TOLERANCE else "validated",
                            f"Invoice total ₹{inv.total} does not equal taxable + tax + other charges (₹{expected}); difference ₹{diff}."
                            if abs(diff) > TOTAL_TOLERANCE else "Invoice total equals taxable value + tax + other charges.",
                            {"stated": str(inv.total), "computed": str(expected), "difference": str(diff)}))
    if inv.total is not None and comp.total is not None and inv.items:
        diff = q2(inv.total - comp.total)
        if abs(diff) > TOTAL_TOLERANCE:
            r.append(RuleResult("GST-010", "failed", f"Invoice total ₹{inv.total} differs from the total recomputed from line items (₹{comp.total}) by ₹{diff}.",
                                {"stated": str(inv.total), "computed": str(comp.total), "difference": str(diff)}))
    return r, comp


def overall_status(results: list[RuleResult]) -> str:
    statuses = {x.status for x in results}
    for s in ("failed", "needs_review", "warning"):
        if s in statuses:
            return s
    return "validated"
