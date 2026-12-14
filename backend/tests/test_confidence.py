from decimal import Decimal

from app.services.extraction import ExtractedInvoice, score_fields


def test_model_self_confidence_cannot_make_inferred_values_high():
    text = "ACME LTD\nGSTIN 27AABCP7312K1ZC\nBill No A-1  Dt 01-12-2026\nAmt Payable 1,180.00\nConsignee 27AAKFS4821M1ZQ"
    ex = ExtractedInvoice(vendor_name="ACME LTD", vendor_gstin="27AABCP7312K1ZC", place_of_supply="27", invoice_number="A-1",
                          taxable_value=Decimal("1000.00"), total=Decimal("1180.00"),
                          field_confidence={k: 1.0 for k in ("vendor_name", "vendor_gstin", "place_of_supply", "taxable_value", "total", "invoice_number")})
    s = score_fields(ex, text, 1.0)
    assert s["vendor_gstin"][1] == "high" and s["total"][1] == "high"
    assert s["place_of_supply"][1] != "high"  # "27" only occurs inside GSTINs
    assert s["taxable_value"][0] <= 0.70      # computed by the model, not printed
    assert all(v[0] < 1.0 for v in s.values())


def test_place_of_supply_counts_when_labelled():
    ex = ExtractedInvoice(place_of_supply="27", field_confidence={"place_of_supply": 0.9})
    assert score_fields(ex, "Place of Supply: Maharashtra (27)", 1.0)["place_of_supply"][1] == "high"
