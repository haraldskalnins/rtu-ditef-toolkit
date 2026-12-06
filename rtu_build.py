#!/usr/bin/env python3
"""RTU DITEF thesis builder:  YAML -> LaTeX -> PDF, with guideline validation.

  python rtu_build.py check   [thesis.yaml]   validate only (no LaTeX needed)
  python rtu_build.py tex     [thesis.yaml]   write build/thesis.tex only
  python rtu_build.py build   [thesis.yaml]   validate + compile + post-checks   (default)
  python rtu_build.py package [thesis.yaml]   build + ORTUS-named files (+ merged drawings PDF)
Options: --strict (warnings fail the run)   --no-validate
"""
import argparse, json, re, shutil, subprocess, sys
from pathlib import Path
import yaml
from rtu_render import Renderer, WORK_TYPES
from rtu_validator import pre_validate, post_validate, read_labels

ROOT = Path(__file__).resolve().parent
LATEXMK = ["latexmk", "-xelatex", "-interaction=nonstopmode", "-halt-on-error", "-outdir=build"]


def load(path):
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    try:
        import jsonschema
        schema = json.loads((ROOT / "thesis.schema.json").read_text(encoding="utf-8"))
        errs = sorted(jsonschema.Draft7Validator(schema).iter_errors(data), key=lambda e: list(e.path))
        for e in errs:
            loc = "/".join(str(p) for p in e.path) or "(root)"
            print(f"SCHEMA {loc}: {e.message[:150]}")
        if errs:
            sys.exit(2)
    except ImportError:
        print("(jsonschema not installed: schema check skipped)")
    return data


def style_opts(data, r):
    """documentclass options incl. bibliography style."""
    m = data["meta"]
    opts = []
    if m.get("citation_style") == "numeric": opts.append("numeric")
    if m.get("language") == "en": opts.append("english")
    bs = m.get("bib_style", "iso")
    if bs == "ieee" and m.get("citation_style") == "numeric": opts.append("ieee")
    return ",".join(opts)


def write_tex(data, pages, workspace=ROOT):
    r = Renderer(data, ROOT)
    tex = r.render(pages=pages)
    tex = re.sub(r"\\documentclass\[[^\]]*\]\{rtu\}", lambda _: f"\\documentclass[{style_opts(data, r)}]{{rtu}}", tex, count=1)
    (workspace / "build").mkdir(exist_ok=True)
    target = workspace / "build" / "thesis.tex"
    if not target.exists() or target.read_text(encoding="utf-8") != tex:
        target.write_text(tex, encoding="utf-8")
    return r


def compile_tex():
    p = subprocess.run(LATEXMK + ["build/thesis.tex"], cwd=ROOT, capture_output=True, text=True)
    (ROOT / "build" / "latexmk.out").write_text(p.stdout + p.stderr, encoding="utf-8")
    if p.returncode != 0:
        log = (ROOT / "build" / "thesis.log")
        err = re.findall(r"^!.*\n(?:.*\n){0,4}", log.read_text(errors="ignore"), re.M) if log.exists() else []
        print("LaTeX FAILED:\n" + "".join(err[:3]) + "\nSee build/thesis.log")
        sys.exit(3)


def report(issues):
    for i in issues: print(i)
    return sum(i.level == "ERROR" for i in issues), sum(i.level == "WARN" for i in issues)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", default="build", choices=["check", "tex", "build", "package"])
    ap.add_argument("yaml", nargs="?", default="thesis.yaml")
    ap.add_argument("--strict", action="store_true"); ap.add_argument("--no-validate", action="store_true")
    a = ap.parse_args()
    data = load(ROOT / a.yaml)
    wt = WORK_TYPES[data["meta"]["work_type"]]
    errs = warns = 0
    if not a.no_validate:
        print("== Checking content against the guidelines ==")
        errs, warns = report(pre_validate(data, ROOT))
        print(f"-- {errs} error(s), {warns} warning(s)")
    if a.cmd == "check":
        sys.exit(1 if errs or (a.strict and warns) else 0)
    if errs:
        print("Fix the errors above first (or use --no-validate)."); sys.exit(1)
    write_tex(data, pages=0)
    if a.cmd == "tex":
        print("wrote build/thesis.tex"); return
    print("== Compiling (pass 1) =="); compile_tex()
    pages = read_labels(ROOT / "build" / "thesis.aux").get("rtu:bodyend", 0)
    write_tex(data, pages=pages)                       # second pass fills in the page count of the annotation
    print(f"== Compiling (pass 2, body = {pages} pages) =="); compile_tex()
    issues, L = post_validate(data, ROOT / "build" / "thesis.pdf", ROOT / "build" / "thesis.aux", ROOT / "build" / "thesis.log", wt)
    print("== PDF checks =="); e2, w2 = report(issues)
    print("PDF: build/thesis.pdf")
    if a.cmd == "package":
        package(data)
    if e2 or (a.strict and (warns + w2)):
        sys.exit(1)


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


if __name__ == "__main__":
    main()
