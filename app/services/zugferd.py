"""Build ZUGFeRD 2.5 (Factur-X 1.09) EN 16931 invoices.

`build_cii_xml(data)` turns the converter form data into CII XML in the
EN 16931 (COMFORT) profile, and `make_zugferd_pdf(pdf, xml)` embeds it into
the original PDF as `factur-x.xml` with PDF/A-3 metadata, using the
`factur-x` library (Akretion).
"""
from __future__ import annotations

from collections import OrderedDict
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from lxml import etree

RSM = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
RAM = "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
UDT = "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100"
QDT = "urn:un:unece:uncefact:data:standard:QualifiedDataType:100"
NSMAP = {"rsm": RSM, "ram": RAM, "udt": UDT, "qdt": QDT}

GUIDELINE_EN16931 = "urn:cen.eu:en16931:2017"

CENT = Decimal("0.01")

# VAT categories (UNTDID 5305) with default German exemption wording
VAT_CATEGORIES = OrderedDict([
    ("S", "Regelsteuersatz / ermäßigter Satz"),
    ("Z", "Nullsatz (z. B. Photovoltaik § 12 Abs. 3 UStG)"),
    ("E", "Steuerbefreit"),
    ("AE", "Reverse Charge (§ 13b UStG)"),
    ("K", "Innergemeinschaftliche Lieferung"),
    ("G", "Ausfuhrlieferung (Drittland)"),
    ("O", "Nicht steuerbar"),
])
DEFAULT_EXEMPTION = {
    "E": "Steuerfreie Leistung",
    "AE": "Steuerschuldnerschaft des Leistungsempfängers (§ 13b UStG)",
    "K": "Steuerfreie innergemeinschaftliche Lieferung (§ 4 Nr. 1b UStG)",
    "G": "Steuerfreie Ausfuhrlieferung (§ 4 Nr. 1a UStG)",
    "O": "Nicht im Inland steuerbare Leistung",
}

UNITS = OrderedDict([
    ("C62", "Stück"),
    ("HUR", "Stunde"),
    ("DAY", "Tag"),
    ("MON", "Monat"),
    ("KGM", "Kilogramm"),
    ("MTR", "Meter"),
    ("MTK", "Quadratmeter"),
    ("LTR", "Liter"),
    ("KMT", "Kilometer"),
    ("LS", "Pauschale"),
])


def d(v, default="0") -> Decimal:
    if v is None or str(v).strip() == "":
        v = default
    s = str(v).strip().replace(" ", "")
    # German number format: 1.234,56
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation as exc:
        raise ValueError(f"Ungültige Zahl: {v}") from exc


def money(v: Decimal) -> str:
    return str(v.quantize(CENT, rounding=ROUND_HALF_UP))


def compute(data: dict) -> dict:
    """Compute line totals, VAT breakdown and document totals."""
    lines = []
    for ln in data.get("lines", []):
        if not (ln.get("name") or "").strip():
            continue
        qty = d(ln.get("quantity"), "1")
        price = d(ln.get("price"))
        cat = (ln.get("vat_category") or "S").upper()
        rate = d(ln.get("vat_rate"), "19") if cat == "S" else Decimal("0")
        net = (qty * price).quantize(CENT, rounding=ROUND_HALF_UP)
        lines.append({**ln, "quantity": qty, "price": price, "vat_category": cat, "vat_rate": rate, "net": net,
                      "unit": ln.get("unit") or "C62"})
    groups: "OrderedDict[tuple, dict]" = OrderedDict()
    for ln in lines:
        key = (ln["vat_category"], ln["vat_rate"])
        g = groups.setdefault(key, {"category": key[0], "rate": key[1], "basis": Decimal("0")})
        g["basis"] += ln["net"]
    for g in groups.values():
        g["tax"] = (g["basis"] * g["rate"] / 100).quantize(CENT, rounding=ROUND_HALF_UP)
        if g["category"] != "S":
            g["exemption_reason"] = (data.get("exemption_reason") or DEFAULT_EXEMPTION.get(g["category"], "")).strip()
    line_total = sum((ln["net"] for ln in lines), Decimal("0"))
    tax_total = sum((g["tax"] for g in groups.values()), Decimal("0"))
    prepaid = d(data.get("prepaid"), "0")
    gross = line_total + tax_total
    return {
        "lines": lines,
        "vat": list(groups.values()),
        "line_total": line_total,
        "tax_total": tax_total,
        "gross_total": gross,
        "prepaid": prepaid,
        "due_payable": gross - prepaid,
    }


def _date102(parent, tag, iso: str):
    el = etree.SubElement(parent, tag)
    s = etree.SubElement(el, f"{{{UDT}}}DateTimeString", format="102")
    s.text = iso.replace("-", "")
    return el


def _sub(parent, tag, text=None, **attrs):
    el = etree.SubElement(parent, tag, **attrs)
    if text is not None:
        el.text = str(text)
    return el


def _party(parent, tag, p: dict):
    party = _sub(parent, f"{{{RAM}}}{tag}")
    _sub(party, f"{{{RAM}}}Name", p.get("name", "").strip())
    if p.get("contact") or p.get("phone"):
        c = _sub(party, f"{{{RAM}}}DefinedTradeContact")
        if p.get("contact"):
            _sub(c, f"{{{RAM}}}PersonName", p["contact"])
        if p.get("phone"):
            _sub(_sub(c, f"{{{RAM}}}TelephoneUniversalCommunication"), f"{{{RAM}}}CompleteNumber", p["phone"])
    addr = _sub(party, f"{{{RAM}}}PostalTradeAddress")
    if p.get("zip"):
        _sub(addr, f"{{{RAM}}}PostcodeCode", p["zip"])
    if p.get("street"):
        _sub(addr, f"{{{RAM}}}LineOne", p["street"])
    if p.get("city"):
        _sub(addr, f"{{{RAM}}}CityName", p["city"])
    _sub(addr, f"{{{RAM}}}CountryID", (p.get("country") or "DE").upper())
    if p.get("email"):
        uri = _sub(party, f"{{{RAM}}}URIUniversalCommunication")
        _sub(uri, f"{{{RAM}}}URIID", p["email"], schemeID="EM")
    if p.get("vat_id"):
        _sub(_sub(party, f"{{{RAM}}}SpecifiedTaxRegistration"), f"{{{RAM}}}ID", p["vat_id"].replace(" ", ""),
             schemeID="VA")
    if p.get("tax_number"):
        _sub(_sub(party, f"{{{RAM}}}SpecifiedTaxRegistration"), f"{{{RAM}}}ID", p["tax_number"], schemeID="FC")
    return party


def build_cii_xml(data: dict) -> bytes:
    """Return CII XML (EN 16931 profile) for the converter form data."""
    calc = compute(data)
    if not calc["lines"]:
        raise ValueError("Bitte mindestens eine Rechnungsposition angeben.")
    cur = (data.get("currency") or "EUR").upper()

    root = etree.Element(f"{{{RSM}}}CrossIndustryInvoice", nsmap=NSMAP)
    ctx = _sub(root, f"{{{RSM}}}ExchangedDocumentContext")
    _sub(_sub(ctx, f"{{{RAM}}}GuidelineSpecifiedDocumentContextParameter"), f"{{{RAM}}}ID", GUIDELINE_EN16931)

    doc = _sub(root, f"{{{RSM}}}ExchangedDocument")
    _sub(doc, f"{{{RAM}}}ID", data["number"].strip())
    _sub(doc, f"{{{RAM}}}TypeCode", data.get("type_code") or "380")
    _date102(doc, f"{{{RAM}}}IssueDateTime", data["issue_date"])
    for note in [n for n in (data.get("note") or "").split("\n") if n.strip()]:
        _sub(_sub(doc, f"{{{RAM}}}IncludedNote"), f"{{{RAM}}}Content", note.strip())

    tx = _sub(root, f"{{{RSM}}}SupplyChainTradeTransaction")
    for i, ln in enumerate(calc["lines"], start=1):
        li = _sub(tx, f"{{{RAM}}}IncludedSupplyChainTradeLineItem")
        _sub(_sub(li, f"{{{RAM}}}AssociatedDocumentLineDocument"), f"{{{RAM}}}LineID", i)
        _sub(_sub(li, f"{{{RAM}}}SpecifiedTradeProduct"), f"{{{RAM}}}Name", ln["name"].strip())
        agr = _sub(li, f"{{{RAM}}}SpecifiedLineTradeAgreement")
        _sub(_sub(agr, f"{{{RAM}}}NetPriceProductTradePrice"), f"{{{RAM}}}ChargeAmount", str(ln["price"]))
        dlv = _sub(li, f"{{{RAM}}}SpecifiedLineTradeDelivery")
        _sub(dlv, f"{{{RAM}}}BilledQuantity", str(ln["quantity"]), unitCode=ln["unit"])
        stl = _sub(li, f"{{{RAM}}}SpecifiedLineTradeSettlement")
        tax = _sub(stl, f"{{{RAM}}}ApplicableTradeTax")
        _sub(tax, f"{{{RAM}}}TypeCode", "VAT")
        _sub(tax, f"{{{RAM}}}CategoryCode", ln["vat_category"])
        _sub(tax, f"{{{RAM}}}RateApplicablePercent", str(ln["vat_rate"]))
        _sub(_sub(stl, f"{{{RAM}}}SpecifiedTradeSettlementLineMonetarySummation"), f"{{{RAM}}}LineTotalAmount",
             money(ln["net"]))

    agr = _sub(tx, f"{{{RAM}}}ApplicableHeaderTradeAgreement")
    if data.get("buyer_reference"):
        _sub(agr, f"{{{RAM}}}BuyerReference", data["buyer_reference"])
    _party(agr, "SellerTradeParty", data.get("seller", {}))
    _party(agr, "BuyerTradeParty", data.get("buyer", {}))
    if data.get("order_reference"):
        _sub(_sub(agr, f"{{{RAM}}}BuyerOrderReferencedDocument"), f"{{{RAM}}}IssuerAssignedID",
             data["order_reference"])

    dlv = _sub(tx, f"{{{RAM}}}ApplicableHeaderTradeDelivery")
    if data.get("delivery_date"):
        ev = _sub(dlv, f"{{{RAM}}}ActualDeliverySupplyChainEvent")
        _date102(ev, f"{{{RAM}}}OccurrenceDateTime", data["delivery_date"])

    stl = _sub(tx, f"{{{RAM}}}ApplicableHeaderTradeSettlement")
    if data.get("payment_reference"):
        _sub(stl, f"{{{RAM}}}PaymentReference", data["payment_reference"])
    _sub(stl, f"{{{RAM}}}InvoiceCurrencyCode", cur)
    pm = _sub(stl, f"{{{RAM}}}SpecifiedTradeSettlementPaymentMeans")
    iban = (data.get("iban") or "").replace(" ", "").upper()
    _sub(pm, f"{{{RAM}}}TypeCode", "58" if iban else "1")
    if iban:
        acc = _sub(pm, f"{{{RAM}}}PayeePartyCreditorFinancialAccount")
        _sub(acc, f"{{{RAM}}}IBANID", iban)
        if data.get("bic"):
            _sub(_sub(pm, f"{{{RAM}}}PayeeSpecifiedCreditorFinancialInstitution"), f"{{{RAM}}}BICID",
                 data["bic"].replace(" ", "").upper())
    for g in calc["vat"]:
        t = _sub(stl, f"{{{RAM}}}ApplicableTradeTax")
        _sub(t, f"{{{RAM}}}CalculatedAmount", money(g["tax"]))
        _sub(t, f"{{{RAM}}}TypeCode", "VAT")
        if g.get("exemption_reason"):
            _sub(t, f"{{{RAM}}}ExemptionReason", g["exemption_reason"])
        _sub(t, f"{{{RAM}}}BasisAmount", money(g["basis"]))
        _sub(t, f"{{{RAM}}}CategoryCode", g["category"])
        _sub(t, f"{{{RAM}}}RateApplicablePercent", str(g["rate"]))
    if data.get("period_start") and data.get("period_end"):
        per = _sub(stl, f"{{{RAM}}}BillingSpecifiedPeriod")
        _date102(per, f"{{{RAM}}}StartDateTime", data["period_start"])
        _date102(per, f"{{{RAM}}}EndDateTime", data["period_end"])
    if data.get("payment_terms") or data.get("due_date"):
        pt = _sub(stl, f"{{{RAM}}}SpecifiedTradePaymentTerms")
        if data.get("payment_terms"):
            _sub(pt, f"{{{RAM}}}Description", data["payment_terms"])
        if data.get("due_date"):
            _date102(pt, f"{{{RAM}}}DueDateDateTime", data["due_date"])
    s = _sub(stl, f"{{{RAM}}}SpecifiedTradeSettlementHeaderMonetarySummation")
    _sub(s, f"{{{RAM}}}LineTotalAmount", money(calc["line_total"]))
    _sub(s, f"{{{RAM}}}TaxBasisTotalAmount", money(calc["line_total"]))
    _sub(s, f"{{{RAM}}}TaxTotalAmount", money(calc["tax_total"]), currencyID=cur)
    _sub(s, f"{{{RAM}}}GrandTotalAmount", money(calc["gross_total"]))
    if calc["prepaid"]:
        _sub(s, f"{{{RAM}}}TotalPrepaidAmount", money(calc["prepaid"]))
    _sub(s, f"{{{RAM}}}DuePayableAmount", money(calc["due_payable"]))

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def make_zugferd_pdf(pdf: bytes, xml: bytes, title: str = "") -> bytes:
    from facturx import generate_from_binary

    meta = None
    if title:
        meta = {"author": "", "keywords": "Factur-X, ZUGFeRD, E-Rechnung", "title": title,
                "subject": title}
    return generate_from_binary(pdf, xml, flavor="factur-x", level="en16931", check_xsd=True,
                                pdf_metadata=meta, lang="de-DE")
