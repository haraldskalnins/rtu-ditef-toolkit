#!/usr/bin/env python3
"""Thesis builder: YAML -> LaTeX or Typst -> PDF, with profile validation.

  python thesis_build.py check   [thesis.yaml]   validate only (no LaTeX needed)
  python thesis_build.py tex     [thesis.yaml]   write build/thesis.tex only
  python thesis_build.py build   [thesis.yaml]   validate + compile + post-checks   (default)
  python thesis_build.py package [thesis.yaml]   build + ORTUS-named files (+ merged drawings PDF)
Options: --renderer {latex,typst}   --strict (warnings fail the run)   --no-validate
"""
import argparse, json, os, re, subprocess, sys
from pathlib import Path
import yaml
from thesis_yaml import normalize_content_colons, load_csv_tables
from universities.active import Renderer, WORK_TYPES, pre_validate, post_validate, read_labels, style_opts, package, PROFILE, DOCUMENT_CLASS

ROOT = Path(__file__).resolve().parent
LATEXMK = ["latexmk", "-xelatex", "-interaction=nonstopmode", "-halt-on-error", "-outdir=build"]


def load(path):
    text = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    normalize_content_colons(yaml.compose(text, Loader=yaml.SafeLoader), data, text)
    try:
        import jsonschema
        schema = json.loads((PROFILE / "thesis.schema.json").read_text(encoding="utf-8"))
        errs = sorted(jsonschema.Draft7Validator(schema).iter_errors(data), key=lambda e: list(e.path))
        for e in errs:
            loc = "/".join(str(p) for p in e.path) or "(root)"
            print(f"SCHEMA {loc}: {e.message[:150]}")
        if errs:
            sys.exit(2)
    except ImportError:
        print("(jsonschema not installed: schema check skipped)")
    load_csv_tables(data, Path(path).parent)
    return data


def write_tex(data, pages, workspace=ROOT):
    r = Renderer(data, ROOT)
    tex = r.render(pages=pages)
    tex = re.sub(r"\\documentclass\[[^\]]*\]\{" + re.escape(DOCUMENT_CLASS) + r"\}", lambda _: f"\\documentclass[{style_opts(data, r)}]{{{DOCUMENT_CLASS}}}", tex, count=1)
    (workspace / "build").mkdir(exist_ok=True)
    target = workspace / "build" / "thesis.tex"
    if not target.exists() or target.read_text(encoding="utf-8") != tex:
        target.write_text(tex, encoding="utf-8")
    return r


def compile_tex():
    env = os.environ.copy()
    env["TEXINPUTS"] = str(PROFILE) + os.pathsep + env.get("TEXINPUTS", "")
    force = ["-g"] if (ROOT / "build" / "thesis.typst-pdf").exists() else []
    p = subprocess.run(LATEXMK + force + ["build/thesis.tex"], cwd=ROOT, capture_output=True, text=True, env=env)
    (ROOT / "build" / "latexmk.out").write_text(p.stdout + p.stderr, encoding="utf-8")
    if p.returncode != 0:
        log = (ROOT / "build" / "thesis.log")
        err = re.findall(r"^!.*\n(?:.*\n){0,4}", log.read_text(errors="ignore"), re.M) if log.exists() else []
        print("LaTeX FAILED:\n" + "".join(err[:3]) + "\nSee build/thesis.log")
        sys.exit(3)
    (ROOT / "build" / "thesis.typst-pdf").unlink(missing_ok=True)


def report(issues):
    for i in issues: print(i)
    return sum(i.level == "ERROR" for i in issues), sum(i.level == "WARN" for i in issues)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", default="build", choices=["check", "tex", "build", "package"])
    ap.add_argument("yaml", nargs="?", default="thesis.yaml")
    ap.add_argument("--strict", action="store_true"); ap.add_argument("--no-validate", action="store_true")
    ap.add_argument("--renderer", choices=["latex", "typst"], default="latex")
    a = ap.parse_args()
    if a.cmd == "tex" and a.renderer == "typst":
        ap.error("Use build or package with --renderer typst")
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
    build = ROOT / "build"
    labels = None
    if a.renderer == "typst":
        from thesis_typst import compile_typst

        try:
            labels = compile_typst(data, ROOT)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            print(f"Typst failed: {exc}", file=sys.stderr)
            sys.exit(3)
    else:
        write_tex(data, pages=0)
        if a.cmd == "tex":
            print("wrote build/thesis.tex")
            return
        print("== Compiling (pass 1) ==")
        compile_tex()
        pages = read_labels(build / "thesis.aux").get("rtu:bodyend", 0)
        write_tex(data, pages=pages)
        print(f"== Compiling (pass 2, body = {pages} pages) ==")
        compile_tex()
    issues, _ = post_validate(data, build / "thesis.pdf", build / "thesis.aux",
                              build / "thesis.log", wt, labels=labels)
    print("== PDF checks =="); e2, w2 = report(issues)
    print("PDF: build/thesis.pdf")
    if a.cmd == "package":
        package(data)
    if e2 or (a.strict and (warns + w2)):
        sys.exit(1)




if __name__ == "__main__":
    main()
