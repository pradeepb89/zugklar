import re

from app.services.validator import FEHLERHAFT, GUELTIG, validate
from app.services.zugferd import build_cii_xml, make_zugferd_pdf

from .conftest import FIX

SAMPLE = {
    "number": "RE-2026-001", "issue_date": "2026-12-10", "delivery_date": "2026-12-05", "due_date": "2026-12-24",
    "payment_terms": "Zahlbar innerhalb von 14 Tagen", "iban": "DE02120300000000202051",
    "seller": {"name": "Muster GmbH", "street": "Hauptstr. 1", "zip": "60311", "city": "Frankfurt am Main",
               "country": "DE", "vat_id": "DE123456789"},
    "buyer": {"name": "Kunde AG", "street": "Bahnhofstr. 5", "zip": "10115", "city": "Berlin", "country": "DE"},
    "lines": [{"name": "Beratung", "quantity": "3", "unit": "HUR", "price": "120,00", "vat_rate": "19"},
              {"name": "Fachbuch", "quantity": "1", "price": "39.90", "vat_rate": "7"}],
}


def test_xrechnung_cii_valid():
    r = validate((FIX / "xrechnung_cii.xml").read_bytes())
    assert r.status == GUELTIG, r.findings
    assert r.profile.startswith("XRechnung")
    assert r.fields["number"]


def test_xrechnung_ubl_valid():
    r = validate((FIX / "xrechnung_ubl.xml").read_bytes())
    assert r.status == GUELTIG, r.findings
    assert r.syntax == "UBL"


def test_broken_totals_and_missing_leitweg_id():
    x = (FIX / "xrechnung_cii.xml").read_bytes()
    x = re.sub(rb"<ram:BuyerReference>[^<]*</ram:BuyerReference>", b"", x)
    x = re.sub(rb"<ram:GrandTotalAmount>([^<]*)<", b"<ram:GrandTotalAmount>99999.99<", x)
    r = validate(x)
    codes = {f.code for f in r.errors}
    assert r.status == FEHLERHAFT
    assert "BR-DE-15" in codes and "BR-CO-15" in codes


def test_plain_pdf_is_not_e_invoice(plain_pdf):
    r = validate(plain_pdf)
    assert r.status == FEHLERHAFT and r.container == "PDF"


def test_minimum_profile_is_not_e_invoice():
    xml = build_cii_xml(SAMPLE).replace(b"urn:cen.eu:en16931:2017<", b"urn:factur-x.eu:1p0:minimum<")
    r = validate(xml)
    assert r.status == FEHLERHAFT and not r.is_e_invoice


def test_generated_zugferd_roundtrip(plain_pdf):
    xml = build_cii_xml(SAMPLE)
    assert validate(xml).status == GUELTIG
    pdf = make_zugferd_pdf(plain_pdf, xml, "Rechnung RE-2026-001")
    r = validate(pdf)
    assert r.status == GUELTIG, [f.__dict__ for f in r.findings] + r.notes
    assert r.fields["gross_total"] == "471.09"  # 360 + 68.40 (19 %) + 39.90 + 2.79 (7 %)
    assert not any("PDF/A" in n for n in r.notes)


def test_not_xml():
    assert validate(b"hello").status == FEHLERHAFT
