import io
import zipfile

from .conftest import FIX


def test_public_validator(client):
    assert client.get("/").status_code == 200
    assert client.get("/prüfen").status_code == 200
    r = client.post("/pruefen", files={"datei": ("r.xml", (FIX / "xrechnung_cii.xml").read_bytes(), "text/xml")})
    assert r.status_code == 200 and "Gültig" in r.text
    j = client.post("/api/v1/pruefen", files={"datei": ("r.xml", b"<x/>", "text/xml")}).json()
    assert j["status"] == "fehlerhaft"


def test_workspace_flow(client, plain_pdf):
    assert client.get("/app", follow_redirects=False).status_code == 303
    r = client.post("/registrieren", data={"firma": "Muster GmbH", "name": "Anna", "email": "anna@example.de",
                                           "passwort": "geheim123"})
    assert r.status_code == 200 and "Posteingang" in r.text

    # upload an incoming XRechnung
    r = client.post("/app/hochladen", data={"richtung": "in"},
                    files=[("dateien", ("x.xml", (FIX / "xrechnung_cii.xml").read_bytes(), "text/xml"))])
    assert "Gültig" in r.text

    # converter: plain PDF -> prefilled form -> ZUGFeRD
    r = client.post("/app/konverter", files={"datei": ("rechnung.pdf", plain_pdf, "application/pdf")},
                    follow_redirects=False)
    url = r.headers["location"]
    page = client.get(url).text
    assert "RE-2026-042" in page and "DE123456789" in page
    form = {
        "aktion": "erstellen", "number": "RE-2026-042", "type_code": "380", "issue_date": "2026-12-10",
        "delivery_date": "2026-12-05", "currency": "EUR", "payment_terms": "Zahlbar innerhalb von 14 Tagen",
        "seller_name": "Muster GmbH", "seller_street": "Hauptstr. 1", "seller_zip": "60311",
        "seller_city": "Frankfurt am Main", "seller_country": "DE", "seller_vat_id": "DE123456789",
        "buyer_name": "Kunde AG", "buyer_street": "Bahnhofstr. 5", "buyer_zip": "10115", "buyer_city": "Berlin",
        "buyer_country": "DE", "line_name": "Beratung", "line_quantity": "3", "line_unit": "HUR",
        "line_price": "120,00", "line_vat_category": "S", "line_vat_rate": "19", "iban": "DE02120300000000202051",
    }
    r = client.post(url, data=form)
    assert r.status_code == 200 and "Gültig" in r.text, r.text[:2000]
    inv_id = url.rsplit("/", 1)[1]
    pdf = client.get(f"/app/rechnung/{inv_id}/datei?download=1")
    assert pdf.content[:5] == b"%PDF-"

    # DATEV export for December 2026
    assert "Monatsexport herunterladen" in client.get("/app/datev?jahr=2026").text
    z = client.get("/app/datev/2026/12.zip")
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert any(n.startswith("EXTF_Buchungsstapel") for n in names)
    assert any(n.startswith("Belege/Ausgang/") for n in names)
    csv = zipfile.ZipFile(io.BytesIO(z.content)).read("EXTF_Buchungsstapel_2026-12.csv").decode("cp1252")
    assert csv.startswith('"EXTF";700;21;"Buchungsstapel"')
    assert "428,40" in csv

    assert client.get("/app/einstellungen").status_code == 200
