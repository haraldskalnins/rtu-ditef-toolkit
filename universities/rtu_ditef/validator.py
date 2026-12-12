"""Rule checks for the RTU DITEF guidelines that LaTeX itself cannot enforce.

pre_validate(data, root)            -> list of Issue   (before compiling)
post_validate(data, pdf, aux, log)  -> list of Issue   (after compiling)
Level "ERROR" = clear violation of a "jābūt / nedrīkst" rule; "WARN" = heuristic / recommendation.
"""
import re
from dataclasses import dataclass
from pathlib import Path
from thesis_text import cited_keys, refs_in, plain

TRADITIONAL = {"lpp.", "nr. p. k.", "sk.", "skat.", "š. g.", "t. i.", "u. c.", "u. tml.", "utt."}


@dataclass
class Issue:
    level: str
    where: str
    msg: str
    rule: str = ""

    def __str__(self):
        r = f" [{self.rule}]" if self.rule else ""
        return f"{self.level:5} {self.where}: {self.msg}{r}"


def _words(t):
    return len(re.findall(r"\w+", plain(t)))


def _bib_keys(path):
    if not Path(path).is_file():
        return None
    return set(re.findall(r"@\w+\s*\{\s*([^,\s]+)\s*,", Path(path).read_text(encoding="utf-8")))


# --------------------------------------------------------------------------------------
def flatten(data):
    """Document-order list of events: ('text', where, str) | ('target', kind, id, where, block)."""
    ev, sec_info = [], []

    def blocks(bs, where):
        for i, b in enumerate(bs or [], 1):
            w = f"{where} / block {i}"
            if isinstance(b, str):
                ev.append(("text", w, b)); continue
            t = b.get("type", "p")
            if t == "p":
                ev.append(("text", w, b["text"]))
            elif t == "list":
                ev.append(("text", w, b.get("intro", "")))
                def items(its):
                    for it in its:
                        if isinstance(it, str): ev.append(("text", w, it))
                        else:
                            ev.append(("text", w, it["text"])); items(it.get("items", []))
                items(b["items"])
            elif t in ("figure", "table"):
                ev.append(("target", "fig" if t == "figure" else "tab", b.get("id"), w, b))
                ev.append(("text", w, b.get("caption", "") + " " + b.get("note", "")))
            elif t == "equation":
                ev.append(("target", "eq", b.get("id"), w, b))
                for it in b.get("where", []): ev.append(("text", w, it["desc"]))
            elif t == "code":
                ev.append(("text", w, b.get("intro", "")))
                if b.get("id"): ev.append(("target", "code", b["id"], w, b))

    def sec(s, where, level):
        ev.append(("heading", where, s["title"], level))
        blocks(s.get("content"), where)
        for j, sub in enumerate(s.get("sections") or [], 1):
            sec(sub, f"{where}.{j}", level + 1)

    blocks((data.get("introduction") or {}).get("content"), "introduction")
    for i, c in enumerate(data.get("chapters", []), 1):
        sec(c, f"chapter {i}", 1)
    blocks((data.get("conclusions") or {}).get("content"), "conclusions")
    for a in data.get("appendices") or []:
        ev.append(("target", "app", a.get("id"), f"appendix {a.get('id')}", a))
        blocks(a.get("content"), f"appendix {a.get('id')}")
    for d in data.get("drawings") or []:
        ev.append(("target", "dwg", d.get("id"), f"drawing {d.get('id')}", d))
    return ev


def pre_validate(data, root=".", *, bibliography=None):
    root = Path(root)
    iss = []
    E = lambda w, m, r="": iss.append(Issue("ERROR", w, m, r))
    W = lambda w, m, r="": iss.append(Issue("WARN", w, m, r))
    meta = data["meta"]

    # --- annotation / abstract (sec. 2) ---------------------------------------------------
    for part in ("annotation", "abstract"):
        kw = data[part]["keywords"]
        if not 3 <= len(kw) <= 5:
            E(part, f"needs 3-5 keywords, found {len(kw)}", "2.1. tabula, Anotācija")
    na, nb = _words(data["annotation"]["text"]), _words(data["abstract"]["text"])
    if na > 300:
        W("annotation", f"{na} words: the annotation must not exceed 1 page (~300 words)", "2.1. tabula")
    if abs(na - nb) > 0.35 * max(na, nb):
        W("abstract", "abstract length differs a lot from the annotation; it must be an identical translation", "2.1. tabula")

    ev = flatten(data)
    bib_path = bibliography if bibliography is not None else root / meta.get("bibliography", "refs.bib")
    bib = _bib_keys(bib_path)
    if bib is None:
        E("meta.bibliography", f"{bib_path} not found")

    # --- headings (sec. 3) --------------------------------------------------------------------
    for e in ev:
        if e[0] == "heading":
            t = e[2].strip()
            if t.endswith((".", "?", "!")) or "?" in t or "!" in t:
                E(e[1], f"heading '{t}' must not end with a full stop and must not be a question/exclamation", "3. nodaļa")
            if t != t.rstrip() or "-\n" in t:
                W(e[1], "heading must not contain hyphenation")
            if len(re.findall(r"\b[A-ZĀČĒĢĪĶĻŅŠŪŽ]{2,}\b", t)) and e[3] == 1:
                W(e[1], "avoid abbreviations in headings", "3. nodaļa")
    for i, c in enumerate(data.get("chapters", []), 1):
        subs = c.get("sections") or []
        if len(subs) == 1:
            E(f"chapter {i}", "a chapter must not contain only one subsection", "4. nodaļa")
        for j, s in enumerate(subs, 1):
            if len(s.get("sections") or []) == 1:
                E(f"chapter {i}.{j}", "a subsection must not contain only one point", "4. nodaļa")
            # 1/3 page minimum (~110 words at 1.5 spacing)
            def count(sx):
                n = 0
                for b in sx.get("content") or []:
                    if isinstance(b, str): n += _words(b)
                    elif b.get("type") == "p": n += _words(b["text"])
                    elif b.get("type") == "list": n += _words(b.get("intro", "")) + sum(_words(x if isinstance(x, str) else x["text"]) for x in b["items"])
                    elif b.get("type") in ("figure", "table", "code"): n += 90
                    elif b.get("type") == "equation": n += 30
                for sub in sx.get("sections") or []: n += count(sub)
                return n
            if count(s) < 110:
                W(f"chapter {i}.{j}", f"subsection '{s['title']}' is probably shorter than 1/3 of a page", "4. nodaļa")

    # --- introduction content (sec. 2, Ievads) ----------------------------------------------------
    intro_txt = " ".join(e[2] for e in ev if e[0] == "text" and e[1].startswith("introduction")).lower()
    for word, what in (("mērķ", "goal (mērķis)"), ("uzdevum", "tasks (uzdevumi)")):
        if word not in intro_txt:
            W("introduction", f"introduction should state the {what}", "2.1. tabula, Ievads")

    # --- cross-references, order, sources (sec. 5-7, 10, 12) ------------------------------------------
    seen_ids, first_ref, all_cites = {}, {}, []
    for idx, e in enumerate(ev):
        if e[0] == "text":
            all_cites += [(k, e[1]) for k in cited_keys(e[2])]
            for kind, ident in refs_in(e[2]):
                first_ref.setdefault((kind, ident), idx)
        elif e[0] == "target":
            _, kind, ident, where, b = e
            if not ident:
                E(where, f"{kind} needs an id"); continue
            if (kind, ident) in seen_ids:
                E(where, f"duplicate {kind} id '{ident}'")
            seen_ids[(kind, ident)] = idx
    for (kind, ident), idx in seen_ids.items():
        e = ev[idx]
        where = e[3]
        if (kind, ident) not in first_ref:
            if kind in ("fig", "tab", "app", "dwg", "eq"):
                names = {"fig": "figure", "tab": "table", "app": "appendix", "dwg": "drawing sheet", "eq": "formula"}
                rule = {"fig": "5. nodaļa", "tab": "6. nodaļa", "eq": "7. nodaļa", "app": "12. nodaļa", "dwg": "8. nodaļa"}[kind]
                E(where, f"{names[kind]} '{ident}' is never referenced in the text (use {{{kind}:{ident}}})", rule)
        elif kind in ("fig", "tab", "eq") and first_ref[(kind, ident)] > idx:
            E(where, f"first reference to {kind} '{ident}' must come BEFORE it in the text", "5.-7. nodaļa")
    for (kind, ident) in first_ref:
        if (kind, ident) not in seen_ids and kind != "sec":
            E("text", f"reference {{{kind}:{ident}}} points to nothing")

    # borrowed material needs a source (sec. 5, 6, 7, 10)
    for e in ev:
        if e[0] == "target" and e[1] in ("fig", "tab", "eq", "code"):
            b = e[4]
            src = b.get("source")
            if b.get("from_literature") and not src and e[1] in ("fig", "tab"):
                E(e[3], "taken/adapted from literature but has no source: {mode, cite}", "10. nodaļa")
            if src:
                if src.get("mode") not in ("adopted", "modified"):
                    E(e[3], "source.mode must be 'adopted' (aizgūts no) or 'modified' (modificēts no)", "10. nodaļa")
                all_cites.append((src.get("cite"), e[3]))
            if e[1] in ("fig", "tab"):
                cap = b.get("caption", "")
                if not cap:
                    E(e[3], "missing caption", "5./6. nodaļa")
                elif cap.rstrip().endswith("."):
                    E(e[3], "caption must not end with a full stop", "5./6. nodaļa")
                elif cap[0].islower():
                    E(e[3], "caption must start with a capital letter", "5./6. nodaļa")
            if e[1] == "fig" and "file" in b and not (root / b["file"]).is_file():
                E(e[3], f"image file '{b['file']}' not found")
            if e[1] == "eq" and not b.get("where"):
                W(e[3], "formula symbols need a legend ('kur ...')", "7. nodaļa")
            if e[1] == "tab":
                n = len(b["columns"])
                if any(len(r) != n for r in b["rows"]):
                    E(e[3], "row length differs from number of columns")
    for d in data.get("drawings") or []:
        if d.get("file") and not (root / d["file"]).is_file():
            E(f"drawing {d['id']}", f"file '{d['file']}' not found")
    for a in data.get("appendices") or []:
        pass

    # sources: every cited key exists; every bib entry used (sec. 10, 11.3)
    if bib is not None:
        for k, w in all_cites:
            if k not in bib:
                E(w, f"citation key '{k}' is not in the bibliography file", "11.1. neidentificējamas atsauces")
        used = {k for k, _ in all_cites}
        for k in sorted(bib - used):
            W("bibliography", f"entry '{k}' is never cited (sources list must contain only cited sources)", "11.3.")

    # --- paragraph level heuristics (sec. 11.1) -------------------------------------------------------
    for e in ev:
        if e[0] != "text":
            continue
        t = e[2]
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", t.strip()) if s]
        cit_idx = [i for i, s in enumerate(sentences) if cited_keys(s)]
        if len(sentences) >= 4 and cit_idx and all(i == len(sentences) - 1 for i in cit_idx) and len(cit_idx) == 1:
            W(e[1], "long paragraph with a single citation at its very end: the citation covers only the last "
                    "sentence; add lead-in words ('Kā apgalvo iepriekš minētā avota autori ..')", "11.1. atsauces rindkopu beigās")

    # --- lists (sec. 4) ------------------------------------------------------------------------------------
    def check_list(b, where):
        style = b.get("style", "arabic_paren")
        its = [x if isinstance(x, str) else x["text"] for x in b["items"]]
        for n, t in enumerate(its):
            last = n == len(its) - 1
            tt = t.rstrip()
            if style in ("arabic_paren", "letter_paren", "dash", "bullet"):
                if t[:1].isupper() and not re.match(r"[A-ZĀČĒĢĪĶĻŅŠŪŽ]{2,}", t):
                    W(where, f"list item {n+1} should start with a lowercase letter", "4. nodaļa")
                if last and not tt.endswith("."):
                    W(where, "last list item should end with a full stop", "4. nodaļa")
                if not last and not tt.endswith((",", ";")):
                    W(where, f"list item {n+1} should end with ',' or ';'", "4. nodaļa")
            else:  # arabic_dot
                if t[:1].islower() or not tt.endswith("."):
                    W(where, f"list item {n+1}: '1.' style needs capital letter and full stop", "4. nodaļa")
        for x in b["items"]:
            if isinstance(x, dict) and x.get("items"): check_list(x, where)
    def walk_lists(blocks, where):
        for i, b in enumerate(blocks or [], 1):
            if isinstance(b, dict) and b.get("type") == "list":
                check_list(b, f"{where} / block {i}")
    walk_lists((data.get("introduction") or {}).get("content"), "introduction")
    def walk_secs(s, where):
        walk_lists(s.get("content"), where)
        for j, x in enumerate(s.get("sections") or [], 1): walk_secs(x, f"{where}.{j}")
    for i, c in enumerate(data.get("chapters", []), 1): walk_secs(c, f"chapter {i}")
    walk_lists((data.get("conclusions") or {}).get("content"), "conclusions")

    # --- abbreviations (sec. 9) ----------------------------------------------------------------------------------
    body = " ".join(e[2] for e in ev if e[0] == "text")
    for ab, full in (data.get("abbreviations") or {}).items():
        m = re.search(rf"(?<!\w){re.escape(ab)}(?!\w)", body)
        if not m:
            W("abbreviations", f"'{ab}' is listed but never used")
        elif body[max(0, m.start() - 1):m.start()] != "(":
            W("abbreviations", f"first use of '{ab}' must be written as: full name ({ab})", "9. nodaļa")

    # --- appendices (sec. 12) ----------------------------------------------------------------------------------------
    if len(data.get("appendices") or []) == 1:
        W("appendices", "single appendix: no common PIELIKUMI page and no number is produced (as required)", "12. nodaļa")
    return iss


# --------------------------------------------------------------------------------------
def read_labels(aux_path):
    labels = {}
    p = Path(aux_path)
    if p.exists():
        for m in re.finditer(r"\\newlabel\{(rtu:[^}]*)\}\{\{[^}]*\}\{(\d+)\}", p.read_text(encoding="utf-8", errors="ignore")):
            labels[m.group(1)] = int(m.group(2))
    return labels


def post_validate(data, pdf_path, aux_path, log_path, wt, *, labels=None):
    from pypdf import PdfReader
    iss = []
    r = PdfReader(str(pdf_path))
    n = len(r.pages)
    # page size A4
    w, h = (float(x) for x in r.pages[0].mediabox[2:])
    if abs(w - 595.28) > 2 or abs(h - 841.89) > 2:
        iss.append(Issue("ERROR", "pdf", f"page size {w:.0f}x{h:.0f} pt is not A4", "1. nodaļa"))
    L = read_labels(aux_path) if labels is None else labels
    body = L.get("rtu:bodyend")
    if body:
        lo, hi = wt.get("min_pages"), wt.get("max_pages")
        if lo and body < lo:
            iss.append(Issue("WARN" if data["meta"].get("demo") else "ERROR", "length",
                             f"{body} pages (excl. sources/appendices) < minimum {lo}", "1. nodaļa"))
        if hi and body > hi:
            iss.append(Issue("WARN", "length", f"{body} pages > recommended maximum {hi}", "1. nodaļa"))
    def span(a, b): return (L[b] - L[a] + 1) if a in L and b in L else None
    for key, lo, hi, nm in (("annot", 1, 1, "annotation"), ("intro", 1, 2, "introduction"), ("concl", 1, 3, "conclusions")):
        sp = span(f"rtu:{key}:begin", f"rtu:{key}:end")
        if sp is not None and not lo <= sp <= hi:
            iss.append(Issue("ERROR" if key == "annot" else "WARN", nm, f"{nm} spans {sp} page(s), allowed {lo}-{hi}", "2.1. tabula"))
    # fonts
    fonts = set()
    for pg in r.pages:
        res = pg.get("/Resources")
        if res and "/Font" in res:
            for f in res["/Font"].values():
                try: fonts.add(str(f.get_object().get("/BaseFont", "")))
                except Exception: pass
    if not any("TimesNewRoman" in f for f in fonts):
        fallback = ("TeX Gyre Termes (metric-compatible) was used" if labels is None
                    else "Typst used a fallback font")
        iss.append(Issue("WARN", "fonts", f"Times New Roman not installed: {fallback}. "
                         "Install TNR for the final PDF if the faculty checks fonts.", "1. nodaļa"))
    # log
    lg = Path(log_path).read_text(encoding="utf-8", errors="ignore") if labels is None and Path(log_path).exists() else ""
    ov = len(re.findall(r"Overfull \\hbox", lg))
    if ov:
        iss.append(Issue("WARN", "layout", f"{ov} overfull \\hbox (text sticking into the margin); check the log", ""))
    for m in set(re.findall(r"Citation `([^']+)' .*undefined", lg)):
        iss.append(Issue("ERROR", "citations", f"undefined citation {m}"))
    # heading at bottom of page heuristic: last text line of a page equal to a heading
    heads = [d["title"].upper() for d in data.get("chapters", [])]
    iss.append(Issue("INFO", "pdf", f"{n} pages in total"))
    return iss, L
