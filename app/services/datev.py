"""Monthly export for the tax advisor (Steuerberater).

The ZIP contains
* `EXTF_Buchungsstapel_<JJJJ-MM>.csv` – booking proposals in the DATEV
  format (EXTF, format version 700, category 21 "Buchungsstapel"),
  Windows-1252, semicolon separated. One booking line per VAT rate.
* `Belege/Eingang/...` and `Belege/Ausgang/...` – the original invoice
  files (PDF/XML) so the advisor can attach them in DATEV Unternehmen online.
* `Uebersicht_<JJJJ-MM>.csv` – a readable list for Excel.

Accounts default to SKR03 and can be changed in the settings. The advisor
should test-import the first file before relying on it.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal

SKR_DEFAULTS = {
    "SKR03": {"debitor": "10000", "kreditor": "70000", "erloes_19": "8400", "erloes_7": "8300",
              "erloes_0": "8337", "aufwand": "4980"},
    "SKR04": {"debitor": "10000", "kreditor": "70000", "erloes_19": "4400", "erloes_7": "4300",
              "erloes_0": "4337", "aufwand": "6815"},
}
# BU-Schlüssel for input VAT when booking on a non-automatic expense account
BU_VORSTEUER = {"19": "9", "7": "8"}

COLUMNS = [
    "Umsatz (ohne Soll/Haben-Kz)", "Soll/Haben-Kennzeichen", "WKZ Umsatz", "Kurs", "Basis-Umsatz",
    "WKZ Basis-Umsatz", "Konto", "Gegenkonto (ohne BU-Schlüssel)", "BU-Schlüssel", "Belegdatum",
    "Belegfeld 1", "Belegfeld 2", "Skonto", "Buchungstext",
]


def _q(v: str) -> str:
    return '"' + str(v).replace('"', '""') + '"'


def _num(v: Decimal) -> str:
    return f"{v:.2f}".replace(".", ",")


def _belegfeld(s: str) -> str:
    # Belegfeld 1: max. 36 characters, letters, digits and $ & % * + - /
    return re.sub(r"[^A-Za-z0-9$&%*+\-/]", "", s or "")[:36]


def header(org, month_start: date, month_end: date) -> str:
    wj_beginn = date(month_start.year, int(org.wj_beginn_monat or 1), 1)
    if wj_beginn > month_start:
        wj_beginn = date(month_start.year - 1, wj_beginn.month, 1)
    fields = [
        _q("EXTF"), "700", "21", _q("Buchungsstapel"), "13",
        datetime.now().strftime("%Y%m%d%H%M%S%f")[:17], "", _q("RE"), _q(""), _q(""),
        str(org.berater_nr or "1001"), str(org.mandant_nr or "1"), wj_beginn.strftime("%Y%m%d"),
        str(org.sachkontenlaenge or 4), month_start.strftime("%Y%m%d"), month_end.strftime("%Y%m%d"),
        _q(f"ZUGklar {month_start:%m/%Y}"), _q(""), "1", "0", "0", _q("EUR"), "", _q(""), "", "",
        _q((org.skr or "SKR03")[-2:]), "", "", _q(""), _q(""),
    ]
    return ";".join(fields)


def booking_rows(org, inv) -> list[list[str]]:
    acc = {**SKR_DEFAULTS.get(org.skr or "SKR03", SKR_DEFAULTS["SKR03"]), **(org.accounts() or {})}
    fields = inv.fields() or {}
    vat = fields.get("vat_breakdown") or [{"rate": "19", "basis": inv.net or "0", "tax": inv.tax or "0"}]
    rows = []
    belegdatum = inv.issue_date.strftime("%d%m") if inv.issue_date else ""
    text_party = (inv.seller_name if inv.direction == "in" else inv.buyer_name) or ""
    for v in vat:
        basis = Decimal(v.get("basis") or "0")
        tax = Decimal(v.get("tax") or "0")
        gross = basis + tax
        if gross == 0:
            continue
        rate = str(Decimal(v.get("rate") or "0").normalize()) if v.get("rate") not in (None, "") else "0"
        if inv.direction == "out":
            konto, sh = acc["debitor"], "S"
            gegen = {"19": acc["erloes_19"], "7": acc["erloes_7"]}.get(rate, acc["erloes_0"])
            bu = ""
        else:
            konto, sh = acc["kreditor"], "H"
            gegen = acc["aufwand"]
            bu = BU_VORSTEUER.get(rate, "")
        if gross < 0:
            gross, sh = -gross, ("H" if sh == "S" else "S")
        rows.append([
            _num(gross), sh, inv.currency or "EUR", "", "", "", konto, gegen, bu, belegdatum,
            _belegfeld(inv.number), "", "", (text_party or "Rechnung")[:60],
        ])
    return rows


def build_zip(org, invoices, month_start: date, month_end: date) -> bytes:
    buf = io.BytesIO()
    label = f"{month_start:%Y-%m}"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        # DATEV Buchungsstapel (Windows-1252)
        lines = [header(org, month_start, month_end), ";".join(COLUMNS)]
        for inv in invoices:
            for r in booking_rows(org, inv):
                lines.append(";".join([r[0], _q(r[1]), _q(r[2]), r[3], r[4], _q(r[5]), r[6], r[7], _q(r[8]),
                                       r[9], _q(r[10]), _q(r[11]), r[12], _q(r[13])]))
        zf.writestr(f"EXTF_Buchungsstapel_{label}.csv",
                    ("\r\n".join(lines) + "\r\n").encode("cp1252", errors="replace"))

        # Readable overview (UTF-8 with BOM for Excel)
        ov = io.StringIO()
        w = csv.writer(ov, delimiter=";")
        w.writerow(["Richtung", "Rechnungsnummer", "Datum", "Lieferant", "Kunde", "Netto", "USt", "Brutto",
                    "Währung", "Status", "Format", "Datei"])
        for inv in invoices:
            fname = belegname(inv)
            w.writerow(["Eingang" if inv.direction == "in" else "Ausgang", inv.number,
                        inv.issue_date.strftime("%d.%m.%Y") if inv.issue_date else "", inv.seller_name,
                        inv.buyer_name, (inv.net or "").replace(".", ","), (inv.tax or "").replace(".", ","),
                        (inv.gross or "").replace(".", ","), inv.currency, inv.status_label, inv.profile, fname])
        zf.writestr(f"Uebersicht_{label}.csv", "﻿" + ov.getvalue())

        for inv in invoices:
            folder = "Eingang" if inv.direction == "in" else "Ausgang"
            zf.writestr(f"Belege/{folder}/{belegname(inv)}", inv.original or inv.xml or b"")

        zf.writestr("LIESMICH.txt", (
            f"ZUGklar Monatsexport {month_start:%m/%Y}\r\n\r\n"
            "EXTF_Buchungsstapel_*.csv: Buchungsvorschläge im DATEV-Format (Buchungsstapel, Version 700).\r\n"
            "Kontenrahmen und Konten bitte mit der Kanzlei abstimmen (Einstellungen in ZUGklar).\r\n"
            "Belege/: Originaldateien (PDF/XML) zum Hochladen in DATEV Unternehmen online.\r\n"
            "Uebersicht_*.csv: Liste aller Rechnungen des Monats zum Öffnen in Excel.\r\n"
        ).encode("utf-8"))
    return buf.getvalue()


def belegname(inv) -> str:
    ext = ".pdf" if (inv.original or b"")[:5] == b"%PDF-" else ".xml"
    base = re.sub(r"[^A-Za-z0-9_\-]+", "_", f"{inv.issue_date or ''}_{inv.number or inv.id}")
    return f"{base}_{inv.id}{ext}"
