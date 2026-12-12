"""Typst rendering for the RTU DITEF thesis profile."""
import json
import io
import os
import re
import subprocess
import time
import uuid
from pathlib import Path

from thesis_text import CITE_ITEM, TOKEN
from universities.active import Renderer


def string(value):
    return json.dumps(str(value), ensure_ascii=False)


def literal(value):
    return f"#text({string(value)})"


class TypstRenderer(Renderer):
    def __init__(self, data, root):
        super().__init__(data, root)
        self.math_cache = {}
        self.manual_refs = {
            f"{kind}:{item['id']}": str(index)
            for kind, group in (("app", "appendices"), ("dwg", "drawings"))
            for index, item in enumerate(data.get(group) or [], 1)
        }

        self.section_refs = {}
        self.map_sections(data["chapters"], "chapters")

    def map_sections(self, sections, parent):
        for index, section in enumerate(sections):
            destination = f"{parent}-{index}"
            if section.get("id"):
                self.section_refs[f"sec:{section['id']}"] = f"rtu-follow-{destination}"
            self.map_sections(section.get("sections", []), destination)

    def math(self, tex):
        if tex not in self.math_cache:
            result = subprocess.run(
                ["pandoc", "--sandbox", "--from=latex", "--to=typst", "--wrap=none"],
                input=f"${tex}$", capture_output=True, text=True, timeout=30,
            )
            output = result.stdout.strip()
            if result.returncode or not re.fullmatch(r"\$[^$]+\$", output):
                raise ValueError(f"Cannot convert LaTeX math to Typst: {tex}\n{result.stderr.strip()}")
            self.math_cache[tex] = output[1:-1]
        return self.math_cache[tex]

    def inline(self, text):
        output = []
        end = 0
        for match in TOKEN.finditer(text):
            output.append(literal(text[end:match.start()].replace("~", "\u00a0")))
            kind, token = match.lastgroup, match[0]
            if kind == "math":
                part = f"${self.math(token[1:-1])}$"
            elif kind == "code":
                part = f"#raw({string(token[1:-1])})"
            elif kind in ("bold", "ital"):
                size, style = (2, "strong") if kind == "bold" else (1, "emph")
                part = f"#{style}[{self.inline(token[size:-size])}]"
            elif kind == "ref":
                name = token[1:-1]
                destination = self.section_refs.get(name, name)
                if name in self.manual_refs:
                    group = "appendices" if name.startswith("app:") else "drawings"
                    destination = f"rtu-follow-{group}-{int(self.manual_refs[name]) - 1}"
                target = f"label({string(destination)})"
                if name in self.manual_refs:
                    part = f"#link({target})[{self.manual_refs[name]}.]"
                else:
                    part = f"#ref({target}, supplement: none)"
            elif kind == "ncite":
                part = f'#cite(label({string(token[1:])}), form: "prose")'
            else:
                citations = []
                for item in token[1:-1].split(";"):
                    cite = CITE_ITEM.fullmatch(item.strip())
                    if not cite:
                        raise ValueError(f"Bad citation syntax: {token}")
                    key, note = cite.groups()
                    supplement = f", supplement: [{literal(note)}]" if note else ""
                    citations.append(f"#cite(label({string(key)}){supplement})")
                part = " ".join(citations)
            output.append(part)
            end = match.end()
        output.append(literal(text[end:].replace("~", "\u00a0")))
        return "".join(output)

    def src_text(self, source):
        if not source:
            return ""
        word = self.s["aizgutsno"] if source.get("mode", "adopted") == "adopted" else self.s["modificets"]
        return self.inline(f" ({word} [@{source['cite']}])")

    def block(self, block):
        if isinstance(block, str):
            return self.inline(block) + "\n\n"
        return super().block(block) + "\n\n"

    def b_p(self, block):
        return self.inline(block["text"])

    def b_raw(self, block):
        if "typst" not in block:
            raise ValueError("A raw LaTeX block needs a typst field for Typst rendering")
        return block["typst"]

    def b_list(self, block):
        style = block.get("style", "arabic_paren")
        items = []
        for item in block["items"]:
            items.append(self.inline(item) if isinstance(item, str) else
                         self.inline(item["text"]) + "\n" + self.b_list(item))
        fields = ", ".join(f"[{item}]" for item in items)
        intro = self.inline(block["intro"]) + "\n\n" if block.get("intro") else ""
        if style in ("dash", "bullet"):
            return intro + f"#list(marker: [{ '–' if style == 'dash' else '•' }], {fields})"
        numbering = {"arabic_paren": "1)", "letter_paren": "a)", "arabic_dot": "1."}[style]
        return intro + f"#enum(numbering: {string(numbering)}, {fields})"

    def caption(self, block):
        return f"[{self.inline(block['caption'])}{self.src_text(block.get('source'))}]"

    def note(self, block):
        return "\n" + self.inline(block["note"]) if block.get("note") else ""

    def b_figure(self, block):
        if "file" in block:
            file = string("/" + Path(block["file"]).as_posix())
            image = f"image({file}, width: {block.get('width', 0.8) * 100}%)"
        else:
            image = f"[{self.b_raw(block)}]"
        return (f"#figure({image}, kind: image, caption: {self.caption(block)})"
                f" #label({string('fig:' + block['id'])}){self.note(block)}")

    def b_table(self, block):
        cols = block["columns"]
        widths = ", ".join(f"{col['width'] * 100}%" if col.get("width") else "auto" for col in cols)
        align = ", ".join({"l": "left", "c": "center", "r": "right", "j": "left"}[col.get("align", "l")] for col in cols)
        headers = ", ".join(f"[#strong[{self.inline(col['title'])}]]" for col in cols)
        cells = []
        for row in block["rows"]:
            for col, cell in zip(cols, row, strict=True):
                value = self.inline(str(cell))
                cells.append(f"[#emph[{value}]]" if col.get("italic") else f"[{value}]")
        table = f"table(columns: ({widths},), align: ({align},), table.header({headers}), {', '.join(cells)})"
        return (f"#figure({table}, caption: {self.caption(block)})"
                f" #label({string('tab:' + block['id'])}){self.note(block)}")

    def b_equation(self, block):
        math = self.math(block["tex"] + block.get("punct", ","))
        result = f"$ {math} $ #label({string('eq:' + block['id'])})"
        for index, item in enumerate(block.get("where") or []):
            prefix = ("kur " if self.lang == "lv" else "where ") if index == 0 else ""
            result += f"\n\n{prefix}${self.math(item['sym'])}$ – {self.inline(item['desc'])}"
        return result

    def b_code(self, block):
        intro = self.inline(block.get("intro", "")) + self.src_text(block.get("source"))
        language = f", lang: {string(block['lang'])}" if block.get("lang") else ""
        return f"{intro}\n#text(size: {block.get('size', 11)}pt, raw({string(block['code'])}, block: true{language}))"

    def heading(self, title, *, level=1, numbered=False, outlined=True, label=None):
        numbering = '"1.1."' if numbered else "none"
        heading = (f"#heading(level: {level}, numbering: {numbering}, "
                   f"outlined: {str(outlined).lower()})[{self.inline(title)}]")
        return heading + (f" #label({string(label)})" if label else "") + "\n\n"

    def section(self, section, level, destination):
        label = f"rtu-follow-{destination}"
        return (("#pagebreak(weak: true)\n" if level == 0 else "")
                + self.heading(section["title"], level=level + 1, numbered=True, label=label)
                + self.blocks(section.get("content"))
                + "".join(self.section(child, level + 1, f"{destination}-{index}")
                          for index, child in enumerate(section.get("sections", []))))

    def render(self, pages=0):
        d, m, s, wt = self.d, self.meta, self.s, self.wt
        author, supervisor = m["author"], m["supervisor"]
        gender = author.get("gender", "m")
        language = self.lang
        sup = ", ".join(filter(None, (supervisor["degree"], supervisor.get("position"), supervisor["name"])))
        work = wt["lv_up" if language == "lv" else "en_up"]
        work_gen = wt["lv_gen" if language == "lv" else "en_gen"].capitalize()
        affiliation = " ".join((m["program_level"], s["prog"], f'“{m["program"]}”'))
        student = f"{s['student'][gender]}, {s['stud_apl']} {author['student_id']}"
        city_year = f"{s['city']} {m['year']}"
        out = [
            f"#set document(title: {string(m['title'])}, author: {string(author['name'])})",
            '#set page("a4", margin: (left: 3.18cm, right: 3.18cm, top: 2.54cm, bottom: 2.54cm))',
            f'#set text(font: ("Times New Roman", "TeX Gyre Termes", "Libertinus Serif"), size: 12pt, lang: "{language}")',
            '#set par(justify: true, first-line-indent: 1cm, leading: 0.8em)',
            '#show heading.where(level: 1): set align(center)',
            '#show heading.where(level: 1): set text(size: 14pt)',
            '#set math.equation(numbering: "(1)")',
            "#align(center)[",
            "\n\n".join(literal(value) for value in (s["univ"], s["faculty"], m["institute"])),
            "#v(1fr)",
            "\n\n".join(literal(value) for value in (author["name"], affiliation, student)),
            f"#v(1fr)\n{self.heading(m['title'], outlined=False, label='rtu-follow-meta')}{literal(work)}",
            f"#v(1fr)\n#align(right)[{literal(s['supervisor'])} #linebreak() {literal(sup)}]",
            f"#v(1fr)\n{literal(city_year)}\n]",
            "#pagebreak()",
            "#align(center)[" + "\n\n".join(literal(value) for value in
                                               (s["univ"], s["faculty_up"], m["institute"])) + "]",
            "#v(3cm)",
            f"#strong[{literal(work_gen + ' ' + s['exec_page'])}]",
        ]
        for role, name in ((s["author_label"], f"{s['student'][gender]} {author['name']}"),
                           (s["recommended"], f"{s['supervisor']} {sup}")):
            out.extend(("#v(1.5cm)", literal(role), "\n" + literal(name),
                        f"#align(right)[#line(length: 5cm) #linebreak() {literal(s['sign'])}]"))
        out.append("#pagebreak()\n#set page(numbering: \"1\")")
        stats = self.stats(pages)
        for group, title, lang in (("annotation", s["annot"], language), ("abstract", s["abstract"], "en")):
            abstract = d[group]
            if group == "annotation":
                out.append(marker("annot:begin"))
            out.extend((self.heading(title, outlined=False, label=f"rtu-follow-{group}"), literal(", ".join(abstract["keywords"]).upper()),
                        "\n\n" + "\n\n".join(self.inline(" ".join(p.split())) for p in abstract["text"].split("\n\n")),
                        "\n\n" + literal(self.stats_sentence(stats, lang))))
            if group == "annotation":
                out.append(marker("annot:end"))
            out.append("#pagebreak(weak: true)")
        out.append(f"#outline(title: [{literal(s.get('toc', 'SATURS' if language == 'lv' else 'CONTENTS'))}])")
        if d.get("abbreviations"):
            out.extend(("#pagebreak(weak: true)", self.heading(s["abbr"], outlined=False, label="rtu-follow-abbreviations")))
            for key, value in sorted(d["abbreviations"].items(), key=lambda item: item[0].casefold()):
                out.append(f"{literal(key)} – {self.inline(value)}\n")
        for group, label in (("introduction", "intro"), ("conclusions", "concl")):
            if label == "concl":
                out.extend(self.section(chapter, 0, f"chapters-{index}")
                           for index, chapter in enumerate(d["chapters"]))
            out.extend(("#pagebreak(weak: true)", marker(f"{label}:begin"), self.heading(s[label], label=f"rtu-follow-{group}"),
                        self.blocks(d[group]["content"]), marker(f"{label}:end")))
        out.extend((marker("bodyend"), "#pagebreak(weak: true)"))
        bib = string("/" + Path(m.get("bibliography", "refs.bib")).as_posix())
        style = "ieee" if self.numeric and m.get("bib_style") == "ieee" else (
            "iso-690-numeric" if self.numeric else "iso-690-author-date")
        # A heading in the outline also works for a bibliography with no citations.
        out.extend((self.heading(s["sources"]),
                    f"#bibliography({bib}, style: {string(style)}, title: none)"))
        appendices = d.get("appendices") or []
        if appendices:
            out.extend(("#pagebreak(weak: true)",
                        self.heading(s["apps"], label="rtu-follow-appendices")))
        for index, appendix in enumerate(appendices, 1):
            out.extend(("#pagebreak(weak: true)",
                        self.heading(f"{index}. {appendix['title']}", level=2, label=f"rtu-follow-appendices-{index - 1}"),
                        self.blocks(appendix.get("content"))))
        if d.get("drawings"):
            out.extend(("#pagebreak(weak: true)", self.heading(s["drawings"], label="rtu-follow-drawings")))
            for index, drawing in enumerate(d["drawings"], 1):
                out.append(f"#heading(level: 2, outlined: false, numbering: none)[{index}. {s['sheet']}. "
                           f"{self.inline(drawing['title'])}{self.src_text(drawing.get('source'))}] "
                           f"#label({string(f'rtu-follow-drawings-{index - 1}')})")
        return "\n".join(out)


def marker(name):
    return f'#context [#metadata((name: "rtu:{name}", page: here().page())) <rtu-page>]'


def compile_typst(data, root):
    root = root.resolve()
    build = root / "build"
    build.mkdir(exist_ok=True)
    source = build / "thesis.typ"
    renderer = TypstRenderer(data, root)
    args = ["--root", str(root), str(source)]
    pending_pdf = build / "thesis-typst.pdf"
    pages = 0
    for _ in range(3):
        source.write_text(renderer.render(pages), encoding="utf-8")
        result = subprocess.run(["typst", "query", *args, "<rtu-page>", "--field", "value"],
                                capture_output=True, text=True, timeout=90)
        if result.returncode:
            raise ValueError(result.stderr.strip())
        labels = {item["name"]: item["page"] for item in json.loads(result.stdout)}
        if labels["rtu:bodyend"] == pages:
            result = subprocess.run(["typst", "compile", *args, str(pending_pdf)],
                                    capture_output=True, text=True, timeout=90)
            if result.returncode:
                raise ValueError(result.stderr.strip())
            (build / "thesis.typst-pdf").touch()
            pending_pdf.replace(build / "thesis.pdf")
            return labels
        pages = labels["rtu:bodyend"]
    raise ValueError("The Typst annotation page count did not converge")


class TypstWatcher:
    """Keep Typst's compiler alive between desktop preview requests."""

    def __init__(self):
        self.process = None
        self.root = None
        self.pages = 0

    def close(self):
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process = None

    def compile(self, data, root):
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        root = root.resolve()
        build = root / "build"
        build.mkdir(exist_ok=True)
        query_source = build / "thesis-query.typ"
        watch_source = build / "thesis-watch.typ"
        watch_pdf = build / "thesis-watch.pdf"
        renderer = TypstRenderer(data, root)
        pages = self.pages if self.root == root else 0
        for _ in range(3):
            content = renderer.render(pages)
            query_source.write_text(content, encoding="utf-8")
            result = subprocess.run(
                ["typst", "query", "--root", str(root), str(query_source), "<rtu-page>", "--field", "value"],
                capture_output=True, text=True, timeout=90,
            )
            if result.returncode:
                raise ValueError(result.stderr.strip())
            labels = {item["name"]: item["page"] for item in json.loads(result.stdout)}
            if labels["rtu:bodyend"] == pages:
                break
            pages = labels["rtu:bodyend"]
        else:
            raise ValueError("The Typst annotation page count did not converge")

        token = f"rtu-preview-{uuid.uuid4().hex}"
        watch_source.write_text(f'#set document(keywords: ("{token}",))\n' + content, encoding="utf-8")
        if self.root != root or self.process is None or self.process.poll() is not None:
            self.close()
            self.process = subprocess.Popen(
                ["typst", "watch", "--root", str(root), str(watch_source), str(watch_pdf)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            self.root = root
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise ValueError("Typst watch stopped unexpectedly")
            try:
                content = watch_pdf.read_bytes()
                pdf = PdfReader(io.BytesIO(content))
                if token in str(pdf.metadata.get("/Keywords", "")):
                    (build / "thesis.typst-pdf").touch()
                    (build / "thesis.pdf").write_bytes(content)
                    self.pages = pages
                    return labels
            except (OSError, PdfReadError, AttributeError):
                pass
            time.sleep(0.05)
        self.close()
        raise ValueError("Typst watch timed out")
