"""Validation engine for German e-invoices (E-Rechnung).

Pipeline
--------
1. Detect the container: PDF (hybrid ZUGFeRD / Factur-X) or XML.
2. For PDFs, extract the embedded invoice XML.
3. Detect syntax (UN/CEFACT CII or OASIS UBL 2.1) and the specification
   identifier BT-24 (profile: MINIMUM … EXTENDED, XRechnung).
4. Check the XML schema (XSD).
5. Run the official Schematron rules, compiled to XSLT:
   * ZUGFeRD 2.5.2 / Factur-X 1.09.2 profile rules (shipped in the `factur-x` package)
   * CEN EN 16931 rules 1.3.16 (CII and UBL)
   * KoSIT XRechnung Schematron 2.6.0 (XRechnung 3.0)
6. Map the result to Gültig / Warnung / Fehlerhaft and add plain-German hints.

Severity follows the KoSIT validator configuration (2026-08-31): `fatal`
and `error` reject, `warning` is shown but accepted. KoSIT's custom levels
(BR-CL-21 and BR-CL-23 lowered to warning, CII-SR-465/466 raised to error)
are applied here too.
"""
from __future__ import annotations

import io
import re
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from pathlib import Path

from lxml import etree

RULES_DIR = Path(__file__).resolve().parent.parent.parent / "rules"
FX_DIR = Path(str(resources.files("facturx"))) / "xsd_and_schematron"

NS = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
    "ubl": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
    "ublcn": "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "svrl": "http://purl.oclc.org/dsdl/svrl",
}

# KoSIT custom levels (validator-configuration-xrechnung, scenarios.xml)
CUSTOM_LEVELS = {
    "BR-CL-21": "warning",
    "BR-CL-23": "warning",
    "CII-SR-465": "error",
    "CII-SR-466": "error",
    "UBL-CR-646": "error",
    "CII-SR-475": "information",
    "CII-SR-476": "information",
}

GUELTIG, WARNUNG, FEHLERHAFT = "gueltig", "warnung", "fehlerhaft"
STATUS_LABEL = {GUELTIG: "Gültig", WARNUNG: "Warnung", FEHLERHAFT: "Fehlerhaft"}


@dataclass
class Profile:
    key: str
    label: str
    syntax: str  # "CII" | "UBL"
    is_e_invoice: bool  # counts as E-Rechnung under § 14 UStG (EN 16931 conformant)
    xsd: Path | None
    schematrons: list[Path]


def _fx(level: str) -> tuple[Path, Path]:
    xsd = {
        "minimum": "facturx-minimum/Factur-X_MINIMUM.xsd",
        "basicwl": "facturx-basicwl/Factur-X_BASICWL.xsd",
        "basic": "facturx-basic/Factur-X_BASIC.xsd",
        "en16931": "facturx-en16931/Factur-X_EN16931.xsd",
        "extended": "facturx-extended/Factur-X_EXTENDED.xsd",
    }[level]
    sch = {
        "minimum": "facturx-minimum/Factur-X_1.09_MINIMUM.xsl",
        "basicwl": "facturx-basicwl/FACTUR-X_BASIC-WL.xslt",
        "basic": "facturx-basic/Factur-X_1.09_BASIC.xsl",
        "en16931": "facturx-en16931/FACTUR-X_EN16931.xslt",
        "extended": "facturx-extended/FACTUR-X_EXTENDED.xslt",
    }[level]
    return FX_DIR / xsd, FX_DIR / sch


CII_D16B_XSD = RULES_DIR / "xsd/cii-d16b/data/standard/CrossIndustryInvoice_100pD16B.xsd"
UBL_INVOICE_XSD = FX_DIR / "ubl-2.1/maindoc/UBL-Invoice-2.1.xsd"
UBL_CREDITNOTE_XSD = FX_DIR / "ubl-2.1/maindoc/UBL-CreditNote-2.1.xsd"
CEN_CII = RULES_DIR / "EN16931-CII-validation.xslt"
CEN_UBL = RULES_DIR / "EN16931-UBL-validation.xslt"
XR_CII = RULES_DIR / "XRechnung-CII-validation.xsl"
XR_UBL = RULES_DIR / "XRechnung-UBL-validation.xsl"


def detect_profile(guideline: str, syntax: str, root_tag: str) -> Profile:
    g = (guideline or "").strip()
    gl = g.lower()
    if syntax == "UBL":
        xsd = UBL_CREDITNOTE_XSD if root_tag.endswith("CreditNote") else UBL_INVOICE_XSD
        if "xeinkauf.de:kosit:xrechnung" in gl:
            ext = "extension" in gl
            return Profile("xrechnung", "XRechnung 3.0 (UBL)" + (" Extension" if ext else ""), "UBL", True, xsd,
                           [CEN_UBL, XR_UBL] if not ext else [XR_UBL])
        if "peppol" in gl:
            return Profile("peppol", "Peppol BIS Billing 3.0 (UBL)", "UBL", True, xsd, [CEN_UBL])
        return Profile("en16931-ubl", "EN 16931 (UBL)", "UBL", True, xsd, [CEN_UBL])

    # CII
    if "xeinkauf.de:kosit:xrechnung" in gl:
        ext = "extension" in gl
        return Profile("xrechnung", "XRechnung 3.0 (CII)" + (" Extension" if ext else ""), "CII", True,
                       CII_D16B_XSD, [CEN_CII, XR_CII] if not ext else [XR_CII])
    if gl.endswith(":minimum"):
        xsd, sch = _fx("minimum")
        return Profile("minimum", "ZUGFeRD MINIMUM", "CII", False, xsd, [sch])
    if gl.endswith(":basicwl"):
        xsd, sch = _fx("basicwl")
        return Profile("basicwl", "ZUGFeRD BASIC WL", "CII", False, xsd, [sch])
    if gl.endswith(":basic"):
        xsd, sch = _fx("basic")
        return Profile("basic", "ZUGFeRD BASIC", "CII", True, xsd, [sch])
    if gl.endswith(":extended"):
        xsd, sch = _fx("extended")
        return Profile("extended", "ZUGFeRD EXTENDED", "CII", True, xsd, [sch])
    if gl == "urn:cen.eu:en16931:2017":
        xsd, sch = _fx("en16931")
        return Profile("en16931", "ZUGFeRD EN 16931 (COMFORT)", "CII", True, xsd, [sch])
    return Profile("unknown-cii", f"CII, unbekanntes Profil ({g or 'ohne Kennung'})", "CII", True,
                   CII_D16B_XSD, [CEN_CII])


@dataclass
class Finding:
    level: str  # "error" | "warning" | "info"
    code: str
    message: str
    location: str = ""
    source: str = ""


@dataclass
class ValidationResult:
    status: str
    headline: str
    container: str  # "PDF" | "XML"
    profile: str = ""
    syntax: str = ""
    is_e_invoice: bool = False
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    xml: bytes | None = None
    fields: dict = field(default_factory=dict)

    @property
    def status_label(self) -> str:
        return STATUS_LABEL[self.status]

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "warning"]

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "status_label": self.status_label,
            "headline": self.headline,
            "container": self.container,
            "profile": self.profile,
            "syntax": self.syntax,
            "is_e_invoice": self.is_e_invoice,
            "findings": [f.__dict__ for f in self.findings],
            "notes": self.notes,
            "fields": self.fields,
        }


# --------------------------------------------------------------------------
# Saxon (XSLT 2.0/3.0) runtime. One processor per process, guarded by a lock.
# --------------------------------------------------------------------------
_saxon_lock = threading.Lock()
_saxon = {}


def _executable(path: Path):
    from saxonche import PySaxonProcessor

    with _saxon_lock:
        if "proc" not in _saxon:
            _saxon["proc"] = PySaxonProcessor(license=False)
            _saxon["xslt"] = _saxon["proc"].new_xslt30_processor()
        key = str(path)
        if key not in _saxon:
            _saxon[key] = _saxon["xslt"].compile_stylesheet(stylesheet_file=key)
        return _saxon[key]


def run_schematron(xsl: Path, xml: bytes) -> list[Finding]:
    exe = _executable(xsl)
    with _saxon_lock:
        proc = _saxon["proc"]
        node = proc.parse_xml(xml_text=xml.decode("utf-8-sig"))
        out = exe.transform_to_string(xdm_node=node)
    svrl = etree.fromstring(out.encode("utf-8"))
    findings = []
    for fa in svrl.iter("{%s}failed-assert" % NS["svrl"], "{%s}successful-report" % NS["svrl"]):
        code = fa.get("id") or ""
        flag = (fa.get("flag") or fa.get("role") or "error").lower()
        flag = CUSTOM_LEVELS.get(code, flag)
        level = {"fatal": "error", "error": "error", "warning": "warning", "warn": "warning"}.get(flag, "info")
        text_el = fa.find("{%s}text" % NS["svrl"])
        msg = " ".join((text_el.text or "").split()) if text_el is not None else ""
        findings.append(Finding(level, code, msg, fa.get("location") or "", xsl.stem))
    return findings


@lru_cache(maxsize=16)
def _schema(path: str) -> etree.XMLSchema:
    return etree.XMLSchema(etree.parse(path))


def run_xsd(xsd: Path, doc: etree._ElementTree) -> list[Finding]:
    schema = _schema(str(xsd))
    if schema.validate(doc):
        return []
    out = []
    for e in list(schema.error_log)[:30]:
        out.append(Finding("error", "XSD", e.message, f"Zeile {e.line}", "XML-Schema"))
    return out


# --------------------------------------------------------------------------
# PDF handling
# --------------------------------------------------------------------------
EMBED_NAMES = ("factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml", "zugferd_invoice.xml")


def extract_xml_from_pdf(pdf: bytes) -> tuple[str | None, bytes | None]:
    """Return (attachment name, xml bytes) for the embedded invoice, if any."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf))
    attachments = {}
    try:
        for name, contents in (reader.attachments or {}).items():
            attachments[name] = contents[0] if contents else b""
    except Exception:  # broken name trees are common in generated PDFs
        attachments = {}
    for wanted in EMBED_NAMES:
        for name, data in attachments.items():
            if name.lower() == wanted:
                return name, data
    for name, data in attachments.items():
        if name.lower().endswith(".xml"):
            return name, data
    return None, None


def pdf_notes(pdf: bytes) -> list[str]:
    """Cheap PDF/A-3 hint from the XMP metadata (no full PDF/A validation)."""
    from pypdf import PdfReader

    try:
        meta = PdfReader(io.BytesIO(pdf)).trailer["/Root"].get("/Metadata")
        xmp = meta.get_object().get_data() if meta is not None else b""
    except Exception:  # noqa: BLE001
        xmp = b""
    if b"pdfaid" not in xmp:
        return ["Die PDF-Datei enthält keine PDF/A-Kennung. ZUGFeRD sieht PDF/A-3 als Trägerformat vor."]
    m = re.search(rb"pdfaid:part[^0-9]{0,3}([0-9])", xmp)
    if m and m.group(1) != b"3":
        return [f"Die PDF-Datei ist als PDF/A-{m.group(1).decode()} gekennzeichnet; ZUGFeRD verlangt PDF/A-3."]
    return []


# --------------------------------------------------------------------------
# Main entry point
# --------------------------------------------------------------------------
def looks_like_pdf(data: bytes) -> bool:
    return data[:1024].lstrip().startswith(b"%PDF") or b"%PDF-" in data[:1024]


def validate(data: bytes, filename: str = "") -> ValidationResult:
    from .extract import extract_fields

    if not data:
        return ValidationResult(FEHLERHAFT, "Die Datei ist leer.", "?")

    container = "PDF" if looks_like_pdf(data) else "XML"
    notes: list[str] = []
    xml = data
    if container == "PDF":
        try:
            att_name, xml = extract_xml_from_pdf(data)
        except Exception as exc:  # noqa: BLE001
            return ValidationResult(FEHLERHAFT, "Die PDF-Datei konnte nicht gelesen werden.", "PDF",
                                    findings=[Finding("error", "PDF", str(exc))])
        if not xml:
            return ValidationResult(
                FEHLERHAFT,
                "Das ist ein reines PDF ohne eingebettete Rechnungsdaten – keine E-Rechnung.",
                "PDF",
                notes=[
                    "Seit 1. Januar 2025 müssen Unternehmen E-Rechnungen empfangen können. Ein reines PDF gilt "
                    "umsatzsteuerlich als „sonstige Rechnung“.",
                    "Übergangsregeln für den Versand: Bis 31.12.2026 sind Papier- und PDF-Rechnungen noch zulässig "
                    "(PDF mit Zustimmung des Empfängers). 2027 gilt das nur noch für Unternehmen mit höchstens "
                    "800.000 € Vorjahresumsatz. Ab 1.1.2028 ist die E-Rechnung im inländischen B2B-Verkehr Pflicht.",
                    "Mit dem ZUGklar-Konverter wird aus diesem PDF eine ZUGFeRD-Rechnung.",
                ],
            )
        notes.append(f"Eingebettete Rechnungsdaten gefunden: {att_name}")
        notes += pdf_notes(data)

    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
        doc = etree.parse(io.BytesIO(xml), parser)
    except etree.XMLSyntaxError as exc:
        return ValidationResult(FEHLERHAFT, "Die XML-Datei ist nicht wohlgeformt.", container,
                                findings=[Finding("error", "XML", str(exc))], notes=notes)

    root = doc.getroot()
    tag = etree.QName(root)
    if tag.namespace == NS["rsm"] and tag.localname == "CrossIndustryInvoice":
        syntax = "CII"
        guideline = root.findtext(
            "rsm:ExchangedDocumentContext/ram:GuidelineSpecifiedDocumentContextParameter/ram:ID", namespaces=NS)
    elif tag.namespace in (NS["ubl"], NS["ublcn"]):
        syntax = "UBL"
        guideline = root.findtext("cbc:CustomizationID", namespaces=NS)
    else:
        return ValidationResult(
            FEHLERHAFT, "Das XML ist keine bekannte Rechnungs-Syntax (erwartet: UN/CEFACT CII oder UBL 2.1).",
            container, notes=notes, findings=[Finding("error", "SYNTAX", f"Wurzelelement: {tag.text}")])

    profile = detect_profile(guideline or "", syntax, tag.localname)
    findings: list[Finding] = []
    if profile.xsd is not None:
        findings += run_xsd(profile.xsd, doc)
    if not any(f.code == "XSD" for f in findings):
        for sch in profile.schematrons:
            findings += run_schematron(sch, xml)

    try:
        fields = extract_fields(doc)
    except Exception:  # noqa: BLE001
        fields = {}

    errors = [f for f in findings if f.level == "error"]
    warnings = [f for f in findings if f.level == "warning"]

    if not profile.is_e_invoice:
        status = FEHLERHAFT
        headline = (f"{profile.label} erfüllt nicht die europäische Norm EN 16931 und gilt daher nicht als "
                    "E-Rechnung im Sinne von § 14 UStG.")
        notes.append("Die Finanzverwaltung behandelt ZUGFeRD MINIMUM und BASIC WL als „sonstige Rechnung“. "
                     "Für eine E-Rechnung ist mindestens das Profil BASIC nötig, empfohlen ist EN 16931 (COMFORT).")
    elif errors:
        status = FEHLERHAFT
        headline = f"{len(errors)} Fehler gefunden – die Rechnung entspricht nicht den Regeln für {profile.label}."
        notes.append("Hinweis: Laut BMF-Schreiben vom 15.10.2026 macht ein technischer Regelverstoß die Rechnung "
                     "nicht automatisch umsatzsteuerlich ungültig. Entscheidend sind die Pflichtangaben nach §§ 14, "
                     "14a UStG. Lassen Sie fehlerhafte Rechnungen trotzdem korrigieren, damit sie automatisch "
                     "verarbeitet werden können.")
    elif warnings:
        status = WARNUNG
        headline = f"Gültige E-Rechnung ({profile.label}) mit {len(warnings)} Hinweis(en)."
    else:
        status = GUELTIG
        headline = f"Gültige E-Rechnung ({profile.label})."

    return ValidationResult(status, headline, container, profile.label, syntax, profile.is_e_invoice,
                            findings, notes, xml, fields)
