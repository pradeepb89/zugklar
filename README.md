# ZUGklar

E-Rechnung für kleine Büros: prüfen, erstellen, an den Steuerberater geben. Läuft komplett im Browser.

## Funktionen (Stand: erster Ausbau)

| Bereich | Pfad | Status |
|---|---|---|
| Landingpage | `/` | fertig |
| Kostenlose Prüfung ohne Anmeldung (PDF/XML, Drag & Drop) | `/prüfen` (auch `/pruefen`) | fertig |
| Prüf-API (JSON) | `POST /api/v1/pruefen` | fertig, ohne Rate-Limit |
| Posteingang mit Gültig / Warnung / Fehlerhaft | `/app` | fertig |
| Split-Screen-Konverter PDF → ZUGFeRD (EN 16931) | `/app/konverter` | fertig |
| DATEV-Monatsexport (.zip mit Belegen + EXTF-Buchungsstapel) | `/app/datev` | fertig, Import mit Kanzlei testen |
| E-Mail-Postfach `rechnungen@<firma>.<domain>` | – | geplant |
| REST-API / Webhook PDF → ZUGFeRD | – | Phase 2 |

## Prüfregeln

* **XRechnung 3.0**: KoSIT XRechnung-Schematron 2.6.0 (Release 2026-08-31) + CEN EN 16931 Schematron 1.3.16,
  Schweregrade wie in der KoSIT-Validator-Konfiguration (2026-08-31).
* **ZUGFeRD 2.5.2 / Factur-X 1.09.2**: XSD + Schematron je Profil aus dem Paket `factur-x` (Akretion).
* **UBL 2.1 / Peppol BIS**: OASIS-XSD + CEN EN 16931 UBL-Schematron.
* MINIMUM und BASIC WL werden als „keine E-Rechnung im Sinne von § 14 UStG“ markiert.

Die kompilierten XSLT-Dateien liegen in `rules/`. Neu bauen (z. B. nach einem KoSIT-Release):

```bash
# Quellen: ConnectingEurope/eInvoicing-EN16931 (Tag validation-1.3.16), itplr-kosit/xrechnung-schematron,
# SchXslt 1.10.1 (Maven Central: name.dmaus.schxslt:schxslt) entpackt nach <src>/schxslt
python scripts/build_rules.py <src>
```

## Lokal starten

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload       # http://localhost:8000
pytest -q
```

Ohne `DATABASE_URL` wird SQLite unter `data/` verwendet.

## Deployment (Vercel)

* `api/index.py` stellt die FastAPI-App bereit (Vercel-Framework „FastAPI“), Region `fra1` (Frankfurt).
* Umgebungsvariablen:
  * `SECRET_KEY` – Pflicht, langer Zufallswert (Sitzungs-Cookies).
  * `DATABASE_URL` – Postgres (z. B. Neon aus dem Vercel Marketplace). Ohne diese Variable läuft die App im
    Testbetrieb mit SQLite in `/tmp`; Daten gehen dann verloren.
  * `APP_DOMAIN` – z. B. `zugklar.de` (für die E-Mail-Adressen), `PRODUCT_NAME` – Produktname.

## Hinweise

* Keine Steuerberatung. Rechtsstand: BMF-Schreiben vom 15.10.2025 und 15.10.2026, Fristen laut IHK.
* Der Konverter bettet die XML-Daten in das Original-PDF ein und setzt PDF/A-3-Metadaten. Eine vollständige
  PDF/A-3-Konvertierung (Schriften, Farbprofile) ist noch nicht enthalten.
