import io
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATABASE_URL", "sqlite:///" + str(ROOT / "data" / "test.db"))
os.environ.setdefault("SECRET_KEY", "test")
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def plain_pdf() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for line in ["Muster GmbH", "Hauptstr. 1", "60311 Frankfurt am Main", "", "Kunde AG", "Bahnhofstr. 5",
                 "10115 Berlin", "", "Rechnungsnummer: RE-2026-042", "Rechnungsdatum: 10.12.2026",
                 "Lieferdatum: 05.12.2026", "Beratung 3 Std. a 120,00 EUR", "Nettobetrag 360,00 EUR",
                 "19 % USt 68,40 EUR", "Gesamtbetrag 428,40 EUR", "Zahlbar innerhalb von 14 Tagen ohne Abzug",
                 "USt-IdNr. DE123456789", "IBAN DE02 1203 0000 0000 2020 51", "rechnung@muster.de"]:
        c.drawString(72, y, line)
        y -= 18
    c.save()
    return buf.getvalue()


@pytest.fixture(scope="session")
def client():
    db = ROOT / "data" / "test.db"
    db.parent.mkdir(exist_ok=True)
    if db.exists():
        db.unlink()
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c
