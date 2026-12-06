"""YAML -> LaTeX rendering for the RTU DITEF thesis class (rtu.cls)."""
import re
from pathlib import Path
from jinja2 import Environment, FileSystemLoader
from rtu_text import inline, escape, cited_keys

# ---------------------------------------------------------------------------------------
WORK_TYPES = {
    "bachelor":      dict(lv_up="BAKALAURA DARBS", lv_gen="bakalaura darba", lv_loc="Bakalaura darbā",
                          en_up="BACHELOR'S THESIS", en_gen="Bachelor's thesis", en_nom="The bachelor's thesis",
                          min_pages=50, max_pages=80),
    "master":        dict(lv_up="MAĢISTRA DARBS", lv_gen="maģistra darba", lv_loc="Maģistra darbā",
                          en_up="MASTER'S THESIS", en_gen="Master's thesis", en_nom="The master's thesis",
                          min_pages=70, max_pages=100),
    "diploma":       dict(lv_up="DIPLOMDARBS", lv_gen="diplomdarba", lv_loc="Diplomdarbā",
                          en_up="DIPLOMA THESIS", en_gen="Diploma thesis", en_nom="The diploma thesis",
                          min_pages=None, max_pages=None),
    "qualification": dict(lv_up="KVALIFIKĀCIJAS DARBS", lv_gen="kvalifikācijas darba", lv_loc="Kvalifikācijas darbā",
                          en_up="QUALIFICATION THESIS", en_gen="Qualification thesis", en_nom="The qualification thesis",
                          min_pages=None, max_pages=None),
}

S = {
    "lv": dict(univ="RĪGAS TEHNISKĀ UNIVERSITĀTE",
               faculty_up="DATORZINĀTNES, INFORMĀCIJAS TEHNOLOĢIJAS UN ENERĢĒTIKAS FAKULTĀTE",
               faculty="Datorzinātnes, informācijas tehnoloģijas un enerģētikas fakultāte",
               supervisor="Zinātniskais vadītājs", city="RĪGA", exec_page="izpildes lapa",
               author_label="Noslēguma darba autors", student=dict(m="students", f="studente"),
               sign="(paraksts, datums)", recommended="Noslēguma darbs ieteikts aizstāvēšanai",
               annot="ANOTĀCIJA", abstract="ABSTRACT", abbr="DARBĀ IZMANTOTIE SAĪSINĀJUMI",
               intro="IEVADS", concl="SECINĀJUMI", sources="IZMANTOTIE INFORMĀCIJAS AVOTI",
               apps="PIELIKUMI", drawings="RASĒJUMI", sheet="lapa", stud_apl="stud. apl. nr.",
               prog="studiju programmas", aizgutsno="aizgūts no", modificets="modificēts no"),
    "en": dict(univ="RIGA TECHNICAL UNIVERSITY",
               faculty_up="FACULTY OF COMPUTER SCIENCE, INFORMATION TECHNOLOGY AND ENERGY",
               faculty="Faculty of Computer Science, Information Technology and Energy",
               supervisor="Scientific supervisor", city="RIGA", exec_page="completion page",
               author_label="Author of the thesis", student=dict(m="student", f="student"),
               sign="(signature, date)", recommended="The thesis is recommended for defence",
               annot="ANNOTATION", abstract="ABSTRACT", abbr="ABBREVIATIONS USED IN THE WORK",
               intro="INTRODUCTION", concl="RESULTS AND CONCLUSIONS", sources="REFERENCES",
               apps="APPENDICES", drawings="DRAWINGS", sheet="sheet", stud_apl="student ID",
               prog="study programme", aizgutsno="adapted from", modificets="modified from"),
}


def lv_count(n, one, many):
    """Latvian-style count phrase: 1/21/31... singular, otherwise nominative plural."""
    return f"{n} {one if (n % 10 == 1 and n % 100 != 11) else many}"


def en_count(n, one, many):
    return f"{n} {one if n == 1 else many}"


# ---------------------------------------------------------------------------------------
class Renderer:
    def __init__(self, data, root: Path):
        self.d, self.root = data, Path(root)
        self.meta = data["meta"]
        self.lang = self.meta.get("language", "lv")
        self.s = S[self.lang]
        self.wt = WORK_TYPES[self.meta["work_type"]]
        self.numeric = self.meta.get("citation_style", "author-year") == "numeric"

    # ---- helpers --------------------------------------------------------------------
    def src_text(self, src):
        if not src:
            return ""
        word = self.s["aizgutsno"] if src.get("mode", "adopted") == "adopted" else self.s["modificets"]
        return f" ({word} {inline('[@' + src['cite'] + ']')})"

    # ---- blocks ----------------------------------------------------------------------
    def block(self, b):
        if isinstance(b, str):
            return inline(b) + "\n\n"
        t = b.get("type", "p")
        return getattr(self, "b_" + t)(b)

    def blocks(self, bs):
        return "".join(self.block(b) for b in (bs or []))

    def b_p(self, b):
        return inline(b["text"]) + "\n\n"

    def b_raw(self, b):
        return b["tex"].rstrip() + "\n\n"

    def b_list(self, b):
        intro = inline(b["intro"]) + "\\par\\nopagebreak\n" if b.get("intro") else ""
        return intro + self._list(b) + "\n"

    def _list(self, b):
        style = b.get("style", "arabic_paren")
        env, opt = {
            "arabic_paren": ("enumerate", r"label=\arabic*)"),
            "letter_paren": ("enumerate", r"label=\alph*)"),
            "arabic_dot":   ("enumerate", r"label=\arabic*."),
            "dash":         ("itemize", r"label=\textendash"),
            "bullet":       ("itemize", r"label=\textbullet"),
        }[style]
        out = [rf"\begin{{{env}}}[{opt}]"]
        for it in b["items"]:
            if isinstance(it, str):
                out.append(r"\item " + inline(it))
            else:
                out.append(r"\item " + inline(it["text"]) + "\n" + self._list(it))
        out.append(rf"\end{{{env}}}")
        return "\n".join(out)

    def b_figure(self, b):
        w = b.get("width", 0.8)
        if "file" in b:
            body = rf"\includegraphics[width={w}\textwidth]{{{b['file']}}}"
        elif "tex" in b:
            body = b["tex"]
        else:
            raise ValueError(f"figure {b.get('id')} needs file: or tex:")
        cap = inline(b["caption"]) + self.src_text(b.get("source"))
        note = rf"\rtufignote{{{inline(b['note'])}}}" + "\n" if b.get("note") else ""
        return (f"\\begin{{figure}}[H]\n\\centering\n{body}\n\\caption{{{cap}}}\\label{{fig:{b['id']}}}\n"
                f"{note}\\end{{figure}}\n\n")

    def b_table(self, b):
        cols = b["columns"]
        spec = ["|"]
        for c in cols:
            a, wd = c.get("align", "l"), c.get("width")
            if wd:
                pre = {"l": r">{\raggedright\arraybackslash}", "c": r">{\centering\arraybackslash}",
                       "r": r">{\raggedleft\arraybackslash}", "j": ""}[a]
                spec.append(f"{pre}p{{{wd}\\textwidth}}|")
            else:
                spec.append({"l": "l", "c": "c", "r": "r", "j": "l"}[a] + "|")
        head = " & ".join(r"\textbf{" + inline(c["title"]) + "}" for c in cols)
        rows = []
        for r in b["rows"]:
            cells = []
            for i, cell in enumerate(r):
                txt = inline(str(cell))
                if cols[i].get("italic"):
                    txt = r"\textit{" + txt + "}"
                cells.append(txt)
            rows.append(" & ".join(cells) + r" \\ \hline")
        title = inline(b["caption"]) + self.src_text(b.get("source"))
        note = rf"\rtutablenote{{{inline(b['note'])}}}" + "\n" if b.get("note") else ""
        return (f"\\rtutablecaption{{{title}}}\\label{{tab:{b['id']}}}\n\\begin{{rtutablebody}}\n"
                f"\\begin{{tabular}}{{{''.join(spec)}}}\n\\hline\n"
                + head + r" \\ \hline" + "\n" + "\n".join(rows) +
                f"\n\\end{{tabular}}\n\\end{{rtutablebody}}\n{note}\\rtuafter\n\n")

    def b_equation(self, b):
        punct = b.get("punct", ",")
        out = rf"\begin{{equation}}\label{{eq:{b['id']}}}" + "\n" + b["tex"].strip() + punct + "\n\\end{equation}\n"
        w = b.get("where") or []
        if w:
            rows = []
            for i, it in enumerate(w):
                end = "." if i == len(w) - 1 else ";"
                first = r"\rtuwhereword" if i == 0 else ""
                rows.append(rf"{first} & \({it['sym']}\) & {inline(it['desc'])}{end} \\")
            out += ("\\par\\nopagebreak\\noindent\\begin{tabularx}{\\textwidth}{@{}l@{\\ }l@{\\ \\textendash\\ }X@{}}\n"
                    + "\n".join(rows) + "\n\\end{tabularx}\\par\n")
        return out + "\n"

    def b_code(self, b):
        size = b.get("size", 11)
        intro = ""
        if b.get("intro"):
            t = b["intro"]
            colon = t.endswith(":")
            t = t[:-1] if colon else t
            intro = inline(t) + self.src_text(b.get("source")) + (":" if colon else "") + "\\par\\nopagebreak\n"
        elif b.get("source"):
            intro = self.src_text(b["source"]).strip() + "\\par\\nopagebreak\n"
        code = b["code"].rstrip("\n")
        lang = b.get("lang")
        return (intro + "{\\renewcommand{\\baselinestretch}{1}\\fontsize{" + f"{size}" + "}{" + f"{size*1.15:.1f}"
                + "}\\selectfont\n\\begin{Verbatim}\n" + code + "\n\\end{Verbatim}\n}\n\n")

    # ---- sections ---------------------------------------------------------------------
    def section(self, sec, level, destination):
        cmd = ["chapter", "section", "subsection"][level]
        lab = f"\\label{{sec:{sec['id']}}}" if sec.get("id") else ""
        out = f"\\{cmd}{{{inline(sec['title'])}}}{lab}\\rtufollow{{{destination}}}\n\n" + self.blocks(sec.get("content"))
        for index, sub in enumerate(sec.get("sections") or []):
            out += self.section(sub, level + 1, f"{destination}-{index}")
        return out

    # ---- counts -----------------------------------------------------------------------
    def iter_blocks(self, items):
        for it in items:
            for b in it.get("content") or []:
                if isinstance(b, dict):
                    yield b
            yield from self.iter_blocks(it.get("sections") or [])

    def stats(self, pages):
        d = self.d
        body = [d.get("introduction", {})] + d.get("chapters", []) + [d.get("conclusions", {})]
        bl = list(self.iter_blocks(body))
        nfig = sum(1 for b in bl if b.get("type") == "figure")
        ntab = sum(1 for b in bl if b.get("type") == "table")
        napp = len(d.get("appendices") or [])
        ndwg = len(d.get("drawings") or [])
        keys = set(self.all_cited_keys())
        nsrc = len(keys)
        return dict(pages=pages, fig=nfig, tab=ntab, app=napp, dwg=ndwg, src=nsrc)

    def all_cited_keys(self):
        keys = []

        def walk(o):
            if isinstance(o, str):
                keys.extend(cited_keys(o))
            elif isinstance(o, dict):
                if "source" in o and isinstance(o["source"], dict) and o["source"].get("cite"):
                    keys.append(o["source"]["cite"])
                for k, v in o.items():
                    if k not in ("annotation", "abstract"):
                        walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        for k in ("introduction", "chapters", "conclusions", "appendices", "drawings"):
            walk(self.d.get(k))
        return keys

    def stats_sentence(self, st, lang):
        wt = self.wt
        if lang == "lv":
            parts = [lv_count(st["pages"], "lappuse", "lappuses")]
            if st["fig"]: parts.append(lv_count(st["fig"], "attēls", "attēli"))
            if st["tab"]: parts.append(lv_count(st["tab"], "tabula", "tabulas"))
            if st["app"]: parts.append(lv_count(st["app"], "pielikums", "pielikumi"))
            if st["src"]: parts.append(lv_count(st["src"], "informācijas avots", "informācijas avoti"))
            if st["dwg"]: parts.append(lv_count(st["dwg"], "rasējuma lapa", "rasējumu lapas"))
            return f"{wt['lv_loc']} ir " + ", ".join(parts[:-1]) + (" un " if len(parts) > 1 else "") + parts[-1] + "."
        parts = [en_count(st["pages"], "page", "pages")]
        if st["fig"]: parts.append(en_count(st["fig"], "figure", "figures"))
        if st["tab"]: parts.append(en_count(st["tab"], "table", "tables"))
        if st["app"]: parts.append(en_count(st["app"], "appendix", "appendices"))
        if st["src"]: parts.append(en_count(st["src"], "reference", "references"))
        if st["dwg"]: parts.append(en_count(st["dwg"], "drawing sheet", "drawing sheets"))
        return f"{wt['en_nom']} contains " + ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1] + "."

    # ---- whole document ----------------------------------------------------------------
    def render(self, pages=0):
        d, m, s, wt = self.d, self.meta, self.s, self.wt
        lang = self.lang
        st = self.stats(pages)
        au = m["author"]
        gender = au.get("gender", "m")
        title_up = m["title"]
        work_up = wt["lv_up"] if lang == "lv" else wt["en_up"]
        work_gen = wt["lv_gen"] if lang == "lv" else wt["en_gen"]
        prog_line = (f"{m['program_level']} {s['prog']} “{m['program']}” {s['student'][gender]}, "
                     f"{s['stud_apl']} {au['student_id']}") if lang == "lv" else \
                    (f"{s['student'][gender]} of the {m['program_level']} {s['prog']} “{m['program']}”, "
                     f"{s['stud_apl']} {au['student_id']}")
        sup = m["supervisor"]
        ctx = dict(
            documentclass_opts=",".join(o for o in (["numeric"] if self.numeric else []) + (["english"] if lang == "en" else [])),
            bib=m.get("bibliography", "refs.bib"),
            pdftitle=m["title"], pdfauthor=au["name"], s=s,
            institute=m["institute"], author=au["name"], prog_line=prog_line,
            title=escape(title_up), work_up=work_up, work_gen=work_gen[0].upper() + work_gen[1:],
            sup_role=f"{s['supervisor']} {sup['degree']}, {sup['position']}" if sup.get("position") else f"{s['supervisor']} {sup['degree']}",
            sup_name=sup["name"], year=m["year"], gender=gender,
            sup_full=", ".join(x for x in (sup["degree"], sup.get("position"), sup["name"]) if x),
            annot=self._abstract(d["annotation"], st, "lv" if lang == "lv" else "en"),
            abstract=self._abstract(d["abstract"], st, "en"),
            abbreviations=sorted((d.get("abbreviations") or {}).items(), key=lambda kv: kv[0].casefold()),
            intro=self.blocks((d.get("introduction") or {}).get("content")),
            chapters="".join(self.section(c, 0, f"chapters-{i}") for i, c in enumerate(d.get("chapters", []))),
            concl=self.blocks((d.get("conclusions") or {}).get("content")),
            appendices=self.appendices(),
            drawings=self.drawings(),
            e=escape, inline=inline,
        )
        env = Environment(loader=FileSystemLoader(str(self.root / "templates")),
                          block_start_string=r"\BLOCK{", block_end_string="}",
                          variable_start_string=r"\VAR{", variable_end_string="}",
                          comment_start_string=r"\#{", comment_end_string="}",
                          line_comment_prefix="%#",
                          trim_blocks=True, lstrip_blocks=True, autoescape=False)
        return env.get_template("main.tex.j2").render(**ctx)

    def _abstract(self, a, st, lang):
        kws = ", ".join(a["keywords"]).upper()
        paras = a["text"].strip().split("\n\n") if isinstance(a["text"], str) else a["text"]
        return dict(keywords=escape(kws), text="\n\n".join(inline(p.strip().replace("\n", " ")) for p in paras),
                    stats=escape(self.stats_sentence(st, lang)))

    def appendices(self):
        apps = self.d.get("appendices") or []
        if not apps:
            return ""
        out = ""
        multi = len(apps) > 1
        if multi:
            out += f"\\rtuappdivider{{{self.s['apps'] if self.lang == 'lv' else 'Appendices'}}}\\rtufollow{{appendices}}\n"
        for i, a in enumerate(apps):
            cmd = "rtuappendix" if multi else "rtuappendixsingle"
            group = "" if multi else "\\rtufollow{appendices}"
            out += f"\\{cmd}{{{inline(a['title'])}}}\\label{{app:{a['id']}}}{group}\\rtufollow{{appendices-{i}}}\n" + self.blocks(a.get("content")) + "\n"
        return out

    def drawings(self):
        dw = self.d.get("drawings") or []
        if not dw:
            return ""
        out = f"\\rtuunnumchapter{{{self.s['drawings']}}}\\rtufollow{{drawings}}\n\n"
        for i, x in enumerate(dw, 1):
            src = self.src_text(x.get("source"))
            out += (f"\\refstepcounter{{rtudwg}}\\label{{dwg:{x['id']}}}\\rtufollow{{drawings-{i - 1}}}\\thertudwg. {self.s['sheet']}. "
                    f"{inline(x['title'])}{src}\n\n")
        return out
