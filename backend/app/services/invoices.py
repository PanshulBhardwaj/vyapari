"""Applying extracted/reviewed data to invoices and running deterministic validation."""
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Invoice, InvoiceItem, Organization, TaxDetail, ValidationResult, ValidationStatus, Vendor
from app.services import gst
from app.services.extraction import normalize_invoice_number

HSN_CATEGORIES = {
    "84": "Machinery & equipment", "85": "Electronics", "48": "Paper & stationery", "49": "Printed material",
    "27": "Fuel & energy", "30": "Pharma & medical", "39": "Plastics", "72": "Iron & steel", "73": "Steel articles",
    "94": "Furniture", "99": "Services", "87": "Vehicles & parts", "38": "Chemicals", "28": "Chemicals", "29": "Chemicals", "32": "Paints & dyes", "22": "Beverages", "21": "Food products",
    "19": "Food products", "04": "Dairy", "10": "Grains", "61": "Apparel", "62": "Apparel", "64": "Footwear",
    "33": "Cosmetics", "34": "Cleaning supplies", "40": "Rubber", "76": "Aluminium", "90": "Instruments",
}
SAC_CATEGORIES = {"9954": "Construction", "9963": "Food & accommodation", "9964": "Transport", "9965": "Freight & logistics",
                  "9967": "Logistics support", "9971": "Financial services", "9972": "Real estate & rent", "9973": "Leasing & rental",
                  "9983": "Professional services", "9984": "Telecom & internet", "9985": "Support services", "9987": "Repair & maintenance",
                  "9997": "Other services", "9982": "Legal & accounting"}


def guess_category(items: list[InvoiceItem]) -> str | None:
    weights: dict[str, Decimal] = {}
    for it in items:
        if not it.hsn:
            continue
        cat = SAC_CATEGORIES.get(it.hsn[:4]) if it.hsn.startswith("99") else None
        cat = cat or HSN_CATEGORIES.get(it.hsn[:2])
        if cat:
            weights[cat] = weights.get(cat, Decimal(0)) + (it.taxable_value or Decimal(1))
    return max(weights, key=weights.get) if weights else None


SCALAR_FIELDS = ["vendor_name", "vendor_gstin", "buyer_gstin", "place_of_supply", "invoice_number", "invoice_date", "due_date",
                 "po_reference", "category", "taxable_value", "cgst", "sgst", "igst", "cess", "other_charges", "round_off", "total"]


def apply_fields(inv: Invoice, data: dict, items: list[dict] | None) -> list[str]:
    """Set stated fields (from extraction or reviewer). Returns names of changed fields."""
    changed = []
    for f in SCALAR_FIELDS:
        if f in data and getattr(inv, f) != data[f]:
            setattr(inv, f, data[f])
            changed.append(f)
    if "invoice_number" in data:
        inv.invoice_number_normalized = normalize_invoice_number(inv.invoice_number)
    if items is not None:
        inv.items.clear()
        for i, it in enumerate(items):
            inv.items.append(InvoiceItem(position=i, **{k: it.get(k) for k in
                                                        ("description", "hsn", "quantity", "unit", "rate", "discount", "taxable_value", "gst_rate")}))
        changed.append("items")
    return changed


def to_invoice_data(inv: Invoice, org: Organization) -> gst.InvoiceData:
    return gst.InvoiceData(
        vendor_name=inv.vendor_name, vendor_gstin=inv.vendor_gstin, buyer_gstin=inv.buyer_gstin or org.gstin,
        buyer_state_code=org.state_code, place_of_supply=inv.place_of_supply, invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date, taxable_value=inv.taxable_value, cgst=inv.cgst, sgst=inv.sgst, igst=inv.igst,
        cess=inv.cess, other_charges=inv.other_charges, round_off=inv.round_off, total=inv.total,
        items=[gst.LineData(description=i.description, hsn=i.hsn, quantity=i.quantity, rate=i.rate, discount=i.discount,
                            taxable_value=i.taxable_value, gst_rate=i.gst_rate) for i in inv.items],
    )


def run_validation(db: Session, inv: Invoice) -> list[gst.RuleResult]:
    org = db.get(Organization, inv.organization_id)
    results, comp = gst.validate(to_invoice_data(inv, org))
    inv.computed_taxable_value, inv.computed_tax, inv.computed_total = comp.taxable_value, comp.tax, comp.total
    inv.validation_status = ValidationStatus(gst.overall_status(results))
    db.execute(delete(ValidationResult).where(ValidationResult.invoice_id == inv.id))
    for r in results:
        db.add(ValidationResult(invoice_id=inv.id, rule_id=r.rule_id, status=ValidationStatus(r.status), explanation=r.explanation,
                                rule_version=gst.RULESET_VERSION, details=r.details))
    # Normalised tax rows
    db.execute(delete(TaxDetail).where(TaxDetail.invoice_id == inv.id))
    for t in ("cgst", "sgst", "igst", "cess"):
        amt = getattr(inv, t)
        if amt:
            db.add(TaxDetail(invoice_id=inv.id, tax_type=t.upper(), amount=amt))
    if not inv.category:
        inv.category = guess_category(inv.items)
    return results


def upsert_vendor(db: Session, inv: Invoice) -> Vendor | None:
    if not inv.vendor_name and not inv.vendor_gstin:
        return None
    v = None
    if inv.vendor_gstin:
        v = db.scalar(select(Vendor).where(Vendor.organization_id == inv.organization_id, Vendor.gstin == inv.vendor_gstin))
    elif inv.vendor_name:
        v = db.scalar(select(Vendor).where(Vendor.organization_id == inv.organization_id, Vendor.gstin.is_(None),
                                           Vendor.name.ilike(inv.vendor_name)))
    if v is None:
        v = Vendor(organization_id=inv.organization_id, name=inv.vendor_name or inv.vendor_gstin, gstin=inv.vendor_gstin,
                   category=inv.category, known_names=[inv.vendor_name] if inv.vendor_name else [])
        db.add(v)
        db.flush()
    elif inv.vendor_name and inv.vendor_name not in (v.known_names or []):
        v.known_names = [*(v.known_names or []), inv.vendor_name]
    inv.vendor_id = v.id
    return v
