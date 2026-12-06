from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pypdf import PdfReader
import yaml

from rtu_desktop import ROOT, parse, run, sync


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
        with patch("rtu_desktop.subprocess.Popen", side_effect=AssertionError("cache ran TeX")):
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
        with patch("rtu_desktop.subprocess.Popen", wraps=real_popen) as commands:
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
