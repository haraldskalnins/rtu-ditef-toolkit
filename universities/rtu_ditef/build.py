"""RTU-specific document options and ORTUS export."""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def style_opts(data, r):
    """documentclass options incl. bibliography style."""
    m = data["meta"]
    opts = []
    if m.get("citation_style") == "numeric": opts.append("numeric")
    if m.get("language") == "en": opts.append("english")
    bs = m.get("bib_style", "iso")
    if bs == "ieee" and m.get("citation_style") == "numeric": opts.append("ieee")
    return ",".join(opts)



def package(data, workspace=ROOT, *, report_to=None):
    """ORTUS upload files: <Vārds>_<Uzvārds>_<Studenta apliecības numurs>[_Pielikums] (sec. 8)."""
    from pypdf import PdfReader, PdfWriter
    au = data["meta"]["author"]
    parts = au["name"].split()
    if not parts:
        raise ValueError("Author name is required for ORTUS export")
    base = f"{parts[0]}_{parts[-1]}_{au['student_id']}"
    if not base or any(c in base for c in '/\\:*?"<>|') or any(ord(c) < 32 for c in base):
        raise ValueError("Author name and student ID must form a valid ORTUS filename")
    out = workspace / "build" / "ortus"; out.mkdir(exist_ok=True)
    shutil.copy(workspace / "build" / "thesis.pdf", out / f"{base}.pdf")
    files = [workspace / d["file"] for d in data.get("drawings") or [] if d.get("file")]
    if files:
        w = PdfWriter()
        for f in files:
            for pg in PdfReader(str(f)).pages: w.add_page(pg)
        with open(out / f"{base}_Pielikums.pdf", "wb") as fh: w.write(fh)
    print(f"ORTUS files in {out}  (sign the PDF with a qualified e-signature before submitting)", file=report_to)

