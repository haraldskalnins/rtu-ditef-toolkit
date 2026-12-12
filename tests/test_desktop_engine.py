from pathlib import Path
import shutil
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter
import yaml

from thesis_desktop import ROOT, parse, run, sync


class DesktopEngineTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        self.project = base / "Darbs ar atstarpēm"
        self.project.mkdir()
        sample = yaml.safe_load((ROOT / "thesis.yaml").read_text(encoding="utf-8"))
        sample["meta"]["demo"] = True
        source = yaml.safe_dump(sample, allow_unicode=True, sort_keys=False)
        (self.project / "thesis.yaml").write_text(source, encoding="utf-8")
        shutil.copyfile(ROOT / "refs.bib", self.project / "refs.bib")
        shutil.copytree(ROOT / "figures", self.project / "figures")
        self.request = {
            "path": str(self.project / "thesis.yaml"),
            "workspace": str(base / "preview"),
            "yaml": source,
            "bib": (ROOT / "refs.bib").read_text(encoding="utf-8"),
            "bibPath": "refs.bib",
            "mode": "validate",
        }

    def test_syntax_and_schema_diagnostics(self):
        _, diagnostics = parse("meta: [")
        self.assertEqual(diagnostics[0]["phase"], "yaml")
        self.assertEqual(diagnostics[0]["line"], 1)
        _, diagnostics = parse("name: first\nname: duplicate")
        self.assertIn("Duplicate", diagnostics[0]["message"])
        self.assertEqual(diagnostics[0]["line"], 2)
        _, diagnostics = parse("name: &recursive [*recursive]")
        self.assertIn("Recursive", diagnostics[0]["message"])
        amplified = ["a0: &a0 [one, two]"]
        amplified += [f"a{i}: &a{i} [*a{i - 1}, *a{i - 1}]" for i in range(1, 21)]
        _, diagnostics = parse("\n".join(amplified))
        self.assertIn("too large", diagnostics[0]["message"])
        sample = yaml.safe_load(self.request["yaml"])
        sample["chapters"] = [{"title": "Test", "content": [{"type": "raw"}]}]
        _, diagnostics = parse(yaml.safe_dump(sample))
        self.assertEqual(diagnostics[0]["phase"], "schema")

    def test_unquoted_colon_in_content_is_paragraph(self):
        sample = yaml.safe_load(self.request["yaml"])
        sample["appendices"] = [{"id": "a", "title": "A", "content": ["PLACEHOLDER"]}]
        source = yaml.safe_dump(sample, allow_unicode=True).replace('PLACEHOLDER', 'Man patīk: "rakstīt"')
        data, diagnostics = parse(source)
        self.assertFalse(any(item["phase"] == "schema" for item in diagnostics))
        self.assertEqual(data["appendices"][0]["content"][0], 'Man patīk: "rakstīt"')
        source = source.replace('- Man patīk: "rakstīt"', '- caption: Attēls')
        _, diagnostics = parse(source)
        self.assertTrue(any(item["phase"] == "schema" for item in diagnostics))

    def test_numeric_table_id_has_actionable_diagnostic(self):
        sample = yaml.safe_load(self.request["yaml"])
        sample["introduction"]["content"] = [{"type": "table", "id": 1.1, "caption": "Test", "columns": [{"title": "Value"}], "rows": [["1"]]}]
        _, diagnostics = parse(yaml.safe_dump(sample, allow_unicode=True))
        diagnostic = next(item for item in diagnostics if "ID must be text" in item["message"])
        self.assertGreater(diagnostic["line"], 1)

    def test_csv_table_is_read_from_project_and_validated(self):
        sample = yaml.safe_load(self.request["yaml"])
        sample["introduction"]["content"] = ["Skatīt {tab:measurements} tabulā.", {"type": "table", "id": "measurements", "caption": "Measurements", "csv": "tables/data.csv"}]
        table = self.project / "tables/data.csv"
        table.parent.mkdir()
        table.write_text('Length,Temperature\n10,"20,5"\n', encoding="utf-8")
        request = {**self.request, "yaml": yaml.safe_dump(sample, allow_unicode=True)}
        self.assertFalse(any(item["severity"] == "error" for item in run(request)["diagnostics"]))
        table.write_text('Length,Temperature\n10\n', encoding="utf-8")
        problem = next(item for item in run(request)["diagnostics"] if "heading count" in item["message"])
        self.assertGreater(problem["line"], 1)
        sample["introduction"]["content"][1]["csv"] = "../outside.csv"
        request["yaml"] = yaml.safe_dump(sample, allow_unicode=True)
        self.assertTrue(any("project-relative" in item["message"] for item in run(request)["diagnostics"]))

    @unittest.skipUnless(all(shutil.which(x) for x in ("xelatex", "latexmk", "biber")), "TeX unavailable")
    def test_csv_changes_update_preview(self):
        sample = yaml.safe_load(self.request["yaml"])
        sample["introduction"]["content"] += ["Skatīt {tab:csvtest} tabulā.", {"type": "table", "id": "csvtest", "caption": "CSV tabula", "csv": "tables/data.csv"}]
        path = self.project / "tables/data.csv"
        path.parent.mkdir()
        path.write_text("Vērtība\nPirmais\n", encoding="utf-8")
        request = {**self.request, "yaml": yaml.safe_dump(sample, allow_unicode=True), "mode": "preview"}
        result = run(request)
        self.assertTrue(result["pdf"], result["diagnostics"])
        pdf = Path(request["workspace"]) / "build/thesis.pdf"
        self.assertIn("Pirmais", " ".join(page.extract_text() for page in PdfReader(pdf).pages))
        path.write_text("Vērtība\nOtrais\n", encoding="utf-8")
        result = run(request)
        self.assertTrue(result["pdf"], result["diagnostics"])
        self.assertIn("Otrais", " ".join(page.extract_text() for page in PdfReader(pdf).pages))

    @unittest.skipUnless(all(shutil.which(x) for x in ("typst", "pandoc")), "Typst tools unavailable")
    def test_typst_preview_and_ortus_export(self):
        sample = yaml.safe_load(self.request["yaml"])
        sample["drawings"][0]["file"] = "scheme.pdf"
        drawing = PdfWriter()
        drawing.add_blank_page(width=595, height=842)
        drawing.write(self.project / "scheme.pdf")
        request = {**self.request, "mode": "preview", "renderer": "typst",
                   "yaml": yaml.safe_dump(sample, allow_unicode=True)}
        result = run(request)
        self.assertTrue(result["pdf"], result["diagnostics"])
        build = Path(request["workspace"]) / "build"
        pdf = PdfReader(build / "thesis.pdf")
        pages = " ".join(page.extract_text() for page in pdf.pages)
        self.assertIn("Temperatūras izmaiņas", pages)
        self.assertIn("Typst", str(pdf.metadata["/Creator"]))
        self.assertIn("rtu-follow-chapters-0-0", pdf.named_destinations)
        self.assertIn("rtu-follow-drawings-0", pdf.named_destinations)
        result = run({**request, "mode": "export", "packageOrtus": True})
        self.assertTrue(result["pdf"], result["diagnostics"])
        self.assertEqual(len(list((build / "ortus").glob("*.pdf"))), 2)

    @unittest.skipUnless(all(shutil.which(x) for x in ("typst", "pandoc")), "Typst tools unavailable")
    def test_typst_watcher_reuses_process_and_recovers_from_errors(self):
        from thesis_typst import TypstWatcher

        watcher = TypstWatcher()
        self.addCleanup(watcher.close)
        request = {**self.request, "mode": "preview", "renderer": "typst"}
        result = run(request, watcher)
        self.assertTrue(result["pdf"], result["diagnostics"])
        pid = watcher.process.pid
        changed = {**request, "yaml": request["yaml"].replace("Mērījumu rezultāti", "Mērījumu rādītāji")}
        result = run(changed, watcher)
        self.assertTrue(result["pdf"], result["diagnostics"])
        self.assertEqual(watcher.process.pid, pid)
        pdf = PdfReader(Path(request["workspace"]) / "build/thesis.pdf")
        self.assertIn("Mērījumu rādītāji", " ".join(page.extract_text() for page in pdf.pages))
        sample = yaml.safe_load(changed["yaml"])
        sample["introduction"]["content"].append({"type": "raw", "tex": "x", "typst": "#unknown()"})
        broken = {**changed, "yaml": yaml.safe_dump(sample, allow_unicode=True)}
        result = run(broken, watcher)
        self.assertFalse(result["pdf"])
        self.assertTrue(any("unknown" in item["message"] for item in result["diagnostics"]))
        result = run(changed, watcher)
        self.assertTrue(result["pdf"], result["diagnostics"])
        self.assertEqual(watcher.process.pid, pid)

    @unittest.skipUnless(all(shutil.which(x) for x in ("typst", "pandoc")), "Typst tools unavailable")
    def test_typst_watch_server_accepts_multiple_previews(self):
        request = {**self.request, "mode": "preview", "renderer": "typst"}
        process = subprocess.Popen(
            [sys.executable, str(ROOT / "thesis_desktop.py"), "--watch-server"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            for title in ("Mērījumu rezultāti", "Mērījumu rādītāji"):
                request["yaml"] = self.request["yaml"].replace("Mērījumu rezultāti", title)
                process.stdin.write(json.dumps(request) + "\n")
                process.stdin.flush()
                result = json.loads(process.stdout.readline())
                self.assertTrue(result["pdf"], result["diagnostics"])
            process.stdin.close()
            self.assertEqual(process.wait(timeout=10), 0)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()
            process.stderr.close()

    def test_inspect_partial_or_invalid_yaml(self):
        for source, expected in [
            ("meta: {bibliography: papers/references.bib}", "papers/references.bib"),
            ("meta: [", None),
            ("meta: {bibliography: .}", None),
        ]:
            with self.subTest(source=source):
                result = run({**self.request, "mode": "inspect", "yaml": source})
                self.assertEqual(result, {"bibPath": expected})

    def test_stage_tracks_explicit_assets_and_file_directory_changes(self):
        drafts = self.project / ".assets"
        drafts.mkdir()
        (drafts / "diagram.pdf").write_bytes(b"selected asset")
        (drafts / "private.pdf").write_bytes(b"excluded file")
        switched = self.project / "switched"
        switched.mkdir()
        (switched / "old").write_bytes(b"old file")
        stage = Path(self.request["workspace"])
        assets = {"refs.bib", ".assets/diagram.pdf"}
        initial = sync(self.project, stage, self.project / "thesis.yaml", "./refs.bib", assets, self.request)
        self.assertEqual((stage / ".assets/diagram.pdf").read_bytes(), b"selected asset")
        self.assertFalse((stage / ".assets/private.pdf").exists())
        (switched / "old").unlink()
        switched.rmdir()
        switched.write_bytes(b"new file")
        current = sync(self.project, stage, self.project / "thesis.yaml", "./refs.bib", assets, self.request)
        self.assertNotEqual(initial, current)
        self.assertEqual((stage / "switched").read_bytes(), b"new file")
        switched.unlink()
        switched.mkdir()
        (switched / "new").write_bytes(b"moved file")
        sync(self.project, stage, self.project / "thesis.yaml", "./refs.bib", assets, self.request)
        self.assertEqual((stage / "switched/new").read_bytes(), b"moved file")

    def test_validation_reads_unsaved_bibliography(self):
        self.assertFalse(any(i["severity"] == "error" for i in run(self.request)["diagnostics"]))
        result = run({**self.request, "bib": ""})
        self.assertTrue(any("is not in the bibliography file" in i["message"]
                            for i in result["diagnostics"]))
        self.assertEqual((self.project / "refs.bib").read_text(encoding="utf-8"), self.request["bib"])

    @unittest.skipUnless(all(shutil.which(x) for x in ("xelatex", "latexmk", "biber")), "TeX unavailable")
    def test_preview_cache_and_export(self):
        request = {**self.request, "mode": "preview"}
        result = run(request)
        self.assertTrue(result["pdf"], result["diagnostics"])
        with patch("thesis_desktop.subprocess.Popen", side_effect=AssertionError("cache ran TeX")):
            self.assertTrue(run(request)["pdf"])
        preview = Path(request["workspace"]) / "build/thesis.pdf"
        reader = PdfReader(preview)
        destinations = reader.named_destinations
        for anchor in ("meta", "annotation", "introduction", "chapters-0",
                       "chapters-1-0", "conclusions", "appendices", "appendices-0"):
            self.assertIn(f"rtu-follow-{anchor}", destinations)
        self.assertEqual(reader.get_destination_page_number(destinations["rtu-follow-meta"]), 0)
        section_page = reader.get_destination_page_number(destinations["rtu-follow-chapters-1-0"])
        self.assertIn("Mērījumu rezultāti", reader.pages[section_page].extract_text())
        text = "\n".join(page.extract_text() for page in reader.pages)
        self.assertIn("Mērījumu", text)
        warm = {**request, "yaml": request["yaml"].replace("Mērījumu rezultāti", "Mērījumu rādītāji")}
        self.assertNotEqual(warm["yaml"], request["yaml"])
        real_popen = subprocess.Popen
        with patch("thesis_desktop.subprocess.Popen", wraps=real_popen) as commands:
            result = run(warm)
            self.assertTrue(result["pdf"], result["diagnostics"])
            self.assertEqual(commands.call_count, 1)
        document = yaml.safe_load(request["yaml"])
        document["chapters"][0].setdefault("content", []).append({"type": "raw", "tex": r"\clearpage\null\clearpage"})
        reflowed = run({**request, "yaml": yaml.safe_dump(document, allow_unicode=True)})
        self.assertTrue(reflowed["pdf"], reflowed["diagnostics"])
        changed = PdfReader(preview)
        moved_section = changed.named_destinations["rtu-follow-chapters-1-0"]
        self.assertGreater(changed.get_destination_page_number(moved_section), section_page)
        exported = run({**request, "mode": "export", "workspace": str(preview.parents[2] / "export")})
        self.assertTrue(exported["pdf"], exported["diagnostics"])
        self.assertTrue((preview.parents[2] / "export/build/ortus/Jānis_Bērziņš_231RDA000.pdf").is_file())
        self.assertEqual((self.project / "thesis.yaml").read_text(encoding="utf-8"), request["yaml"])
