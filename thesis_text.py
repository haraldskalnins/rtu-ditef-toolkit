"""Inline text -> LaTeX conversion for the YAML content.

Supported inline syntax inside any text field:
  [@key]  [@key, 16. lpp.]  [@a; @b]   parenthetical citation(s)     -> \\parencite / \\parencites
  @key                                  narrative citation            -> \\textcite   (Bērziņš (2021))
  {fig:id} {tab:id} {eq:id} {app:id} {sec:id} {dwg:id}                 cross-references
        fig/tab/app/sec/dwg print "1.3."  (write: "{fig:x} attēlā"  or  "({fig:x} att.)");
        eq prints "(7.1.)"
  **bold**  *italic*  `code`  $math$                                  basic markup
  ~ is a non-breaking space; everything else is escaped for LaTeX.
"""
import re

_SPECIALS = {"&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
             "$": r"\$", "^": r"\^{}", "\\": r"\textbackslash{}"}

# Fixed Latvian abbreviations get thin non-breaking spaces ("t. i." -> "t.\,i.")
_ABBR = re.compile(r"\b(t\. i\.|u\. c\.|u\. tml\.|š\. g\.|nr\. p\. k\.|sk\. vai skat\.)")

TOKEN = re.compile(
    r"(?P<math>(?<!\\)\$[^$\n]+?(?<!\\)\$)"
    r"|(?P<code>`[^`\n]+`)"
    r"|(?P<cite>\[@[^\]]+\])"
    r"|(?P<ref>\{(?:fig|tab|eq|app|sec|dwg):[A-Za-z0-9_\-]+\})"
    r"|(?P<ncite>(?<![\w@\\])@[A-Za-z0-9_:\-]+[A-Za-z0-9_])"
    r"|(?P<bold>\*\*.+?\*\*)"
    r"|(?P<ital>\*[^*\s][^*]*?\*)"
)
CITE_ITEM = re.compile(r"@([A-Za-z0-9_:\-]+)(?:\s*,\s*(.+))?$")


def escape(text: str) -> str:
    out = "".join(_SPECIALS.get(c, c) for c in text)
    return _ABBR.sub(lambda m: m.group(0).replace(" ", r"\,"), out)


def _cite(inner: str) -> str:
    items = [i.strip() for i in inner.split(";")]
    parts = []
    for it in items:
        m = CITE_ITEM.match(it)
        if not m:
            raise ValueError(f"Bad citation syntax: [{inner}]")
        key, post = m.group(1), m.group(2)
        parts.append((key, escape(post).replace(" ", "~") if post else None))
    if len(parts) == 1:
        key, post = parts[0]
        return rf"\parencite[{post}]{{{key}}}" if post else rf"\parencite{{{key}}}"
    body = "".join((rf"[{p}]" if p else "") + "{" + k + "}" for k, p in parts)
    return r"\parencites" + body


def _ref(kind: str, ident: str) -> str:
    label = f"{kind}:{ident}"
    if kind == "eq":
        return rf"\eqref{{{label}}}"
    return rf"\ref{{{label}}}."


def inline(text: str) -> str:
    """Convert one inline string to LaTeX."""
    if text is None:
        return ""
    out, pos = [], 0
    for m in TOKEN.finditer(text):
        out.append(escape(text[pos:m.start()]))
        kind, tok = m.lastgroup, m.group(0)
        if kind == "math":
            out.append(tok)
        elif kind == "code":
            out.append(r"\texttt{" + escape(tok[1:-1]) + "}")
        elif kind == "cite":
            out.append(_cite(tok[1:-1]))
        elif kind == "ref":
            k, i = tok[1:-1].split(":", 1)
            out.append(_ref(k, i))
        elif kind == "ncite":
            out.append(rf"\textcite{{{tok[1:]}}}")
        elif kind == "bold":
            out.append(r"\textbf{" + inline(tok[2:-2]) + "}")
        elif kind == "ital":
            out.append(r"\textit{" + inline(tok[1:-1]) + "}")
        pos = m.end()
    out.append(escape(text[pos:]))
    return "".join(out)


def cited_keys(text: str):
    """All bibliography keys cited in a text string."""
    keys = []
    for m in TOKEN.finditer(text or ""):
        if m.lastgroup == "cite":
            for it in m.group(0)[1:-1].split(";"):
                mm = CITE_ITEM.match(it.strip())
                if mm:
                    keys.append(mm.group(1))
        elif m.lastgroup == "ncite":
            keys.append(m.group(0)[1:])
    return keys


def refs_in(text: str):
    """All (kind, id) cross-references in a text string."""
    return [tuple(m.group(0)[1:-1].split(":", 1)) for m in TOKEN.finditer(text or "")
            if m.lastgroup == "ref"]


def plain(text: str) -> str:
    """Rough plain-text view of inline markup (for word counts / heuristics)."""
    t = re.sub(r"\[@[^\]]+\]", "", text or "")
    t = re.sub(r"\{(fig|tab|eq|app|sec|dwg):[^}]+\}", "0", t)
    return re.sub(r"[*`$]", "", t)
