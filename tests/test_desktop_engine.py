from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pypdf import PdfReader

from rtu_desktop import ROOT, parse, run


class DesktopEngineTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        self.project = base / "Darbs ar atstarpēm"
        self.project.mkdir()
        for filename in ("thesis.yaml", "refs.bib"):
            shutil.copyfile(ROOT / filename, self.project / filename)
        shutil.copytree(ROOT / "figures", self.project / "figures")
        self.request = {
            "path": str(self.project / "thesis.yaml"),
            "workspace": str(base / "preview"),
            "yaml": (ROOT / "thesis.yaml").read_text(encoding="utf-8"),
            "bib": (ROOT / "refs.bib").read_text(encoding="utf-8"),
            "bibPath": "refs.bib",
            "mode": "validate",
        }

    def test_syntax_and_schema_diagnostics(self):
        _, diagnostics = parse("meta: [")
        self.assertEqual(diagnostics[0]["phase"], "yaml")
        self.assertEqual(diagnostics[0]["line"], 1)
        _, diagnostics = parse(self.request["yaml"] + "\nchapters: [{title: Test, content: [{type: raw}]}]\n")
        self.assertEqual(diagnostics[0]["phase"], "schema")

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
        text = "\n".join(page.extract_text() for page in reader.pages)
        self.assertIn("Mērījumu", text)
        warm = {**request, "yaml": request["yaml"].replace("Mērījumu rezultāti", "Mērījumu rādītāji")}
        self.assertNotEqual(warm["yaml"], request["yaml"])
        real_popen = subprocess.Popen
        with patch("rtu_desktop.subprocess.Popen", wraps=real_popen) as commands:
            result = run(warm)
            self.assertTrue(result["pdf"], result["diagnostics"])
            self.assertEqual(commands.call_count, 1)
        exported = run({**request, "mode": "export", "workspace": str(preview.parents[2] / "export")})
        self.assertTrue(exported["pdf"], exported["diagnostics"])
        self.assertTrue((preview.parents[2] / "export/build/ortus/Jānis_Bērziņš_231RDA000.pdf").is_file())
        self.assertEqual((self.project / "thesis.yaml").read_text(encoding="utf-8"), request["yaml"])
