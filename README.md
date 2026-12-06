# RTU DITEF thesis toolkit (YAML → LaTeX → PDF)

Implements *Studiju noslēguma darba noformēšanas norādījumi* (RTU DITEF, 2025).

| File | Purpose |
|---|---|
| `thesis.yaml` | **Your content + metadata** (sample included, `meta.demo: true`) |
| `refs.bib` | Bibliography (BibTeX/biblatex, UTF-8) |
| `rtu.cls` | LaTeX class: page, fonts, headings, captions, lists, TOC, appendices, citations |
| `templates/main.tex.j2` | Front matter + document skeleton (title page, completion page, annotation, abstract, TOC ...) |
| `rtu_build.py` | CLI: `check` / `tex` / `build` / `package` |
| `rtu_render.py`, `rtu_text.py` | YAML → LaTeX conversion, inline syntax |
| `rtu_validator.py` | Rule checks LaTeX cannot enforce (before and after compiling) |
| `thesis.schema.json` | Schema for `thesis.yaml` (structure errors are reported first) |
| `drawing_frame.tex` | TikZ drawing frame + main title block (sec. 8, A4 / A3) |
| `sample_output.pdf` | Output built from the sample |

## Desktop app

The desktop app edits the YAML thesis and its bibliography in Monaco. Open the repository's `thesis.yaml` to try the sample or create a separate project for your own work. Keep the bibliography, figures, and drawings beside the YAML or in subfolders.

Select **Enable compilation** and confirm the trust prompt for projects you trust. **Auto-preview** rebuilds the PDF from unsaved edits after you pause typing. **Follow cursor** shows the section under the YAML cursor and tracks it when pagination changes. Exporting a PDF or ORTUS files saves pending edits before building.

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

The app's **Toolchain** panel checks the engine dependencies and lets you select a Python executable or TeX bin folder. From the same terminal, run `python -c "import yaml, jinja2, pypdf, jsonschema"`, `xelatex --version`, `latexmk -v`, and `biber --version` to check the dependencies manually. On macOS, the standard MacTeX executable folder is `/Library/TeX/texbin`. If Windows does not find the TeX commands after installation, restart PowerShell to refresh its `PATH`.

If a OneDrive checkout reports a Cargo build error such as `Operation not permitted`, put build output in a local directory. On macOS, run `CARGO_TARGET_DIR="$TMPDIR/rtu-ditef-target" npm run tauri -- dev` from `desktop`. If the error persists, run the source checkout from a folder outside OneDrive. Your thesis files can stay in their original folder.

### Run a GitHub release

Download the file for your system from [GitHub Releases](https://github.com/haraldskalnins/rtu-ditef-toolkit/releases). Open the Windows x64 `.exe` directly. On macOS, choose the Apple Silicon or Intel `.dmg` and drag the app into Applications. On Linux x64, make the `.AppImage` executable, then run it. Linux normally uses FUSE to mount AppImages. On a system without FUSE, try `./rtu-thesis-editor-linux-x64.AppImage --appimage-extract-and-run`. [Tauri AppImage guide](https://v2.tauri.app/distribute/appimage/)

Windows needs the Microsoft Edge WebView2 Runtime. Recent Windows installations usually have it. [WebView2 setup](https://v2.tauri.app/start/prerequisites/#webview2)

The download contains the desktop app and thesis engine files. Compiling a thesis also needs Python 3.10 or newer, the Python packages below, and TeX. [TeX setup](#setup)

On macOS or Linux, run these commands and select `.venv/bin/python` in **Toolchain**.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install PyYAML Jinja2 pypdf jsonschema
```

On Windows, run these commands in PowerShell and select `.venv\Scripts\python.exe` in **Toolchain**.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install PyYAML Jinja2 pypdf jsonschema
```

### Build a release

GitHub Actions builds the desktop executable and runs Rust tests on macOS, Windows, and Ubuntu 22.04. A separate Ubuntu job runs the Python engine tests, then builds and packages the sample with XeLaTeX.

For a local portable Windows build, run `npm ci` and `npm run tauri -- build --no-bundle -- --locked` from `desktop`. With Cargo's default target directory, the executable is `desktop/src-tauri/target/release/rtu-desktop.exe`.

Push a `desktop-v<version>` tag that matches the version in `desktop/src-tauri/tauri.conf.json`. The release job creates a draft with all four downloads and a SHA-256 checksum file. Test the downloads on their target platforms before publishing the draft.

For macOS distribution, configure the GitHub Actions secrets `APPLE_CERTIFICATE`, `APPLE_CERTIFICATE_PASSWORD`, `APPLE_ID`, `APPLE_PASSWORD`, and `APPLE_TEAM_ID`. Use a Developer ID Application certificate and an app-specific password. With all five secrets unset, the workflow creates ad-hoc signed macOS builds for testing. Publish macOS downloads once the workflow has signed and notarized them. The Windows portable executable is unsigned and can trigger a SmartScreen warning. [Tauri macOS signing guide](https://v2.tauri.app/distribute/sign/macos/)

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
python rtu_build.py check            # content rules only (fast, no LaTeX)
python rtu_build.py build            # validate + compile (2 passes) + PDF checks -> build/thesis.pdf
python rtu_build.py package          # + build/ortus/<Vārds>_<Uzvārds>_<ID>.pdf and ..._Pielikums.pdf (merged drawings)
python rtu_build.py build --strict   # warnings also fail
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
