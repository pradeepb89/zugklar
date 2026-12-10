"""Read the business fields of a CII or UBL invoice into a plain dict.

The dict is used for the readable invoice view (similar to the ELSTER
E-Rechnungs-Viewer), the inbox list, the DATEV export and the
§ 14 UStG Pflichtangaben check.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from lxml import etree

NS = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
}

TYPE_CODES = {
    "380": "Rechnung",
    "381": "Gutschrift",
    "384": "Rechnungskorrektur",
    "389": "Gutschrift (Selbstfakturierung)",
    "326": "Teilrechnung",
    "386": "Vorauszahlungsrechnung",
    "875": "Teilschlussrechnung (Bau)",
    "876": "Teilrechnung (Bau)",
    "877": "Schlussrechnung (Bau)",
    "751": "Rechnungsinformation",
}


def _t(el, path):
    if el is None:
        return ""
    v = el.findtext(path, namespaces=NS)
    return (v or "").strip()


def _dec(v):
    try:
        return str(Decimal(v)) if v not in (None, "") else ""
    except InvalidOperation:
        return ""


def _cii_date(v: str) -> str:
    v = (v or "").strip()
    if len(v) == 8 and v.isdigit():
        return f"{v[0:4]}-{v[4:6]}-{v[6:8]}"
    return v


def _cii_party(p):
    if p is None:
        return {}
    vat_id, tax_no = "", ""
    for reg in p.findall("ram:SpecifiedTaxRegistration/ram:ID", NS):
        if reg.get("schemeID") == "VA":
            vat_id = (reg.text or "").strip()
        elif reg.get("schemeID") == "FC":
            tax_no = (reg.text or "").strip()
    addr = p.find("ram:PostalTradeAddress", NS)
    return {
        "name": _t(p, "ram:Name"),
        "street": _t(addr, "ram:LineOne"),
        "zip": _t(addr, "ram:PostcodeCode"),
        "city": _t(addr, "ram:CityName"),
        "country": _t(addr, "ram:CountryID"),
        "vat_id": vat_id,
        "tax_number": tax_no,
        "email": _t(p, "ram:URIUniversalCommunication/ram:URIID"),
        "contact": _t(p, "ram:DefinedTradeContact/ram:PersonName"),
    }


def _ubl_party(p):
    if p is None:
        return {}
    vat_id, tax_no = "", ""
    for ts in p.findall("cac:PartyTaxScheme", NS):
        scheme = _t(ts, "cac:TaxScheme/cbc:ID")
        if scheme == "VAT":
            vat_id = _t(ts, "cbc:CompanyID")
        else:
            tax_no = _t(ts, "cbc:CompanyID")
    addr = p.find("cac:PostalAddress", NS)
    return {
        "name": _t(p, "cac:PartyLegalEntity/cbc:RegistrationName") or _t(p, "cac:PartyName/cbc:Name"),
        "street": _t(addr, "cbc:StreetName"),
        "zip": _t(addr, "cbc:PostalZone"),
        "city": _t(addr, "cbc:CityName"),
        "country": _t(addr, "cac:Country/cbc:IdentificationCode"),
        "vat_id": vat_id,
        "tax_number": tax_no,
        "email": _t(p, "cbc:EndpointID"),
        "contact": _t(p, "cac:Contact/cbc:Name"),
    }


def extract_fields(doc) -> dict:
    root = doc.getroot() if hasattr(doc, "getroot") else doc
    q = etree.QName(root)
    if q.localname == "CrossIndustryInvoice":
        return _extract_cii(root)
    return _extract_ubl(root)


def _extract_cii(root) -> dict:
    ed = root.find("rsm:ExchangedDocument", NS)
    tx = root.find("rsm:SupplyChainTradeTransaction", NS)
    agr = tx.find("ram:ApplicableHeaderTradeAgreement", NS) if tx is not None else None
    dlv = tx.find("ram:ApplicableHeaderTradeDelivery", NS) if tx is not None else None
    stl = tx.find("ram:ApplicableHeaderTradeSettlement", NS) if tx is not None else None
    sums = stl.find("ram:SpecifiedTradeSettlementHeaderMonetarySummation", NS) if stl is not None else None

    lines = []
    for li in tx.findall("ram:IncludedSupplyChainTradeLineItem", NS) if tx is not None else []:
        lines.append({
            "name": _t(li, "ram:SpecifiedTradeProduct/ram:Name"),
            "quantity": _dec(_t(li, "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity")),
            "unit": (li.find("ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", NS).get("unitCode")
                     if li.find("ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", NS) is not None else ""),
            "price": _dec(_t(li, "ram:SpecifiedLineTradeAgreement/ram:NetPriceProductTradePrice/ram:ChargeAmount")),
            "net": _dec(_t(li, "ram:SpecifiedLineTradeSettlement/ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount")),
            "vat_rate": _dec(_t(li, "ram:SpecifiedLineTradeSettlement/ram:ApplicableTradeTax/ram:RateApplicablePercent")),
            "vat_category": _t(li, "ram:SpecifiedLineTradeSettlement/ram:ApplicableTradeTax/ram:CategoryCode"),
        })

    vat = []
    for t in stl.findall("ram:ApplicableTradeTax", NS) if stl is not None else []:
        vat.append({
            "category": _t(t, "ram:CategoryCode"),
            "rate": _dec(_t(t, "ram:RateApplicablePercent")),
            "basis": _dec(_t(t, "ram:BasisAmount")),
            "tax": _dec(_t(t, "ram:CalculatedAmount")),
            "exemption_reason": _t(t, "ram:ExemptionReason"),
        })

    type_code = _t(ed, "ram:TypeCode")
    return {
        "number": _t(ed, "ram:ID"),
        "type_code": type_code,
        "type_label": TYPE_CODES.get(type_code, type_code),
        "issue_date": _cii_date(_t(ed, "ram:IssueDateTime/udt:DateTimeString")),
        "delivery_date": _cii_date(_t(dlv, "ram:ActualDeliverySupplyChainEvent/ram:OccurrenceDateTime/udt:DateTimeString")),
        "period_start": _cii_date(_t(stl, "ram:BillingSpecifiedPeriod/ram:StartDateTime/udt:DateTimeString")),
        "period_end": _cii_date(_t(stl, "ram:BillingSpecifiedPeriod/ram:EndDateTime/udt:DateTimeString")),
        "due_date": _cii_date(_t(stl, "ram:SpecifiedTradePaymentTerms/ram:DueDateDateTime/udt:DateTimeString")),
        "payment_terms": _t(stl, "ram:SpecifiedTradePaymentTerms/ram:Description"),
        "currency": _t(stl, "ram:InvoiceCurrencyCode"),
        "buyer_reference": _t(agr, "ram:BuyerReference"),
        "order_reference": _t(agr, "ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID"),
        "seller": _cii_party(agr.find("ram:SellerTradeParty", NS) if agr is not None else None),
        "buyer": _cii_party(agr.find("ram:BuyerTradeParty", NS) if agr is not None else None),
        "iban": _t(stl, "ram:SpecifiedTradeSettlementPaymentMeans/ram:PayeePartyCreditorFinancialAccount/ram:IBANID"),
        "bic": _t(stl, "ram:SpecifiedTradeSettlementPaymentMeans/ram:PayeeSpecifiedCreditorFinancialInstitution/ram:BICID"),
        "net_total": _dec(_t(sums, "ram:TaxBasisTotalAmount")),
        "tax_total": _dec(_t(sums, "ram:TaxTotalAmount")),
        "gross_total": _dec(_t(sums, "ram:GrandTotalAmount")),
        "due_payable": _dec(_t(sums, "ram:DuePayableAmount")),
        "notes": [(n.text or "").strip() for n in ed.findall("ram:IncludedNote/ram:Content", NS)] if ed is not None else [],
        "vat_breakdown": vat,
        "lines": lines,
    }


def _extract_ubl(root) -> dict:
    is_cn = etree.QName(root).localname == "CreditNote"
    line_tag = "cac:CreditNoteLine" if is_cn else "cac:InvoiceLine"
    qty_tag = "cbc:CreditedQuantity" if is_cn else "cbc:InvoicedQuantity"
    lines = []
    for li in root.findall(line_tag, NS):
        q = li.find(qty_tag, NS)
        lines.append({
            "name": _t(li, "cac:Item/cbc:Name"),
            "quantity": _dec(q.text if q is not None else ""),
            "unit": q.get("unitCode") if q is not None else "",
            "price": _dec(_t(li, "cac:Price/cbc:PriceAmount")),
            "net": _dec(_t(li, "cbc:LineExtensionAmount")),
            "vat_rate": _dec(_t(li, "cac:Item/cac:ClassifiedTaxCategory/cbc:Percent")),
            "vat_category": _t(li, "cac:Item/cac:ClassifiedTaxCategory/cbc:ID"),
        })
    vat = []
    for st in root.findall("cac:TaxTotal/cac:TaxSubtotal", NS):
        vat.append({
            "category": _t(st, "cac:TaxCategory/cbc:ID"),
            "rate": _dec(_t(st, "cac:TaxCategory/cbc:Percent")),
            "basis": _dec(_t(st, "cbc:TaxableAmount")),
            "tax": _dec(_t(st, "cbc:TaxAmount")),
            "exemption_reason": _t(st, "cac:TaxCategory/cbc:TaxExemptionReason"),
        })
    lmt = root.find("cac:LegalMonetaryTotal", NS)
    type_code = _t(root, "cbc:CreditNoteTypeCode" if is_cn else "cbc:InvoiceTypeCode")
    return {
        "number": _t(root, "cbc:ID"),
        "type_code": type_code,
        "type_label": TYPE_CODES.get(type_code, type_code),
        "issue_date": _t(root, "cbc:IssueDate"),
        "delivery_date": _t(root, "cac:Delivery/cbc:ActualDeliveryDate"),
        "period_start": _t(root, "cac:InvoicePeriod/cbc:StartDate"),
        "period_end": _t(root, "cac:InvoicePeriod/cbc:EndDate"),
        "due_date": _t(root, "cbc:DueDate"),
        "payment_terms": _t(root, "cac:PaymentTerms/cbc:Note"),
        "currency": _t(root, "cbc:DocumentCurrencyCode"),
        "buyer_reference": _t(root, "cbc:BuyerReference"),
        "order_reference": _t(root, "cac:OrderReference/cbc:ID"),
        "seller": _ubl_party(root.find("cac:AccountingSupplierParty/cac:Party", NS)),
        "buyer": _ubl_party(root.find("cac:AccountingCustomerParty/cac:Party", NS)),
        "iban": _t(root, "cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:ID"),
        "bic": _t(root, "cac:PaymentMeans/cac:PayeeFinancialAccount/cac:FinancialInstitutionBranch/cbc:ID"),
        "net_total": _dec(_t(lmt, "cbc:TaxExclusiveAmount")),
        "tax_total": _dec(_t(root, "cac:TaxTotal/cbc:TaxAmount")),
        "gross_total": _dec(_t(lmt, "cbc:TaxInclusiveAmount")),
        "due_payable": _dec(_t(lmt, "cbc:PayableAmount")),
        "notes": [(n.text or "").strip() for n in root.findall("cbc:Note", NS)],
        "vat_breakdown": vat,
        "lines": lines,
    }


def pflichtangaben(f: dict) -> list[tuple[str, bool]]:
    """Plain check of the invoice details required by § 14 Abs. 4 UStG.

    This is a readability aid, not tax advice: it only checks that the
    fields are present in the structured data.
    """
    s, b = f.get("seller") or {}, f.get("buyer") or {}
    return [
        ("Name und Anschrift des Leistenden", bool(s.get("name") and s.get("city"))),
        ("Name und Anschrift des Leistungsempfängers", bool(b.get("name") and b.get("city"))),
        ("Steuernummer oder USt-IdNr. des Leistenden", bool(s.get("vat_id") or s.get("tax_number"))),
        ("Ausstellungsdatum", bool(f.get("issue_date"))),
        ("Fortlaufende Rechnungsnummer", bool(f.get("number"))),
        ("Menge und Art der Leistung", bool(f.get("lines")) and all(l.get("name") for l in f.get("lines", []))),
        ("Zeitpunkt bzw. Zeitraum der Leistung", bool(f.get("delivery_date") or f.get("period_start"))),
        ("Entgelt nach Steuersätzen aufgeschlüsselt", bool(f.get("vat_breakdown"))),
        ("Steuersatz und Steuerbetrag (oder Hinweis auf Steuerbefreiung)",
         all(v.get("rate") != "" or v.get("exemption_reason") for v in f.get("vat_breakdown", []))
         and bool(f.get("vat_breakdown"))),
    ]


def parse_iso(d: str) -> date | None:
    try:
        return date.fromisoformat(d)
    except (TypeError, ValueError):
        return None
