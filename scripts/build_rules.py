"""Compile official validation artefacts into rules/.

Sources (all official):
- CEN EN16931 Schematron 1.3.16 (ConnectingEurope/eInvoicing-EN16931) -> already XSLT
- KoSIT XRechnung Schematron 2.6.0 (itplr-kosit/xrechnung-schematron) -> compiled with SchXslt 1.10.1
- Factur-X 1.09 / ZUGFeRD 2.5 XSD + Schematron ship inside the `factur-x` package.

Usage: python scripts/build_rules.py <vendor-src-dir>
"""
import shutil
import sys
from pathlib import Path

from saxonche import PySaxonProcessor

src = Path(sys.argv[1]).resolve()
out = Path(__file__).resolve().parent.parent / "rules"
out.mkdir(exist_ok=True)

shutil.copy(src / "eInvoicing-EN16931/cii/xslt/EN16931-CII-validation.xslt", out / "EN16931-CII-validation.xslt")
shutil.copy(src / "eInvoicing-EN16931/ubl/xslt/EN16931-UBL-validation.xslt", out / "EN16931-UBL-validation.xslt")

pipeline = src / "schxslt/xslt/2.0/pipeline-for-svrl.xsl"
with PySaxonProcessor(license=False) as proc:
    xp = proc.new_xslt30_processor()
    exe = xp.compile_stylesheet(stylesheet_file=str(pipeline))
    for syntax in ("cii", "ubl"):
        sch = src / f"xrechnung-schematron/src/validation/schematron/{syntax}/XRechnung-{syntax.upper()}-validation.sch"
        target = out / f"XRechnung-{syntax.upper()}-validation.xsl"
        exe.transform_to_file(source_file=str(sch), output_file=str(target))
        print("compiled", target.name, target.stat().st_size)
