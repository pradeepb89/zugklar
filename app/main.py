from __future__ import annotations

import calendar
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from starlette.middleware.sessions import SessionMiddleware

from .config import settings
from .db import Invoice, Organization, SessionLocal, User, get_db, init_db
from .services import datev
from .services.extract import parse_iso, pflichtangaben
from .services.hints import hint_for
from .services.pdftext import guess_fields, pdf_text
from .services.validator import looks_like_pdf, validate
from .services.zugferd import UNITS, VAT_CATEGORIES, build_cii_xml, compute, make_zugferd_pdf

BASE = Path(__file__).resolve().parent
app = FastAPI(title=settings.product_name, docs_url=None, redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax",
                   https_only=settings.https_only, max_age=60 * 60 * 24 * 14)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
templates = Jinja2Templates(directory=BASE / "templates")

MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
          "November", "Dezember"]


def eur(v) -> str:
    if v in (None, ""):
        return "–"
    try:
        s = f"{float(v):,.2f}"
    except (TypeError, ValueError):
        return str(v)
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def de_date(v) -> str:
    if not v:
        return "–"
    if isinstance(v, str):
        v = parse_iso(v) or v
    return v.strftime("%d.%m.%Y") if hasattr(v, "strftime") else str(v)


templates.env.filters["eur"] = eur
templates.env.filters["de_date"] = de_date
templates.env.globals.update(settings=settings, hint_for=hint_for, units=UNITS, vat_categories=VAT_CATEGORIES,
                             months=MONTHS)


# ---------------------------------------------------------------- auth ----
def hash_pw(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1)
    return f"scrypt${salt.hex()}${h.hex()}"


def check_pw(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1)
        return hmac.compare_digest(calc.hex(), h)
    except ValueError:
        return False


class LoginRequired(Exception):
    pass


@app.exception_handler(LoginRequired)
async def _login_required(request: Request, exc: LoginRequired):
    return RedirectResponse(f"/anmelden?weiter={quote(request.url.path)}", status_code=303)


def current_user(request: Request, db=Depends(get_db)) -> User:
    uid = request.session.get("uid")
    user = db.get(User, uid) if uid else None
    if not user:
        raise LoginRequired()
    request.state.user = user
    request.state.org = db.get(Organization, user.org_id)
    return user


def render(request: Request, name: str, **ctx):
    ctx.setdefault("user", getattr(request.state, "user", None))
    ctx.setdefault("org", getattr(request.state, "org", None))
    flash = request.session.pop("flash", None)
    return templates.TemplateResponse(request, name, {"flash": flash, **ctx})


def flash(request: Request, msg: str, kind: str = "ok"):
    request.session["flash"] = {"msg": msg, "kind": kind}


async def read_upload(file: UploadFile) -> bytes:
    data = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"Die Datei ist größer als {settings.max_upload_mb} MB.")
    return data


# ------------------------------------------------------------- public ----
@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    return render(request, "landing.html")


@app.get("/pruefen", response_class=HTMLResponse)
@app.get("/prüfen", response_class=HTMLResponse, include_in_schema=False)
def pruefen_form(request: Request):
    return render(request, "pruefen.html", result=None)


@app.post("/pruefen", response_class=HTMLResponse)
@app.post("/prüfen", response_class=HTMLResponse, include_in_schema=False)
async def pruefen(request: Request, datei: UploadFile = File(...)):
    data = await read_upload(datei)
    result = validate(data, datei.filename or "")
    fields = result.fields or {}
    return render(request, "pruefen.html", result=result, fields=fields, filename=datei.filename,
                  pflicht=pflichtangaben(fields) if fields else [])


@app.post("/api/v1/pruefen")
async def api_pruefen(datei: UploadFile = File(...)):
    data = await read_upload(datei)
    return JSONResponse(validate(data, datei.filename or "").to_dict())


@app.get("/healthz")
def healthz(deep: int = 0):
    if not deep:
        return {"ok": True}
    # Self-test: build a ZUGFeRD XML and run it through XSD + Schematron.
    sample = {"number": "TEST-1", "issue_date": "2026-01-15", "delivery_date": "2026-01-15",
              "payment_terms": "Zahlbar sofort",
              "seller": {"name": "Test GmbH", "street": "Teststr. 1", "zip": "10115", "city": "Berlin",
                         "vat_id": "DE123456789"},
              "buyer": {"name": "Kunde AG", "street": "Weg 2", "zip": "80331", "city": "München"},
              "lines": [{"name": "Test", "quantity": "1", "price": "100", "vat_rate": "19"}]}
    r = validate(build_cii_xml(sample))
    return {"ok": r.status == "gueltig", "status": r.status, "profile": r.profile,
            "findings": [f.code for f in r.findings]}


# ------------------------------------------------------- registration ----
def _slug(name: str, db) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
                  .replace("ß", "ss")).strip("-")[:40] or "firma"
    slug, i = base, 1
    while db.scalar(select(Organization).where(Organization.slug == slug)):
        i += 1
        slug = f"{base}-{i}"
    return slug


@app.get("/registrieren", response_class=HTMLResponse)
def register_form(request: Request):
    return render(request, "auth.html", mode="registrieren")


@app.post("/registrieren")
def register(request: Request, firma: str = Form(...), name: str = Form(""), email: str = Form(...),
             passwort: str = Form(...), db=Depends(get_db)):
    email = email.strip().lower()
    if len(passwort) < 8:
        return render(request, "auth.html", mode="registrieren", error="Das Passwort braucht mindestens 8 Zeichen.",
                      form={"firma": firma, "name": name, "email": email})
    org = Organization(name=firma.strip(), slug=_slug(firma, db))
    db.add(org)
    db.flush()
    db.add(User(org_id=org.id, email=email, name=name.strip(), password_hash=hash_pw(passwort)))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render(request, "auth.html", mode="registrieren", error="Diese E-Mail-Adresse ist bereits registriert.",
                      form={"firma": firma, "name": name, "email": email})
    user = db.scalar(select(User).where(User.email == email))
    request.session["uid"] = user.id
    flash(request, f"Willkommen bei {settings.product_name}!")
    return RedirectResponse("/app", status_code=303)


@app.get("/anmelden", response_class=HTMLResponse)
def login_form(request: Request, weiter: str = "/app"):
    return render(request, "auth.html", mode="anmelden", weiter=weiter)


@app.post("/anmelden")
def login(request: Request, email: str = Form(...), passwort: str = Form(...), weiter: str = Form("/app"),
          db=Depends(get_db)):
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if not user or not check_pw(passwort, user.password_hash):
        return render(request, "auth.html", mode="anmelden", error="E-Mail oder Passwort ist falsch.",
                      weiter=weiter, form={"email": email})
    request.session["uid"] = user.id
    target = weiter if weiter.startswith("/") and not weiter.startswith("//") else "/app"
    return RedirectResponse(target, status_code=303)


@app.get("/abmelden")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)


# ------------------------------------------------------------ workspace ----
def _apply_result(inv: Invoice, result):
    f = result.fields or {}
    inv.status = result.status
    inv.profile = result.profile
    inv.xml = result.xml
    inv.number = (f.get("number") or "")[:120]
    inv.issue_date = parse_iso(f.get("issue_date") or "")
    inv.seller_name = ((f.get("seller") or {}).get("name") or "")[:300]
    inv.buyer_name = ((f.get("buyer") or {}).get("name") or "")[:300]
    inv.net = f.get("net_total") or ""
    inv.tax = f.get("tax_total") or ""
    inv.gross = f.get("gross_total") or ""
    inv.currency = (f.get("currency") or "EUR")[:3]
    inv.report_json = json.dumps(result.to_dict(), ensure_ascii=False, default=str)


def _own_invoice(db, user: User, inv_id: int) -> Invoice:
    inv = db.get(Invoice, inv_id)
    if not inv or inv.org_id != user.org_id:
        raise HTTPException(404, "Rechnung nicht gefunden")
    return inv


@app.get("/app", response_class=HTMLResponse)
def inbox(request: Request, richtung: str = "", status: str = "", user: User = Depends(current_user),
          db=Depends(get_db)):
    q = select(Invoice).where(Invoice.org_id == user.org_id)
    if richtung in ("in", "out"):
        q = q.where(Invoice.direction == richtung)
    if status in ("gueltig", "warnung", "fehlerhaft", "entwurf"):
        q = q.where(Invoice.status == status)
    invoices = db.scalars(q.order_by(Invoice.created_at.desc()).limit(200)).all()
    counts = dict(db.execute(select(Invoice.status, func.count()).where(Invoice.org_id == user.org_id)
                             .group_by(Invoice.status)).all())
    return render(request, "inbox.html", invoices=invoices, counts=counts, richtung=richtung, status=status)


@app.post("/app/hochladen")
async def upload(request: Request, dateien: list[UploadFile] = File(...), richtung: str = Form("in"),
                 user: User = Depends(current_user), db=Depends(get_db)):
    n = 0
    for f in dateien:
        data = await read_upload(f)
        if not data:
            continue
        inv = Invoice(org_id=user.org_id, direction="out" if richtung == "out" else "in", source="upload",
                      filename=(f.filename or "")[:300], original=data)
        _apply_result(inv, validate(data, f.filename or ""))
        db.add(inv)
        n += 1
    db.commit()
    flash(request, f"{n} Rechnung(en) geprüft und gespeichert.")
    return RedirectResponse("/app", status_code=303)


@app.get("/app/rechnung/{inv_id}", response_class=HTMLResponse)
def invoice_detail(request: Request, inv_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    inv = _own_invoice(db, user, inv_id)
    if inv.status == "entwurf":
        return RedirectResponse(f"/app/konverter/{inv.id}", status_code=303)
    rep = inv.report()
    fields = rep.get("fields") or {}
    return render(request, "detail.html", inv=inv, rep=rep, fields=fields,
                  pflicht=pflichtangaben(fields) if fields else [])


@app.get("/app/rechnung/{inv_id}/datei")
def invoice_file(inv_id: int, download: int = 0, user: User = Depends(current_user), db=Depends(get_db)):
    inv = _own_invoice(db, user, inv_id)
    data = inv.original or inv.xml or b""
    is_pdf = looks_like_pdf(data)
    name = datev.belegname(inv)
    disp = "attachment" if download else "inline"
    return Response(data, media_type="application/pdf" if is_pdf else "application/xml",
                    headers={"Content-Disposition": f'{disp}; filename="{name}"',
                             "X-Content-Type-Options": "nosniff"})


@app.get("/app/rechnung/{inv_id}/xml")
def invoice_xml(inv_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    inv = _own_invoice(db, user, inv_id)
    if not inv.xml:
        raise HTTPException(404, "Keine XML-Daten vorhanden")
    return Response(inv.xml, media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{inv.number or inv.id}.xml"'})


@app.post("/app/rechnung/{inv_id}/loeschen")
def invoice_delete(request: Request, inv_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    inv = _own_invoice(db, user, inv_id)
    db.delete(inv)
    db.commit()
    flash(request, "Rechnung gelöscht.")
    return RedirectResponse("/app", status_code=303)


# ------------------------------------------------------------ converter ----
@app.get("/app/konverter", response_class=HTMLResponse)
def converter_start(request: Request, user: User = Depends(current_user), db=Depends(get_db)):
    drafts = db.scalars(select(Invoice).where(Invoice.org_id == user.org_id, Invoice.status == "entwurf")
                        .order_by(Invoice.created_at.desc()).limit(20)).all()
    return render(request, "konverter_start.html", drafts=drafts)


@app.post("/app/konverter")
async def converter_upload(request: Request, datei: UploadFile = File(...), user: User = Depends(current_user),
                           db=Depends(get_db)):
    data = await read_upload(datei)
    if not looks_like_pdf(data):
        flash(request, "Bitte eine PDF-Datei hochladen (aus Word, Excel oder Ihrer Software).", "error")
        return RedirectResponse("/app/konverter", status_code=303)
    try:
        guess = guess_fields(pdf_text(data))
    except Exception:  # noqa: BLE001
        guess = {"seller": {}, "buyer": {}, "lines": [{"name": "", "quantity": "1", "unit": "C62", "price": "",
                                                       "vat_rate": "19", "vat_category": "S"}]}
    org = request.state.org
    seller = {**org.seller_profile(), **{k: v for k, v in guess.get("seller", {}).items() if v}}
    if not seller.get("name"):
        seller["name"] = org.name
    guess["seller"] = seller
    guess.setdefault("issue_date", date.today().isoformat())
    inv = Invoice(org_id=user.org_id, direction="out", source="konverter", filename=(datei.filename or "")[:300],
                  original=data, status="entwurf", draft_json=json.dumps(guess, ensure_ascii=False))
    db.add(inv)
    db.commit()
    return RedirectResponse(f"/app/konverter/{inv.id}", status_code=303)


def _form_to_data(form) -> dict:
    g = lambda k: (form.get(k) or "").strip()  # noqa: E731
    data = {k: g(k) for k in ("number", "issue_date", "delivery_date", "due_date", "payment_terms", "iban", "bic",
                              "buyer_reference", "order_reference", "note", "currency", "type_code",
                              "exemption_reason", "period_start", "period_end")}
    for who in ("seller", "buyer"):
        data[who] = {k: g(f"{who}_{k}") for k in ("name", "street", "zip", "city", "country", "vat_id",
                                                   "tax_number", "email", "contact", "phone")}
    lines = []
    for name, qty, unit, price, rate, cat in zip(form.getlist("line_name"), form.getlist("line_quantity"),
                                                 form.getlist("line_unit"), form.getlist("line_price"),
                                                 form.getlist("line_vat_rate"), form.getlist("line_vat_category")):
        if name.strip():
            lines.append({"name": name.strip(), "quantity": qty, "unit": unit, "price": price, "vat_rate": rate,
                          "vat_category": cat})
    data["lines"] = lines
    return data


REQUIRED = [("number", "Rechnungsnummer"), ("issue_date", "Rechnungsdatum")]


def _missing(data: dict) -> list[str]:
    miss = [label for key, label in REQUIRED if not data.get(key)]
    s, b = data["seller"], data["buyer"]
    for p, who in ((s, "Verkäufer"), (b, "Käufer")):
        for key, label in (("name", "Name"), ("street", "Straße"), ("zip", "PLZ"), ("city", "Ort")):
            if not p.get(key):
                miss.append(f"{label} ({who})")
    if not (s.get("vat_id") or s.get("tax_number")):
        miss.append("USt-IdNr. oder Steuernummer (Verkäufer)")
    if not (data.get("delivery_date") or data.get("period_start")):
        miss.append("Liefer-/Leistungsdatum")
    if not data["lines"]:
        miss.append("mindestens eine Position")
    if not (data.get("due_date") or data.get("payment_terms")):
        miss.append("Fälligkeitsdatum oder Zahlungsbedingung")
    return miss


@app.get("/app/konverter/{inv_id}", response_class=HTMLResponse)
def converter_edit(request: Request, inv_id: int, user: User = Depends(current_user), db=Depends(get_db)):
    inv = _own_invoice(db, user, inv_id)
    data = inv.draft()
    try:
        calc = compute(data)
    except ValueError:
        calc = None
    return render(request, "konverter.html", inv=inv, d=data, calc=calc, errors=[])


@app.post("/app/konverter/{inv_id}", response_class=HTMLResponse)
async def converter_generate(request: Request, inv_id: int, user: User = Depends(current_user),
                             db=Depends(get_db)):
    inv = _own_invoice(db, user, inv_id)
    form = await request.form()
    data = _form_to_data(form)
    inv.draft_json = json.dumps(data, ensure_ascii=False)
    action = form.get("aktion", "erstellen")
    errors: list[str] = []
    calc = None
    try:
        calc = compute(data)
    except ValueError as exc:
        errors.append(str(exc))
    if action == "erstellen" and not errors:
        miss = _missing(data)
        if miss:
            errors.append("Bitte ergänzen: " + ", ".join(miss) + ".")
    if action != "erstellen" or errors:
        db.commit()
        return render(request, "konverter.html", inv=inv, d=data, calc=calc, errors=errors,
                      saved=action != "erstellen")
    try:
        xml = build_cii_xml(data)
        pdf = make_zugferd_pdf(inv.original, xml, title=f"Rechnung {data['number']}")
    except Exception as exc:  # noqa: BLE001
        db.commit()
        return render(request, "konverter.html", inv=inv, d=data, calc=calc,
                      errors=[f"ZUGFeRD konnte nicht erstellt werden: {exc}"])
    # remember seller details for the next invoice
    org = request.state.org
    org.profile_json = json.dumps({k: v for k, v in data["seller"].items() if v}, ensure_ascii=False)
    inv.original = pdf
    inv.filename = f"ZUGFeRD_{data['number']}.pdf"
    _apply_result(inv, validate(pdf, inv.filename))
    db.commit()
    flash(request, "ZUGFeRD-Rechnung erstellt und geprüft." if inv.status != "fehlerhaft"
          else "ZUGFeRD erstellt, aber die Prüfung hat Fehler gefunden. Bitte Details ansehen.",
          "ok" if inv.status != "fehlerhaft" else "error")
    return RedirectResponse(f"/app/rechnung/{inv.id}", status_code=303)


# ---------------------------------------------------------------- DATEV ----
def _month_bounds(y: int, m: int) -> tuple[date, date]:
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def _export_invoices(db, org_id: int, start: date, end: date):
    return db.scalars(select(Invoice).where(Invoice.org_id == org_id, Invoice.status != "entwurf",
                                            Invoice.issue_date >= start, Invoice.issue_date <= end)
                      .order_by(Invoice.issue_date)).all()


@app.get("/app/datev", response_class=HTMLResponse)
def datev_view(request: Request, jahr: int | None = None, user: User = Depends(current_user), db=Depends(get_db)):
    today = date.today()
    jahr = jahr or today.year
    rows = []
    for m in range(1, 13):
        start, end = _month_bounds(jahr, m)
        if start > today:
            break
        invs = _export_invoices(db, user.org_id, start, end)
        rows.append({
            "month": m, "label": f"{MONTHS[m - 1]} {jahr}",
            "count_in": sum(1 for i in invs if i.direction == "in"),
            "count_out": sum(1 for i in invs if i.direction == "out"),
            "errors": sum(1 for i in invs if i.status == "fehlerhaft"),
            "gross_in": sum(float(i.gross or 0) for i in invs if i.direction == "in"),
            "gross_out": sum(float(i.gross or 0) for i in invs if i.direction == "out"),
        })
    no_date = db.scalar(select(func.count()).select_from(Invoice).where(
        Invoice.org_id == user.org_id, Invoice.issue_date.is_(None), Invoice.status != "entwurf"))
    return render(request, "datev.html", rows=list(reversed(rows)), jahr=jahr, no_date=no_date)


@app.get("/app/datev/{jahr}/{monat}.zip")
def datev_download(request: Request, jahr: int, monat: int, user: User = Depends(current_user),
                   db=Depends(get_db)):
    if not 1 <= monat <= 12:
        raise HTTPException(404)
    start, end = _month_bounds(jahr, monat)
    invs = _export_invoices(db, user.org_id, start, end)
    data = datev.build_zip(request.state.org, invs, start, end)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="ZUGklar_Export_{jahr}-{monat:02d}.zip"'})


# ------------------------------------------------------------- settings ----
@app.get("/app/einstellungen", response_class=HTMLResponse)
def settings_view(request: Request, user: User = Depends(current_user)):
    org = request.state.org
    acc = {**datev.SKR_DEFAULTS.get(org.skr, datev.SKR_DEFAULTS["SKR03"]), **org.accounts()}
    return render(request, "einstellungen.html", acc=acc, seller=org.seller_profile())


@app.post("/app/einstellungen")
async def settings_save(request: Request, user: User = Depends(current_user), db=Depends(get_db)):
    form = await request.form()
    org = db.get(Organization, user.org_id)
    org.name = (form.get("firma") or org.name).strip()
    org.berater_nr = re.sub(r"\D", "", form.get("berater_nr") or "")[:7]
    org.mandant_nr = re.sub(r"\D", "", form.get("mandant_nr") or "")[:5]
    org.skr = form.get("skr") if form.get("skr") in datev.SKR_DEFAULTS else "SKR03"
    org.wj_beginn_monat = int(form.get("wj_beginn_monat") or 1)
    org.sachkontenlaenge = int(form.get("sachkontenlaenge") or 4)
    defaults = datev.SKR_DEFAULTS[org.skr]
    org.accounts_json = json.dumps({k: re.sub(r"\D", "", form.get(f"konto_{k}") or "")
                                    for k in defaults if (form.get(f"konto_{k}") or "") != defaults[k]})
    seller = {k: (form.get(f"seller_{k}") or "").strip() for k in
              ("name", "street", "zip", "city", "country", "vat_id", "tax_number", "email", "contact", "phone")}
    org.profile_json = json.dumps({k: v for k, v in seller.items() if v}, ensure_ascii=False)
    db.commit()
    flash(request, "Einstellungen gespeichert.")
    return RedirectResponse("/app/einstellungen", status_code=303)


@app.exception_handler(413)
async def _too_large(request: Request, exc):
    return HTMLResponse(f"<p>Die Datei ist zu groß (maximal {settings.max_upload_mb} MB).</p>", status_code=413)


if os.environ.get("ZUGKLAR_INIT_DB", "1") == "1":
    init_db()
