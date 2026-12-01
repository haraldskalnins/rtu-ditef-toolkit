#!/usr/bin/env python3
"""
build_deck.py  --  YAML -> PPTX for the RTU DITEF ITI thesis-defence template.

    python build_deck.py slides.yaml                 # builds the deck
    python build_deck.py slides.yaml --debug-boxes   # red outlines show what the layout engine decided

Requires: python-pptx, PyYAML, Pillow, lxml     (pip install -r requirements.txt)

HOW THE AUTO-LAYOUT WORKS (short version)
-----------------------------------------
1. The content area is read from the template's own layout placeholders (so if
   the template changes, the script follows).
2. Text is *measured* with a real font (Liberation Sans / Arial metrics, via
   Pillow): word-wrap -> line count -> height. That lets the script find the
   largest font size (max..min) at which the text fits a given box.
3. Every media item (image, gallery, table, chart) can "fit" itself into a box
   and report the size it would really occupy:
     image   -> keeps aspect ratio, largest size that fits
     gallery -> tries every row partition, picks the one with biggest total area
     table   -> picks the largest font whose wrapped column widths/rows fit
     chart   -> flexible, aspect clamped to something readable
4. The planner generates candidate arrangements (media right / media left /
   media below / media above, with many column splits), fits text and media in
   each, scores them (media size, text size, penalties) and takes the best.
5. Everything is placed with explicit coordinates; the template's masters,
   logo, colours and slide numbers are untouched.
"""
import argparse
import copy
import csv
import itertools
import os
import re
import sys
from dataclasses import dataclass, field

import yaml
from PIL import Image, ImageFont
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt
from lxml import etree

IN = 914400  # EMU per inch


def emu(inches):
    return Emu(int(round(inches * IN)))


# =============================================================================
# Default configuration (override in the YAML under `settings:`)
# =============================================================================
DEFAULTS = dict(
    template="IT_bakalaura_darba_prezentacijas_veidne.pptx",
    output="prezentacija.pptx",
    font_max=40,          # pt, largest body font the engine will try
    font_min=24,          # pt, smallest acceptable body font (warns below this)
    gap=0.7,              # inches between text and media
    title_max=72,         # pt, template default for slide titles
    title_min=44,
    caption_pt=22,
    table_font_max=36,
    table_font_min=18,
    # layout names inside the template
    layout_title="1_2 Title Slide",
    layout_content="3 Custom Layout",
    layout_two_col="2_3 Custom Layout",
    layout_three_col="1_3 Custom Layout",
        # which template slides are used as prototypes
    proto_title_slide=0,
    proto_thanks_slide={1: 9, 2: 10},   # variant -> index in template
    # Latvian labels for the title slide
    label_author="Darba autors: ",
    label_supervisor="Darba vadītājs: ",
)

LH = 1.05          # line height factor used by the estimator (Arial ~1.15 * 0.9 template spacing + safety)
WIDTH_SAFETY = 0.95
HEIGHT_SAFETY = 1.03


# =============================================================================
# Text measurement
# =============================================================================
class TextMeter:
    """Measures text width with a metric-compatible Arial font."""
    CANDIDATES = {
        False: [
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/Library/Fonts/Arial.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/usr/share/fonts/truetype/msttcorefonts/Arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ],
        True: [
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/Library/Fonts/Arial Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/usr/share/fonts/truetype/msttcorefonts/Arial_Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ],
    }

    def __init__(self):
        self.fonts = {}
        for bold, paths in self.CANDIDATES.items():
            for p in paths:
                if os.path.exists(p):
                    self.fonts[bold] = ImageFont.truetype(p, 1000)
                    break
            else:
                self.fonts[bold] = None
        if self.fonts[False] is None:
            print("WARNING: no Arial-compatible font found; using rough width estimate "
                  "(install Liberation Sans for accurate fitting).", file=sys.stderr)

    def width(self, text, pt, bold=False):
        """Width in inches."""
        f = self.fonts.get(bold) or self.fonts.get(False)
        if f is None:
            em = len(text) * (0.58 if bold else 0.54)
        else:
            em = f.getlength(text) / 1000.0
        return em * pt / 72.0

    def wrap(self, text, pt, avail_in, bold=False):
        """Greedy word wrap -> list of lines. Honors explicit newlines."""
        lines = []
        for raw in text.split("\n"):
            words = raw.split(" ")
            cur = ""
            for w in words:
                trial = w if not cur else cur + " " + w
                if self.width(trial, pt, bold) <= avail_in or not cur:
                    cur = trial
                else:
                    lines.append(cur)
                    cur = w
            lines.append(cur)
        return lines


M = TextMeter()


def strip_markup(s):
    return re.sub(r"\*\*(.+?)\*\*|\*(.+?)\*", lambda m: m.group(1) or m.group(2), s)


def has_bold(s):
    return "**" in s


# =============================================================================
# Text model
# =============================================================================
@dataclass
class Para:
    text: str
    level: int = 0
    bullet: bool = True

    @property
    def plain(self):
        return strip_markup(self.text)


LEVEL_SCALE = {0: 1.0, 1: 0.85, 2: 0.75}
LEVEL_MARL = {0: 0.5, 1: 1.1, 2: 1.7}      # inches (hanging indent for bullets)
LEVEL_SPC = {0: 0.45, 1: 0.25, 2: 0.2}      # space-before as fraction of font size
INSET_V = 0.1


def parse_bullets(items, level=0):
    """YAML list -> [Para]. A nested list/`sub:` belongs to the previous item."""
    out = []
    for it in items or []:
        if isinstance(it, list):
            out += parse_bullets(it, min(level + 1, 2))
        elif isinstance(it, dict):
            out.append(Para(str(it["text"]), level))
            out += parse_bullets(it.get("sub", []), min(level + 1, 2))
        else:
            out.append(Para(str(it), level))
    return out


def para_font(p, f):
    return f * LEVEL_SCALE[p.level]


def text_height(paras, width_in, f):
    """Estimated height (inches) of paragraphs at base font f in a box width_in."""
    h = INSET_V
    for i, p in enumerate(paras):
        fs = para_font(p, f)
        marl = LEVEL_MARL[p.level] if p.bullet else 0
        avail = (width_in - marl) * WIDTH_SAFETY
        n = len(M.wrap(p.plain, fs, avail, has_bold(p.text))) if avail > 0.5 else 99
        if i:
            h += f * LEVEL_SPC[p.level] / 72.0
        h += n * fs * LH / 72.0
    return h * HEIGHT_SAFETY


def fit_font(paras, w, h, fmax, fmin):
    """Largest font in [fmin, fmax] that fits. Returns (font, fits_bool)."""
    f = fmax
    while f >= fmin:
        if text_height(paras, w, f) <= h:
            return f, True
        f -= 1
    return fmin, False


def split_balanced(paras, n=2):
    """Split paragraphs into n columns of similar height, never inside a bullet group."""
    groups = []
    for p in paras:
        if p.level == 0 or not groups:
            groups.append([p])
        else:
            groups[-1].append(p)
    if len(groups) < n:
        return None
    weights = [sum(len(x.plain) + 40 for x in g) for g in groups]
    best, best_cost = None, 1e18
    for cuts in itertools.combinations(range(1, len(groups)), n - 1):
        bounds = (0,) + cuts + (len(groups),)
        sums = [sum(weights[a:b]) for a, b in zip(bounds, bounds[1:])]
        cost = max(sums) - min(sums)
        if cost < best_cost:
            best_cost = cost
            best = [list(itertools.chain(*groups[a:b])) for a, b in zip(bounds, bounds[1:])]
    return best


# =============================================================================
# Media (image / gallery / table / chart) -- each can fit itself to a box
# =============================================================================
@dataclass
class Fit:
    w: float
    h: float             # body height (without caption)
    ch: float = 0.0      # caption height
    quality: float = 0.0 # 0..1
    info: dict = field(default_factory=dict)

    @property
    def total_h(self):
        return self.h + self.ch


class Media:
    caption = None
    cap_pt = 22
    area_target = 100.0   # set by the planner (sq inches considered "big enough")

    def cap_height(self, bw):
        if not self.caption:
            return 0.0
        n = len(M.wrap(self.caption, self.cap_pt, bw * WIDTH_SAFETY))
        return n * self.cap_pt * LH / 72.0 + 0.3

    def area_quality(self, w, h):
        return min(1.0, (w * h) / self.area_target)


class ImageMedia(Media):
    def __init__(self, path, caption=None, alt=None, cap_pt=22):
        if not os.path.exists(path):
            raise FileNotFoundError(f"Image not found: {path}")
        self.path, self.caption, self.alt, self.cap_pt = path, caption, alt, cap_pt
        with Image.open(path) as im:
            self.px, self.py = im.size
        self.aspect = self.px / self.py

    def fit(self, bw, bh):
        ch = self.cap_height(bw)
        ah = bh - ch
        if bw < 1 or ah < 1:
            return None
        w = min(bw, ah * self.aspect)
        h = w / self.aspect
        return Fit(w, h, ch, self.area_quality(w, h), {"ppi": self.px / w})

    def render(self, slide, x, y, fit, cfg):
        pic = slide.shapes.add_picture(self.path, emu(x), emu(y), emu(fit.w), emu(fit.h))
        pic._element.nvPicPr.cNvPr.set("descr", self.alt or self.caption or os.path.basename(self.path))
        if fit.info.get("ppi", 999) < 50:
            warn(f"image '{self.path}' is shown at only {fit.info['ppi']:.0f} px/inch -- may look blurry")
        add_caption(slide, self.caption, x, y + fit.h, max(fit.w, min(fit.w + 8, 10)), self.cap_pt, center_on=fit.w)


class GalleryMedia(Media):
    """Several images packed into rows; picks the partition with the largest total area."""
    def __init__(self, images, cap_pt=20):
        self.items = [ImageMedia(i["path"], i.get("caption"), i.get("alt"), cap_pt) if isinstance(i, dict)
                      else ImageMedia(i, cap_pt=cap_pt) for i in images]
        self.cap_pt = cap_pt
        self.caption = None

    @staticmethod
    def partitions(n):
        for cuts in itertools.product([0, 1], repeat=n - 1):
            rows, cur = [], [0]
            for i, c in enumerate(cuts, 1):
                if c:
                    rows.append(cur)
                    cur = [i]
                else:
                    cur.append(i)
            rows.append(cur)
            yield rows

    def fit(self, bw, bh, gap=0.35):
        best = None
        for rows in self.partitions(len(self.items)):
            if len(rows) > 3:
                continue
            row_h, row_ch = [], []
            for r in rows:
                asp = sum(self.items[i].aspect for i in r)
                h_r = (bw - gap * (len(r) - 1)) / asp
                ch = max(self.items[i].cap_height((bw - gap * (len(r) - 1)) / len(r)) for i in r)
                row_h.append(h_r)
                row_ch.append(ch)
            total = sum(row_h) + sum(row_ch) + gap * (len(rows) - 1)
            s = min(1.0, bh / total) if total else 1
            # when scaling down, only the pictures shrink (captions stay), so solve roughly:
            if s < 1:
                avail_pics = bh - sum(row_ch) - gap * (len(rows) - 1)
                s = max(0.05, avail_pics / sum(row_h))
            rects, y, area, max_w = [], 0.0, 0.0, 0.0
            for r, h_r, ch in zip(rows, row_h, row_ch):
                h_s = h_r * s
                widths = [self.items[i].aspect * h_s for i in r]
                row_w = sum(widths) + gap * (len(r) - 1)
                x = (bw - row_w) / 2
                for i, w_i in zip(r, widths):
                    rects.append((i, x, y, w_i, h_s))
                    area += w_i * h_s
                    x += w_i + gap
                max_w = max(max_w, row_w)
                y += h_s + ch + gap
            used_h = y - gap
            if used_h > bh + 0.01:
                continue
            cand = Fit(bw, used_h, 0.0, self.area_quality(max_w, used_h) * 0.5 + min(1, area / self.area_target) * 0.5,
                       {"rects": rects, "area": area})
            if best is None or area > best.info["area"]:
                best = cand
        return best

    def render(self, slide, x, y, fit, cfg):
        for i, rx, ry, rw, rh in fit.info["rects"]:
            it = self.items[i]
            pic = slide.shapes.add_picture(it.path, emu(x + rx), emu(y + ry), emu(rw), emu(rh))
            pic._element.nvPicPr.cNvPr.set("descr", it.alt or it.caption or os.path.basename(it.path))
            add_caption(slide, it.caption, x + rx, y + ry + rh, max(rw, 4), it.cap_pt, center_on=rw)


class TableMedia(Media):
    def __init__(self, header, rows, caption=None, cfg=None, cap_pt=22):
        self.header = [str(h) for h in header]
        self.rows = [[("" if c is None else str(c)) for c in r] for r in rows]
        for r in self.rows:
            while len(r) < len(self.header):
                r.append("")
        self.caption, self.cap_pt = caption, cap_pt
        self.cfg = cfg
        self.numeric = [all(_is_num(r[j]) for r in self.rows if r[j] != "") for j in range(len(self.header))]

    PAD_X, PAD_Y = 0.2, 0.12

    def _col_widths(self, f, bw):
        n = len(self.header)
        natural, minimum = [], []
        for j in range(n):
            cells = [(self.header[j], True)] + [(r[j], False) for r in self.rows]
            natural.append(max(M.width(strip_markup(c), f, b) for c, b in cells) * 1.06 + 2 * self.PAD_X)
            longest = max(max((M.width(w, f, b) for w in strip_markup(c).split()), default=0) for c, b in cells)
            minimum.append(longest * 1.10 + 2 * self.PAD_X)   # 10% safety: never break a word
        if sum(minimum) > bw * WIDTH_SAFETY:
            return None
        if sum(natural) <= bw:
            scale = min(bw / sum(natural), 1.5)
            return [w * scale for w in natural]
        # distribute: start from minimum, share remaining space by (natural - minimum)
        extra = bw - sum(minimum)
        want = [nat - mn for nat, mn in zip(natural, minimum)]
        tot = sum(want) or 1
        return [mn + extra * w / tot for mn, w in zip(minimum, want)]

    def _heights(self, f, widths):
        hs = []
        for ri, row in enumerate([self.header] + self.rows):
            n = 1
            for j, c in enumerate(row):
                avail = (widths[j] - 2 * self.PAD_X) * WIDTH_SAFETY
                n = max(n, len(M.wrap(strip_markup(c), f, avail, ri == 0)))
            hs.append(n * f * 1.22 / 72.0 + 2 * self.PAD_Y)
        return hs

    def fit(self, bw, bh):
        cfg = self.cfg
        ch = self.cap_height(bw)
        f = cfg["table_font_max"]
        fallback = None
        while f >= cfg["table_font_min"]:
            widths = self._col_widths(f, bw)
            if widths:
                heights = self._heights(f, widths)
                th = sum(heights) * 1.04
                fi = Fit(sum(widths), th, ch, 0.0, {"font": f, "widths": widths, "heights": heights})
                fnorm = (f - cfg["table_font_min"]) / max(1, cfg["table_font_max"] - cfg["table_font_min"])
                fi.quality = 0.7 * fnorm + 0.3 * self.area_quality(fi.w, fi.h)
                if th + ch <= bh:
                    return fi
                fallback = fi
            f -= 1
        if fallback:
            fallback.quality = -1.0   # does not fit even at the smallest font
            return fallback
        return None

    def render(self, slide, x, y, fit, cfg):
        f, widths, heights = fit.info["font"], fit.info["widths"], fit.info["heights"]
        rows, cols = len(self.rows) + 1, len(self.header)
        gf = slide.shapes.add_table(rows, cols, emu(x), emu(y), emu(fit.w), emu(fit.h))
        tbl = gf.table
        # "No Style, No Grid" -> formatting below is the single source of truth
        gf._element.graphic.graphicData.tbl.tblPr.find(qn("a:tableStyleId")).text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
        tbl.first_row, tbl.horz_banding = True, False
        for j, w in enumerate(widths):
            tbl.columns[j].width = emu(w)
        for i, h in enumerate(heights):
            tbl.rows[i].height = emu(h)
        for i, row in enumerate([self.header] + self.rows):
            for j, text in enumerate(row):
                cell = tbl.cell(i, j)
                cell.margin_left = cell.margin_right = emu(self.PAD_X)
                cell.margin_top = cell.margin_bottom = emu(self.PAD_Y)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                cell.fill.solid()
                if i == 0:
                    cell.fill.fore_color.theme_color = MSO_THEME_COLOR.TEXT_2
                elif i % 2 == 0:
                    cell.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1
                    cell.fill.fore_color.brightness = 0.85
                else:
                    cell.fill.fore_color.theme_color = MSO_THEME_COLOR.BACKGROUND_1
                tf = cell.text_frame
                tf.word_wrap = True
                p = tf.paragraphs[0]
                p.alignment = PP_ALIGN.RIGHT if self.numeric[j] else PP_ALIGN.LEFT
                add_runs(p, text, f, bold=(i == 0),
                         color=MSO_THEME_COLOR.BACKGROUND_1 if i == 0 else MSO_THEME_COLOR.TEXT_2)
        add_caption(slide, self.caption, x, y + fit.h, max(fit.w, 8), self.cap_pt, center_on=fit.w)


def _is_num(s):
    try:
        float(s.replace(",", ".").replace("%", "").replace(" ", ""))
        return True
    except ValueError:
        return False


CHART_TYPES = {
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "stacked_column": XL_CHART_TYPE.COLUMN_STACKED,
    "stacked_bar": XL_CHART_TYPE.BAR_STACKED,
    "line": XL_CHART_TYPE.LINE_MARKERS,
    "pie": XL_CHART_TYPE.PIE,
    "doughnut": XL_CHART_TYPE.DOUGHNUT,
}
ACCENTS = [MSO_THEME_COLOR.ACCENT_1, MSO_THEME_COLOR.ACCENT_2, MSO_THEME_COLOR.ACCENT_3,
           MSO_THEME_COLOR.ACCENT_4, MSO_THEME_COLOR.ACCENT_5, MSO_THEME_COLOR.ACCENT_6]


class ChartMedia(Media):
    ASPECT_MIN, ASPECT_MAX = 0.8, 2.2

    def __init__(self, spec, caption=None, cap_pt=22):
        self.spec = spec
        self.caption, self.cap_pt = caption, cap_pt
        if spec.get("type", "column") not in CHART_TYPES:
            raise ValueError(f"chart type must be one of {list(CHART_TYPES)}")

    def fit(self, bw, bh):
        ch = self.cap_height(bw)
        ah = bh - ch
        if bw < 3 or ah < 3:
            return None
        w, h = bw, ah
        if w / h > self.ASPECT_MAX:
            w = h * self.ASPECT_MAX
        elif w / h < self.ASPECT_MIN:
            h = w / self.ASPECT_MIN
        return Fit(w, h, ch, self.area_quality(w, h))

    def render(self, slide, x, y, fit, cfg):
        s = self.spec
        kind = s.get("type", "column")
        cd = CategoryChartData()
        cd.categories = [str(c) for c in s["categories"]]
        series = s["series"]
        if isinstance(series, dict):
            series = [{"name": k, "values": v} for k, v in series.items()]
        for ser in series:
            cd.add_series(str(ser["name"]), ser["values"])
        gf = slide.shapes.add_chart(CHART_TYPES[kind], emu(x), emu(y), emu(fit.w), emu(fit.h), cd)
        ch = gf.chart
        ch.font.size = Pt(cfg.get("chart_font", 24))
        ch.font.color.theme_color = MSO_THEME_COLOR.TEXT_2
        ch.has_title = bool(s.get("title"))
        if s.get("title"):
            ch.chart_title.text_frame.text = s["title"]
            ch.chart_title.text_frame.paragraphs[0].runs[0].font.size = Pt(cfg.get("chart_font", 24) + 4)
        multi = len(series) > 1 or kind in ("pie", "doughnut")
        ch.has_legend = multi
        if multi:
            ch.legend.position = XL_LEGEND_POSITION.BOTTOM
            ch.legend.include_in_layout = False
        plot = ch.plots[0]
        if s.get("labels"):
            plot.has_data_labels = True
            plot.data_labels.font.size = Pt(cfg.get("chart_font", 24) - 2)
            plot.data_labels.show_value = True
        if kind in ("pie", "doughnut"):
            for i, pt in enumerate(plot.series[0].points):
                pt.format.fill.solid()
                pt.format.fill.fore_color.theme_color = ACCENTS[i % 6]
        else:
            for i, ser in enumerate(plot.series):
                col = ACCENTS[i % 6]
                if kind == "line":
                    ser.format.line.color.theme_color = col
                    ser.format.line.width = Pt(4)
                    ser.smooth = False
                else:
                    ser.format.fill.solid()
                    ser.format.fill.fore_color.theme_color = col
            ch.value_axis.major_gridlines.format.line.color.rgb = RGBColor(0xD9, 0xD9, 0xD9)
            if s.get("y_title"):
                ch.value_axis.has_title = True
                ch.value_axis.axis_title.text_frame.text = s["y_title"]
            if s.get("x_title"):
                ch.category_axis.has_title = True
                ch.category_axis.axis_title.text_frame.text = s["x_title"]
        add_caption(slide, self.caption, x, y + fit.h, max(fit.w, 8), self.cap_pt, center_on=fit.w)


# =============================================================================
# Low-level rendering helpers
# =============================================================================
WARNINGS = []


def warn(msg):
    WARNINGS.append(msg)
    print("  ! " + msg, file=sys.stderr)


def add_runs(p, text, size_pt, bold=False, color=None, italic=False):
    """Adds runs to paragraph p, honoring **bold** and *italic* markup."""
    pos = 0
    for m in re.finditer(r"\*\*(.+?)\*\*|\*(.+?)\*", text):
        if m.start() > pos:
            _run(p, text[pos:m.start()], size_pt, bold, italic, color)
        if m.group(1) is not None:
            _run(p, m.group(1), size_pt, True, italic, color)
        else:
            _run(p, m.group(2), size_pt, bold, True, color)
        pos = m.end()
    if pos < len(text) or not p.runs:
        _run(p, text[pos:], size_pt, bold, italic, color)


def _run(p, text, size_pt, bold, italic, color):
    r = p.add_run()
    r.text = text
    r.font.size = Pt(round(size_pt))
    if bold:
        r.font.bold = True
    if italic:
        r.font.italic = True
    if color is not None:
        r.font.color.theme_color = color
    r._r.get_or_add_rPr().set("lang", "lv-LV")


def add_caption(slide, caption, x, y, w, pt, center_on=None):
    if not caption:
        return
    # centre the caption box under the media
    if center_on is not None:
        x = x + (center_on - w) / 2
    tb = slide.shapes.add_textbox(emu(x), emu(y + 0.1), emu(w), emu(0.3 + pt * LH / 72))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = 0
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    add_runs(p, caption, pt, italic=True, color=MSO_THEME_COLOR.TEXT_2)


def place(shape, x, y, w, h):
    shape.left, shape.top, shape.width, shape.height = emu(x), emu(y), emu(w), emu(h)


def fill_text(shape, paras, f, box):
    """Write paragraphs into a (placeholder) shape using explicit geometry and font size."""
    x, y, w, h = box
    place(shape, x, y, w, h)
    tf = shape.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP
    tf.margin_left = 0
    tf.margin_right = 0
    tf.margin_top = emu(INSET_V / 2)
    tf.margin_bottom = emu(INSET_V / 2)
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        pPr = p._p.get_or_add_pPr()
        if para.bullet:
            p.level = para.level
            pPr.set("marL", str(int(LEVEL_MARL[para.level] * IN)))
            pPr.set("indent", str(int(-0.5 * IN)))
        else:
            pPr.set("marL", "0")
            pPr.set("indent", "0")
            etree.SubElement(pPr, qn("a:buNone"))
        p.space_before = Pt(0 if i == 0 else round(f * LEVEL_SPC[para.level]))
        add_runs(p, para.text, para_font(para, f))
    return tf


def set_autofit_off(shape):
    bp = shape.text_frame._txBody.bodyPr
    for tag in ("a:normAutofit", "a:noAutofit", "a:spAutoFit"):
        for el in bp.findall(qn(tag)):
            bp.remove(el)
    etree.SubElement(bp, qn("a:noAutofit"))


def outline(slide, box, color="FF0000"):
    from pptx.enum.shapes import MSO_SHAPE
    x, y, w, h = box
    s = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, emu(x), emu(y), emu(w), emu(h))
    s.fill.background()
    s.line.color.rgb = RGBColor.from_string(color)
    s.line.width = Pt(1.5)
    s.name = "DEBUG box"


def add_slide_number(slide, layout):
    """python-pptx doesn't copy the slide-number placeholder; clone it from the layout."""
    idx = None
    for ph in layout.placeholders:
        if ph.placeholder_format.type is not None and "SLIDE_NUMBER" in str(ph.placeholder_format.type):
            idx = ph.placeholder_format.idx
    if idx is None:
        return
    nid = max([int(e.get("id")) for e in slide.shapes._spTree.iter() if e.tag == qn("p:cNvPr")] + [1]) + 1
    xml = (
        '<p:sp xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        f'<p:nvSpPr><p:cNvPr id="{nid}" name="Slide Number Placeholder"/>'
        '<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        f'<p:nvPr><p:ph type="sldNum" sz="quarter" idx="{idx}"/></p:nvPr></p:nvSpPr><p:spPr/>'
        '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:fld id="{92C92AD0-C727-7F49-AA8F-F1E66B32203C}" type="slidenum">'
        '<a:rPr lang="lv-LV"/><a:t>‹#›</a:t></a:fld><a:endParaRPr lang="lv-LV"/></a:p></p:txBody></p:sp>'
    )
    slide.shapes._spTree.append(etree.fromstring(xml))


# =============================================================================
# The planner -- the "best position" logic
# =============================================================================
@dataclass
class Plan:
    kind: str
    score: float
    text_boxes: list          # [(box, paras)]
    font: float
    media_box: tuple = None   # (x, y, w, h) -- area granted to the media
    media_fit: Fit = None
    media_pos: str = "top"    # vertical alignment of media inside its box: top | middle


def text_score(f, fits, cfg):
    if not fits:
        return -2.0
    return (f - cfg["font_min"]) / max(1, cfg["font_max"] - cfg["font_min"])


def plan_slide(region, paras, columns, media, cfg, position="auto", split=None, forced_font=None):
    """Returns the best Plan for the given text + media within region=(x,y,w,h)."""
    x0, y0, W, H = region
    gap = cfg["gap"]
    fmax, fmin = cfg["font_max"], cfg["font_min"]
    if forced_font:
        fmax = fmin = forced_font

    # ---------- explicit columns -------------
    if columns:
        n = len(columns)
        cw = (W - gap * (n - 1)) / n
        fs = [fit_font(c, cw, H, fmax, fmin) for c in columns]
        f = min(a for a, _ in fs)
        boxes = [((x0 + i * (cw + gap), y0, cw, H), c) for i, c in enumerate(columns)]
        return Plan(f"{n} columns", text_score(f, all(b for _, b in fs), cfg), boxes, f)

    # ---------- text only ----------------------
    if media is None:
        f1, ok1 = fit_font(paras, W, H, fmax, fmin)
        best = Plan("1 column", text_score(f1, ok1, cfg), [((x0, y0, W, H), paras)], f1)
        parts = split_balanced(paras, 2) if len(paras) > 3 else None
        if parts:
            cw = (W - gap) / 2
            fa, oka = fit_font(parts[0], cw, H, fmax, fmin)
            fb, okb = fit_font(parts[1], cw, H, fmax, fmin)
            f2 = min(fa, fb)
            s2 = text_score(f2, oka and okb, cfg) - 0.15       # prefer one column unless 2 clearly helps
            if s2 > best.score:
                best = Plan("2 columns (auto)", s2,
                            [((x0, y0, cw, H), parts[0]), ((x0 + cw + gap, y0, cw, H), parts[1])], f2)
        return best

    media.area_target = 0.45 * W * H

    # ---------- media only ---------------------
    if not paras:
        fit = media.fit(W, H)
        if fit is None:
            raise RuntimeError("media does not fit in the slide")
        return Plan("media only", fit.quality, [], fmax, (x0, y0, W, H), fit, "middle")

    candidates = []

    def score(f, ok, fit):
        return 0.55 * fit.quality + 0.45 * text_score(f, ok, cfg)

    # ---------- side by side ----------------
    if position in ("auto", "right", "left"):
        if split:
            widths = [W * (1 - split) - gap / 2]
        else:
            widths = [W * (0.28 + 0.02 * i) for i in range(0, 21)]  # media column 28%..68%
        for mw in widths:
            fit = media.fit(mw, H)
            if fit is None:
                continue
            tw = W - fit.w - gap                       # text takes whatever the media does not need
            if tw < W * 0.25:
                continue
            f, ok = fit_font(paras, tw, H, fmax, fmin)
            for side in (["right", "left"] if position == "auto" else [position]):
                s = score(f, ok, fit) - (0.01 if side == "left" else 0)
                if side == "right":
                    tbox = (x0, y0, tw, H)
                    mbox = (x0 + tw + gap, y0, fit.w, H)
                else:
                    mbox = (x0, y0, fit.w, H)
                    tbox = (x0 + fit.w + gap, y0, tw, H)
                candidates.append(Plan(f"media {side}", s, [(tbox, paras)], f, mbox, fit, "top"))

    # ---------- stacked ---------------------
    if position in ("auto", "below", "above"):
        f = fmax
        while f >= fmin:
            ht = text_height(paras, W, f)
            rest = H - ht - gap
            if rest >= 0.3 * H:
                fit = media.fit(W, rest)
                if fit:
                    for side in (["below", "above"] if position == "auto" else [position]):
                        s = score(f, True, fit) - (0.01 if side == "above" else 0)
                        if side == "below":
                            tbox = (x0, y0, W, ht)
                            mbox = (x0, y0 + ht + gap, W, rest)
                        else:
                            mbox = (x0, y0, W, rest)
                            tbox = (x0, y0 + rest + gap, W, ht)
                        candidates.append(Plan(f"media {side}", s, [(tbox, paras)], f, mbox, fit, "top"))
            f -= 1

    if not candidates:
        raise RuntimeError("no feasible layout -- shorten the text or use a smaller media item")
    return max(candidates, key=lambda c: c.score)


# =============================================================================
# Slide builders
# =============================================================================
def find_layout(prs, name):
    for l in prs.slide_layouts:
        if l.name == name:
            return l
    raise KeyError(f"layout '{name}' not found in template. Available: {[l.name for l in prs.slide_layouts]}")


def layout_region(layout, body_idx=None):
    """Content area = geometry of the layout's first body/object placeholder (or idx)."""
    for ph in layout.placeholders:
        t = str(ph.placeholder_format.type)
        if body_idx is not None and ph.placeholder_format.idx == body_idx:
            return (ph.left / IN, ph.top / IN, ph.width / IN, ph.height / IN)
    for ph in layout.placeholders:
        t = str(ph.placeholder_format.type)
        if "OBJECT" in t or "BODY" in t:
            return (ph.left / IN, ph.top / IN, ph.width / IN, ph.height / IN)
    raise RuntimeError("no body placeholder in layout " + layout.name)


def layout_title_box(layout):
    for ph in layout.placeholders:
        if "TITLE" in str(ph.placeholder_format.type):
            return (ph.left / IN, ph.top / IN, ph.width / IN, ph.height / IN)


def fit_title(slide, text, title_box, cfg, bold=True, max_lines=2):
    """Sets the title; shrinks the font only when 2 lines at the template size don't fit."""
    _, _, w, h = title_box
    f = cfg["title_max"]
    while f > cfg["title_min"]:
        lines = len(M.wrap(text, f, (w - 0.15) * WIDTH_SAFETY, bold))
        if lines <= max_lines and lines * f * 0.9 * 1.2 / 72 + 0.1 <= h:
            break
        f -= 2
    else:
        warn(f"title too long even at {cfg['title_min']} pt: '{text[:50]}…'")
    tf = slide.shapes.title.text_frame
    tf.text = text
    if f < cfg["title_max"]:
        for r in tf.paragraphs[0].runs:
            r.font.size = Pt(f)
    return f


def media_from_spec(spec, cfg, base_dir):
    def rel(p):
        return p if os.path.isabs(p) else os.path.join(base_dir, p)

    cap = spec.get("caption")
    if "image" in spec:
        im = spec["image"]
        if isinstance(im, dict):
            return ImageMedia(rel(im["path"]), im.get("caption", cap), im.get("alt"))
        return ImageMedia(rel(im), cap, spec.get("alt"))
    if "images" in spec:
        items = []
        for i in spec["images"]:
            if isinstance(i, dict):
                items.append({**i, "path": rel(i["path"])})
            else:
                items.append({"path": rel(i)})
        return GalleryMedia(items)
    if "table" in spec:
        t = spec["table"]
        if isinstance(t, str) or (isinstance(t, dict) and "csv" in t):
            path = rel(t if isinstance(t, str) else t["csv"])
            with open(path, newline="", encoding="utf-8-sig") as fh:
                rows = list(csv.reader(fh, delimiter=(t.get("delimiter", ",") if isinstance(t, dict) else ",")))
            header, body = rows[0], rows[1:]
        else:
            header, body = t["header"], t["rows"]
        return TableMedia(header, body, cap, cfg)
    if "chart" in spec:
        return ChartMedia(spec["chart"], cap)
    return None


def build_content_slide(prs, spec, cfg, base_dir, debug):
    # ---- text model
    paras = []
    if spec.get("text"):                       # plain paragraphs (no bullet) come first
        t = spec["text"]
        t = [t] if isinstance(t, str) else t
        paras += [Para(str(x), 0, bullet=False) for x in t]
    paras += parse_bullets(spec.get("bullets"))
    columns = [parse_bullets(c) for c in spec["columns"]] if spec.get("columns") else None
    media = media_from_spec(spec, cfg, base_dir)
    if columns and media:
        raise ValueError(f"slide '{spec.get('title')}': use either `columns` or a media item, not both")

    # ---- plan first (region = the template's full-width content placeholder) ----
    base_layout = find_layout(prs, cfg["layout_content"])
    region = layout_region(base_layout, 12)
    plan = plan_slide(region, paras, columns, media, cfg,
                      spec.get("position", "auto"), spec.get("split"), spec.get("font_size"))
    title = spec.get("title", "")
    print(f"  [{title[:45]!r}] -> {plan.kind}, body {plan.font:.0f} pt, score {plan.score:.2f}")
    if plan.score < 0 and (paras or columns):
        warn(f"text on slide '{title[:40]}' does not fit at {cfg['font_min']} pt -- shorten it or split the slide")

    # ---- then pick the template layout that has as many text placeholders as the plan needs
    n_text = max(1, len(plan.text_boxes))
    name = {1: "layout_content", 2: "layout_two_col", 3: "layout_three_col"}.get(n_text)
    if not name:
        raise ValueError("at most 3 text columns are supported")
    layout = find_layout(prs, cfg[name])
    slide = prs.slides.add_slide(layout)
    fit_title(slide, title, layout_title_box(layout), cfg)

    # ---- body placeholders (sorted by idx = left-to-right in the template)
    body_phs = sorted((p for p in slide.placeholders if p.placeholder_format.idx != 0),
                      key=lambda p: p.placeholder_format.idx)
    for ph, (box, ps) in zip(body_phs, plan.text_boxes):
        fill_text(ph, ps, plan.font, box)
        if debug:
            set_autofit_off(ph)
            outline(slide, box, "FF0000")
    for ph in body_phs[len(plan.text_boxes):]:      # unused placeholders -> delete
        ph._element.getparent().remove(ph._element)

    # ---- media
    if media and plan.media_fit:
        mx, my, mw, mh = plan.media_box
        fit = plan.media_fit
        x = mx + (mw - fit.w) / 2
        y = my if plan.media_pos == "top" else my + (mh - fit.total_h) / 2
        media.render(slide, x, y, fit, cfg)
        if debug:
            outline(slide, plan.media_box, "0000FF")

    add_slide_number(slide, layout)
    if spec.get("notes"):
        slide.notes_slide.notes_text_frame.text = str(spec["notes"]).strip()
    return slide


# ---- title & thanks slides: edit the template's own slides in place --------
def _set_para_text(p, text):
    runs = p.runs
    if not runs:
        p.add_run().text = text
        return
    runs[0].text = text
    for r in runs[1:]:
        r._r.getparent().remove(r._r)


def edit_title_slide(slide, spec, cfg):
    shapes = {s.shape_id: s for s in slide.shapes}
    for s in slide.shapes:
        if not s.has_text_frame:
            continue
        t = s.text_frame.text
        if s.is_placeholder and "TITLE" in str(s.placeholder_format.type):
            title = spec["title"]
            _, _, w, h = s.left / IN, s.top / IN, s.width / IN, s.height / IN
            f = 80
            while f > 40:
                n = len(M.wrap(title, f, (w - 0.2) * WIDTH_SAFETY, True))
                if n * f * 0.9 * 1.2 / 72 <= h:
                    break
                f -= 2
            _set_para_text(s.text_frame.paragraphs[0], title)
            if f < 80:
                for r in s.text_frame.paragraphs[0].runs:
                    r.font.size = Pt(f)
        elif t.startswith("Darba autors") and spec.get("author"):
            _set_para_text(s.text_frame.paragraphs[0], cfg["label_author"] + spec["author"])
        elif t.startswith("Darba vadītājs") and (spec.get("supervisor") or spec.get("supervisors")):
            sup = spec.get("supervisors") or [spec["supervisor"]]
            _set_para_text(s.text_frame.paragraphs[0], cfg["label_supervisor"] + "; ".join(sup))
        elif "studiju gads" in t and spec.get("year"):
            _set_para_text(s.text_frame.paragraphs[0], spec["year"])
        elif "studiju programma" in t:
            ps = s.text_frame.paragraphs
            if spec.get("programme"):
                _set_para_text(ps[0], spec["programme"])
            if spec.get("institute") and len(ps) > 1:
                _set_para_text(ps[1], spec["institute"])
    if spec.get("notes"):
        slide.notes_slide.notes_text_frame.text = str(spec["notes"]).strip()


def edit_thanks_slide(slide, spec):
    lines = spec.get("text")
    if not lines:
        return
    lines = [lines] if isinstance(lines, str) else lines
    sh = next(s for s in slide.shapes if s.has_text_frame)
    p = sh.text_frame.paragraphs[0]
    # keep first run formatting; separate lines with <a:br/> like the template does
    first = p.runs[0]
    for r in p.runs[1:]:
        r._r.getparent().remove(r._r)
    for br in p._p.findall(qn("a:br")):
        p._p.remove(br)
    first.text = lines[0]
    anchor = first._r
    for ln in lines[1:]:
        br = etree.Element(qn("a:br"))
        anchor.addnext(br)
        r2 = copy.deepcopy(first._r)
        r2.find(qn("a:t")).text = ln
        br.addnext(r2)
        anchor = r2
    if spec.get("notes"):
        slide.notes_slide.notes_text_frame.text = str(spec["notes"]).strip()


# ---- slide list surgery ----------------------------------------------------
def remove_slide(prs, slide):
    lst = prs.slides._sldIdLst
    for sldId in list(lst):
        if prs.part.related_part(sldId.rId) is slide.part:
            prs.part.drop_rel(sldId.rId)
            lst.remove(sldId)
            return


def move_slide_to_end(prs, slide):
    lst = prs.slides._sldIdLst
    for sldId in list(lst):
        if prs.part.related_part(sldId.rId) is slide.part:
            lst.remove(sldId)
            lst.append(sldId)
            return


# =============================================================================
# main
# =============================================================================
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("yaml")
    ap.add_argument("-o", "--output")
    ap.add_argument("-t", "--template")
    ap.add_argument("--debug-boxes", action="store_true",
                    help="outline text (red) and media (blue) areas; disables PowerPoint autofit")
    a = ap.parse_args()

    base_dir = os.path.dirname(os.path.abspath(a.yaml))
    with open(a.yaml, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh)
    cfg = {**DEFAULTS, **(doc.get("settings") or {})}
    if "font" in cfg:                                  # settings: font: {max: 40, min: 24}
        cfg["font_max"] = cfg["font"].get("max", cfg["font_max"])
        cfg["font_min"] = cfg["font"].get("min", cfg["font_min"])
    tpl = a.template or cfg["template"]
    tpl = tpl if os.path.isabs(tpl) or os.path.exists(tpl) else os.path.join(base_dir, tpl)
    out = a.output or cfg["output"]

    if not os.path.isfile(tpl):
        ap.error(
            f"PowerPoint template not found: {tpl}\n"
            "Pass an existing file with --template or set settings.template in the YAML."
        )

    prs = Presentation(tpl)
    originals = list(prs.slides)

    specs = doc["slides"]
    title_spec = next((s for s in specs if s.get("type") == "title"), None)
    thanks_spec = next((s for s in specs if s.get("type") == "thanks"), None)

    # keep the prototype slides we need, drop all other template sample slides
    keep_title = originals[cfg["proto_title_slide"]]
    keep_thanks = None
    if thanks_spec is not None:
        variant = int(thanks_spec.get("variant", 1))
        keep_thanks = originals[cfg["proto_thanks_slide"][variant]]
    for s in originals:
        if s is not keep_title and s is not keep_thanks:
            remove_slide(prs, s)
    if title_spec is None:
        remove_slide(prs, keep_title)
    else:
        edit_title_slide(keep_title, title_spec, cfg)
    if keep_thanks is not None:
        edit_thanks_slide(keep_thanks, thanks_spec)

    print("Building slides:")
    for spec in specs:
        if spec.get("type") in ("title", "thanks"):
            continue
        try:
            build_content_slide(prs, spec, cfg, base_dir, a.debug_boxes)
        except Exception as e:
            print(f"ERROR in slide '{spec.get('title')}': {e}", file=sys.stderr)
            raise
    if keep_thanks is not None:
        move_slide_to_end(prs, keep_thanks)

    # renumber slide parts 1..N in presentation order (kept template slides would otherwise collide)
    from pptx.opc.packuri import PackURI
    for i, sl in enumerate(prs.slides, 1):
        sl.part.partname = PackURI(f"/ppt/slides/slide{i}.xml")
    prs.save(out)
    print(f"\nSaved {out}  ({len(prs.slides)} slides, {len(WARNINGS)} warnings)")


if __name__ == "__main__":
    main()
