"""Plain-German explanations for the rules office staff hit most often.

The official rule texts (CEN EN 16931) are English and technical; these
short hints say what to fix. Unknown rules fall back to the official text.
"""

HINTS = {
    "BR-01": "Die Spezifikationskennung (Profil) fehlt.",
    "BR-02": "Die Rechnungsnummer fehlt.",
    "BR-03": "Das Rechnungsdatum fehlt.",
    "BR-04": "Die Rechnungsart (z. B. 380 = Rechnung) fehlt.",
    "BR-05": "Die Währung fehlt.",
    "BR-06": "Der Name des Verkäufers fehlt.",
    "BR-07": "Der Name des Käufers fehlt.",
    "BR-08": "Die Anschrift des Verkäufers fehlt.",
    "BR-09": "Das Land in der Anschrift des Verkäufers fehlt.",
    "BR-10": "Die Anschrift des Käufers fehlt.",
    "BR-11": "Das Land in der Anschrift des Käufers fehlt.",
    "BR-16": "Die Rechnung hat keine Positionen.",
    "BR-CO-09": "Die USt-IdNr. muss mit einem Ländercode beginnen (z. B. DE123456789).",
    "BR-CO-10": "Die Summe der Positionen stimmt nicht mit dem Gesamtbetrag der Positionen überein.",
    "BR-CO-13": "Der Nettobetrag stimmt nicht: Summe Positionen − Nachlässe + Zuschläge.",
    "BR-CO-14": "Die Umsatzsteuer-Summe stimmt nicht mit der Summe der Steueraufschlüsselung überein.",
    "BR-CO-15": "Bruttobetrag ≠ Nettobetrag + Umsatzsteuer. Bitte Summen prüfen.",
    "BR-CO-16": "Zahlbetrag ≠ Bruttobetrag − bereits gezahlt + Rundung.",
    "BR-CO-25": "Bei offenem Zahlbetrag muss ein Fälligkeitsdatum oder eine Zahlungsbedingung angegeben sein.",
    "BR-CO-26": "Für den Verkäufer fehlt eine Kennung (USt-IdNr., Steuernummer oder Registernummer).",
    "BR-S-02": "Bei Umsatzsteuer zum Regelsatz braucht der Verkäufer eine USt-IdNr. oder Steuernummer.",
    "BR-S-08": "Die Bemessungsgrundlage zum Steuersatz passt nicht zur Summe der Positionen mit diesem Satz.",
    "BR-S-09": "Der Steuerbetrag passt nicht: Bemessungsgrundlage × Steuersatz.",
    "BR-AE-02": "Bei Reverse Charge (§ 13b UStG) müssen USt-IdNr. von Verkäufer und Käufer angegeben sein.",
    "BR-AE-10": "Bei Reverse Charge muss ein Befreiungsgrund angegeben werden.",
    "BR-E-10": "Bei steuerfreien Leistungen muss ein Befreiungsgrund angegeben werden.",
    "BR-49": "Die Zahlungsart fehlt.",
    "BR-50": "Bei Überweisung muss die IBAN angegeben sein.",
    "BR-61": "Bei Überweisung muss die IBAN angegeben sein.",
    "BR-DE-1": "XRechnung: Zahlungsanweisungen (Zahlungsart, ggf. IBAN) müssen enthalten sein.",
    "BR-DE-2": "XRechnung: Der Ansprechpartner des Verkäufers (Name, Telefon, E-Mail) fehlt.",
    "BR-DE-3": "XRechnung: Der Ort des Verkäufers fehlt.",
    "BR-DE-4": "XRechnung: Die Postleitzahl des Verkäufers fehlt.",
    "BR-DE-5": "XRechnung: Telefonnummer des Ansprechpartners beim Verkäufer fehlt.",
    "BR-DE-6": "XRechnung: Telefonnummer des Ansprechpartners beim Verkäufer fehlt.",
    "BR-DE-7": "XRechnung: E-Mail-Adresse des Ansprechpartners beim Verkäufer fehlt.",
    "BR-DE-15": "XRechnung: Die Käuferreferenz bzw. Leitweg-ID (BT-10) fehlt.",
    "BR-DE-16": "XRechnung: Für den Verkäufer fehlt USt-IdNr. oder Steuernummer.",
    "BR-DE-21": "Die Spezifikationskennung passt nicht zur XRechnung-Version.",
    "BR-DE-23-a": "XRechnung: Bei Überweisung (Code 30/58) muss die IBAN angegeben sein.",
    "BR-DE-TMP-32": "Empfehlung: Liefer- oder Leistungsdatum bzw. Leistungszeitraum angeben.",
    "PEPPOL-EN16931-R020": "Die elektronische Adresse des Verkäufers fehlt.",
    "XSD": "Die Datei entspricht nicht dem technischen XML-Schema (Aufbau oder Reihenfolge der Felder).",
}


def hint_for(code: str) -> str:
    return HINTS.get(code, "")
