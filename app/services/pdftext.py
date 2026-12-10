"""Pre-fill the converter form from a plain Word/Excel PDF invoice.

This is a best-effort, rule-based reader for typical German invoices. It
never guesses silently: every value lands in an editable form field and the
user confirms before ZUGFeRD is generated.
"""
from __future__ import annotations

import io
import re
from datetime import date

DATE_RE = r"(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{2,4})"
AMOUNT_RE = r"(-?\d{1,3}(?:\.\d{3})*,\d{2}|-?\d+,\d{2}|-?\d+\.\d{2})"


def pdf_text(pdf: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf))
    return "\n".join((page.extract_text() or "") for page in reader.pages[:10])


def _iso(m) -> str:
    dd, mm, yy = m
    y = int(yy)
    if y < 100:
        y += 2000
    try:
        return date(y, int(mm), int(dd)).isoformat()
    except ValueError:
        return ""


def _amount(s: str) -> str:
    s = s.strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    return s


def _find(patterns, text, flags=re.IGNORECASE):
    for p in patterns:
        m = re.search(p, text, flags)
        if m:
            return m
    return None


def guess_fields(text: str) -> dict:
    t = text.replace("\xa0", " ")
    out: dict = {"seller": {}, "buyer": {}, "lines": []}

    m = _find([r"Rechnungs-?\s?(?:nummer|nr\.?)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/_.]{1,30})",
               r"Rechnung\s+(?:Nr\.?|Nummer)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/_.]{1,30})",
               r"Invoice\s+(?:No\.?|Number)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/_.]{1,30})"], t)
    if m:
        out["number"] = m.group(1).rstrip(".")

    m = _find([r"Rechnungsdatum\s*[:]?\s*" + DATE_RE, r"Datum\s*[:]?\s*" + DATE_RE], t)
    if m:
        out["issue_date"] = _iso(m.groups()[-3:])
    m = _find([r"Liefer(?:datum|ung)\s*[:]?\s*" + DATE_RE, r"Leistungs(?:datum|zeitraum)\s*[:]?\s*" + DATE_RE], t)
    if m:
        out["delivery_date"] = _iso(m.groups()[-3:])
    m = _find([r"(?:fällig|zahlbar)\s+(?:am|bis(?: zum)?)\s*" + DATE_RE], t)
    if m:
        out["due_date"] = _iso(m.groups()[-3:])
    m = _find([r"(Zahlbar[^\n]{0,80}|Zahlungsziel[^\n]{0,80}|innerhalb von \d+ Tagen[^\n]{0,60})"], t)
    if m:
        out["payment_terms"] = m.group(1).strip()

    m = _find([r"\b(DE\s?\d{3}\s?\d{3}\s?\d{3})\b"], t, 0)
    if m:
        out["seller"]["vat_id"] = m.group(1).replace(" ", "")
    m = _find([r"Steuer-?\s?(?:nummer|nr\.?)\s*[:]?\s*(\d{2,3}/\d{3,4}/\d{4,5}|\d{10,13})"], t)
    if m:
        out["seller"]["tax_number"] = m.group(1)
    m = _find([r"\b(DE\d{2}(?:\s?\d{4}){4}\s?\d{2})\b"], t, 0)
    if m:
        out["iban"] = m.group(1).replace(" ", "")
    m = _find([r"BIC\s*[:]?\s*([A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)"], t)
    if m:
        out["bic"] = m.group(1)
    m = _find([r"[\w.+-]+@[\w-]+\.[\w.-]+"], t, 0)
    if m:
        out["seller"]["email"] = m.group(0)

    m = _find([r"(?:Gesamtbetrag|Rechnungsbetrag|Bruttobetrag|Gesamtsumme|Endbetrag|Summe brutto|Zu zahlen)"
               r"[^\d\n]{0,30}" + AMOUNT_RE], t)
    if m:
        out["gross_total"] = _amount(m.group(1))
    m = _find([r"(?:Nettobetrag|Summe netto|Netto(?:summe)?|Zwischensumme)[^\d\n]{0,30}" + AMOUNT_RE], t)
    if m:
        out["net_total"] = _amount(m.group(1))
    m = _find([r"(\d{1,2})(?:,0+)?\s?%\s*(?:USt|MwSt|Umsatzsteuer|Mehrwertsteuer)",
               r"(?:USt|MwSt|Umsatzsteuer|Mehrwertsteuer)\.?\s*(\d{1,2})(?:,0+)?\s?%"], t)
    rate = m.group(1) if m else "19"
    out["vat_rate"] = rate
    if re.search(r"§\s?13b|Reverse[- ]Charge|Steuerschuldnerschaft des Leistungsempfängers", t, re.I):
        out["vat_category"] = "AE"
    elif re.search(r"§\s?19 UStG|Kleinunternehmer", t, re.I):
        out["vat_category"] = "E"
        out["exemption_reason"] = "Kein Ausweis von Umsatzsteuer, da Kleinunternehmer gemäß § 19 UStG"

    # Seller name: first non-empty line that looks like a company
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    for ln in lines[:15]:
        if re.search(r"\b(GmbH|AG|UG|KG|OHG|e\.K\.|GbR|mbH|Inh\.)\b", ln):
            out["seller"]["name"] = ln[:120]
            break

    # Address lines "12345 Stadt"
    addrs = [(i, re.match(r"^(\d{5})\s+(.+)$", ln)) for i, ln in enumerate(lines[:40])]
    addrs = [(i, m) for i, m in addrs if m]
    for (i, m), who in zip(addrs[:2], ("seller", "buyer")):
        out[who].setdefault("zip", m.group(1))
        out[who].setdefault("city", m.group(2)[:60])
        if i > 0 and re.search(r"\d", lines[i - 1]):
            out[who].setdefault("street", lines[i - 1][:80])
        if who == "buyer" and i > 1 and not out["buyer"].get("name"):
            out["buyer"]["name"] = lines[i - 2][:120]

    # One summary line from the net total, so the form is never empty.
    net = out.get("net_total")
    if not net and out.get("gross_total"):
        try:
            g = float(out["gross_total"])
            net = f"{g / (1 + float(rate) / 100):.2f}"
        except ValueError:
            net = ""
    out["lines"].append({"name": "Leistung laut Rechnung", "quantity": "1", "unit": "C62",
                         "price": net or "", "vat_rate": rate, "vat_category": out.get("vat_category", "S")})
    return out
