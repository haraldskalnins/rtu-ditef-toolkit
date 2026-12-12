# RTU DITEF thesis toolkit (YAML → LaTeX → PDF)

Implements *Studiju noslēguma darba noformēšanas norādījumi* (RTU DITEF, 2025).

| File | Purpose |
|---|---|
| `thesis.yaml` | **Your content + metadata** (sample included, `meta.demo: true`) |
| `refs.bib` | Bibliography (BibTeX/biblatex, UTF-8) |
| `universities/rtu_ditef/rtu.cls` | RTU LaTeX class: page, fonts, headings, captions, lists, TOC, appendices, citations |
| `universities/rtu_ditef/templates/main.tex.j2` | RTU front matter and document skeleton |
| `thesis_build.py` | CLI: `check` / `tex` / `build` / `package` |
| `universities/rtu_ditef/renderer.py`, `thesis_text.py` | RTU rendering and inline syntax |
| `universities/rtu_ditef/validator.py` | RTU rule checks before and after compiling |
| `universities/rtu_ditef/thesis.schema.json` | RTU schema for `thesis.yaml` |
| `universities/rtu_ditef/drawing_frame.tex` | RTU TikZ drawing frame + main title block (sec. 8, A4 / A3) |
| `sample_output.pdf` | Output built from the sample |

## Desktop app

The desktop app edits the YAML thesis and its bibliography in Monaco. Open the repository's `thesis.yaml` to try the sample or create a separate project for your own work. Keep the bibliography, figures, and drawings beside the YAML or in subfolders.

Select **Enable compilation** and confirm the trust prompt for projects you trust. **Auto-preview** rebuilds the PDF from unsaved edits after you pause typing. **Follow cursor** shows the section under the YAML cursor and tracks it when pagination changes. Exporting a PDF or ORTUS files saves pending edits before building.

The editor defaults to a shorter input context to reduce text movement during macOS keyboard composition. Enable **Screen reader** above the editor for Monaco's screen-reader support; it may bring back the movement in WebKit.

Paragraphs in a `content` list may contain an unquoted colon followed by a space. For complex YAML text, including multiple unquoted colons, use a block scalar (`- >-`) or quote the whole paragraph. Figure, table, and other structured blocks still require a `type` field.

To add an image, put the YAML cursor inside a chapter or section's `content` list and select **Add image**. Choose a PNG, JPEG, or PDF. The app copies it into the project's `figures` folder and inserts a figure block at the start of that content list. Edit the caption and refer to the figure from the surrounding text using its generated ID. The image is copied immediately; save the YAML to keep the figure block.

RTU-specific validation, rendering, schema, and LaTeX resources are in `universities/rtu_ditef/`. The application currently selects this profile directly; adding another university requires integration and tests as described in `universities/README.md`.

The engine entry points are `thesis_desktop.py` and `thesis_build.py`. The former `rtu_*.py` entry points have been removed; update any scripts to use the new names.

To create a table, place the YAML cursor inside a `content` list and select **Add table**. Enter the caption, headings, and cells, then insert it. The app saves the data under `tables/` and inserts a CSV-backed table in YAML. Place the cursor inside its YAML block and select **Edit table** to change its cells, or edit the CSV with another application; rebuild the preview to see external changes. Existing tables with inline `columns` and `rows` remain supported. The table ID is a text label used for references; table numbers are assigned automatically.

Unsaved changes are autosaved every five minutes while a project is open. If a file changed outside the app, autosave leaves it untouched; use **Save** to resolve the conflict. Drag the dividers between the outline, editor, and preview to resize them, or focus a divider and use the arrow keys.

Unsaved YAML and bibliography edits are also kept in a local recovery copy. After an unexpected exit, open the same project and choose whether to restore the copy as unsaved edits. Recovery is separate from project files and depends on the app's local storage; keep regular backups.

Select **Visual writing** to edit supported headings and paragraphs without changing the rest of the YAML. Other blocks remain editable in the YAML tab. Select text and use **Bold** or **Italic**; in YAML, write `**bold**` or `*italic*`. Use **Edit table** with the cursor inside a table to change its cells. Inline tables retain their column formatting; add or remove their columns in YAML. Source-specific problems can be selected to jump to the relevant YAML location. Document-wide PDF problems may not have a single source line.

### Run from source

Install Node.js 22.13 or newer, current stable Rust, Python 3.10 or newer, and the operating system dependencies. The editor and inline schema hints can run before Python and TeX are configured. [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/) · [TeX setup](#setup)

Run these commands from the repository root on macOS or Linux.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
cd desktop
npm ci
npm run tauri -- dev
```

Run these commands from the repository root in Windows PowerShell.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PATH = "$(Resolve-Path .venv\Scripts);$env:PATH"
Set-Location desktop
npm ci
npm run tauri -- dev
```

Choose **Typst** in the desktop **Renderer** menu to use it for preview, PDF export, and ORTUS export. LaTeX remains the default. Install Typst 0.15+ and Pandoc 3.14+ on your `PATH` (macOS: `brew install typst pandoc`). Pandoc converts LaTeX equations from the existing YAML.

From the command line, run `python thesis_build.py build --renderer typst` or `python thesis_build.py package --renderer typst`. The build writes `build/thesis.typ` and `build/thesis.pdf`. For raw LaTeX or TeX-only figure blocks, add equivalent Typst markup in a `typst:` field alongside `tex:`. Typst uses its own layout and bibliography engine, so pagination and citation formatting can differ.

The app's **Toolchain** panel checks the engine dependencies and lets you select a Python executable or TeX bin folder. From the same terminal, run `python -c "import yaml, jinja2, pypdf, jsonschema"`, `xelatex --version`, `latexmk -v`, and `biber --version` to check the dependencies manually. On macOS, the standard MacTeX executable folder is `/Library/TeX/texbin`. If Windows does not find the TeX commands after installation, restart PowerShell to refresh its `PATH`.

If a OneDrive checkout reports a Cargo build error such as `Operation not permitted`, put build output in a local directory. On macOS, run `CARGO_TARGET_DIR="$TMPDIR/rtu-ditef-target" npm run tauri -- dev` from `desktop`. If the error persists, run the source checkout from a folder outside OneDrive. Your thesis files can stay in their original folder.

### Build the desktop app manually

From `desktop`, run `npm ci` followed by `npm run tauri -- build -- --locked`. Tauri places the executable and platform bundles under `desktop/src-tauri/target/release/`. To build a portable Windows executable without an installer, use `npm run tauri -- build --no-bundle -- --locked` instead.

The app includes the thesis engine files. Building a PDF also requires Python and TeX; see [Setup](#setup). For distribution, check the [Tauri signing guide](https://v2.tauri.app/distribute/sign/) and test the build on its target platform.

## Setup
Install the Python dependencies:
```
python -m pip install -r requirements.txt
```

Building PDFs needs XeLaTeX, `latexmk`, Biber, `biblatex-iso690`, TeX Gyre fonts, and the LaTeX packages used by `rtu.cls` and `drawing_frame.tex` (including TikZ).

**Ubuntu/Debian**
```
sudo apt install texlive-xetex texlive-latex-extra texlive-pictures texlive-bibtex-extra \
  texlive-lang-european texlive-fonts-recommended biber latexmk fonts-texgyre
```

**macOS**

Full MacTeX includes the required TeX packages. With BasicTeX, install them with TeX Live Manager:
```
sudo tlmgr install collection-xetex collection-latexextra collection-pictures biblatex-iso690 biber latexmk tex-gyre
```
Omit `sudo` if your TeX Live installation is user-owned.

**Windows**

Install TeX Live for Windows, then run in PowerShell (as Administrator for a system-wide installation):
```
tlmgr install collection-xetex collection-latexextra collection-pictures biblatex-iso690 biber latexmk tex-gyre
```
If `tlmgr` is not recognized, open a new terminal or add TeX Live's `bin\windows` directory to `PATH`.

Install **Times New Roman** and **Arial Narrow** on the build machine. Otherwise TeX Gyre Termes / Liberation Sans Narrow are used and the validator warns.

## Use
```
python thesis_build.py check            # content rules only (fast, no LaTeX)
python thesis_build.py build            # validate + compile (2 passes) + PDF checks -> build/thesis.pdf
python thesis_build.py package          # + build/ortus/<Vārds>_<Uzvārds>_<ID>.pdf and ..._Pielikums.pdf (merged drawings)
python thesis_build.py build --strict   # warnings also fail
```
Edit only `thesis.yaml` / `refs.bib`; `build/thesis.tex` is generated.

## YAML cheat sheet
* Text fields: `[@key]` `[@key, 16. lpp.]` `[@a; @b]` → parenthetical citation, `@key` → narrative (`Bērziņš (2021)`),
  `{fig:id}` `{tab:id}` → `1.3.` (write `{fig:x} attēlā` or `({fig:x} att.)`), `{eq:id}` → `(7.1.)` (parentheses included),
  `{app:id}`, `{dwg:id}`, `{sec:id}`; `**bold**`, `*italic*`, `` `code` ``, `$math$`, `~` non-breaking space.
* Blocks (a plain string is a paragraph): `list` (`arabic_paren | letter_paren | arabic_dot | dash | bullet`, nested via `items`),
  `figure`, `table`, `equation` (+`where` legend), `code`, `raw` (raw LaTeX).
* Borrowed figure/table: `source: {mode: adopted|modified, cite: key}` → caption gets *aizgūts no / modificēts no (…)*.
  Borrowed code: same `source` on the code block (added to the intro line).
* Structure: `chapters → sections → sections` (3 levels max). `appendices` (1 = no number, no PIELIKUMI page), `drawings` (list of sheets).
* `meta.citation_style`: `author-year` (preferred) or `numeric` (only if your programme demands it; `bib_style: ieee` optional).
* `meta.language: en` for English-taught programmes.

## What is enforced
**By the class/template (automatic):** A4, margins 3.18/2.54 cm, TNR 12 pt, 1.5 spacing, justified, 1 cm indent, no hyphenation,
page numbers bottom-centre (none on title page, counted from it), heading levels 1–3 (size, case, spacing, numbering), new page per chapter,
no heading at page bottom, figure/table/formula numbering and captions, `kur` legends, list indents, code font, appendix numbering `P2.3.`,
TOC (3 levels, unnumbered sections), title page, completion page, annotation (auto statistics), abstract, abbreviations page,
author-year citations with `&` / `u. c.`, bibliography hanging indent 1 cm, ISO 690 source style.

**By the validator:** 3–5 keywords; annotation ≤ 1 page, introduction 1–2, conclusions 1–3 pages; min/max length;
single subsection/point; sections shorter than ~1/3 page; headings (no final dot, not questions); introduction has aim and tasks;
every figure/table/formula/appendix/drawing referenced, **and referenced before it appears**; no dangling references;
captions (capital, no final dot); borrowed items carry a source; all cited keys exist; unused bibliography entries;
long paragraphs with one citation only at the end (plagiarism pattern 11.1); list punctuation; abbreviation first-use rule; overfull lines; fonts.

## Not automatic (check by hand)
Wording quality and terminology, translating text inside borrowed figures, AI-tool disclosure (add a *generating AI tool* entry
and a screenshot appendix, sec. 11.2), "pages maximally filled", visual inspection of page breaks, qualified e-signature of the PDF.

## Known approximations
* **Source list style:** ISO 690 via `biblatex-iso690` (surnames in capitals, date after authors). The guidelines allow other international
  styles used consistently, but they do **not** reproduce appendix 7 (*LVS ISO 690:2023 adapted*) character for character. A custom `.bbx` is needed for that.
* Line spacing 1.5 is calibrated (`\baselinestretch{1.43}`) to match Word's 1.5 for Times New Roman 12 pt.
* Single appendix: heading shows only "Pielikums" at top right (no number), as no number may be assigned.
* Latvian hyphenation patterns are not needed (hyphenation is disabled).

### Other information

Any pull requests are warmly welcome.
