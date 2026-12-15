"""CVP unit tests — stdlib unittest, no network/Chrome/Concat needed.
Run: python3 -m unittest discover -s tests -v"""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location("cvp", ROOT / "cvp.py")
cvp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cvp)

import research as R  # noqa: E402


class Config(unittest.TestCase):
    def test_defaults(self):
        c = cvp.normalized_config({"assets": [{"id": "a", "seconds": 2}]})
        self.assertEqual((c["width"], c["height"], c["fps"]), (1280, 720, 24))

    def test_valid_forms(self):
        for assets in [[{"id": "intro", "seconds": 5}, {"file": "x.mp4", "source": "raw"}, "chart:8"]]:
            self.assertIsNone(cvp.validate_config({"assets": assets, "width": 640}))
        self.assertEqual([a["kind"] for a in cvp.all_assets(
            {"assets": [{"id": "intro", "seconds": 5}, {"file": "x.mp4", "source": "raw"}]})],
            ["generated", "raw"])

    def test_rejects(self):
        bad = [
            {"assets": []},
            {"assets": [{"id": "a", "seconds": True}]},
            {"assets": [{"id": "../x", "seconds": 1}]},
            {"assets": [{"id": "a", "seconds": 1}, {"id": "a", "seconds": 2}]},
            {"assets": [{"file": "x.mp4", "source": "raw", "seconds": 3}]},
            {"assets": [{"file": "", "source": "raw"}]},
            {"assets": [{"id": "a", "seconds": 1}], "output": "../x.mp4"},
            {"assets": [{"id": "a", "seconds": 1}], "width": True},
            {"assets": [{"id": "a", "seconds": 1}], "narration": ["a.wav", "b.wav", "c.wav"]},
        ]
        for c in bad:
            self.assertIsNotNone(cvp.validate_config(c), c)


class SpecParsing(unittest.TestCase):
    MD = """# My Title

## Research outline
- fact-one: octopus arms taste suckers
- fact-two: octopus neurons arms

## Script
Hello. "A female carries about two thousand suction cups" [V#1]. Done [E].

## Source Links
[#1] https://example.com/a
"""

    def test_parse(self):
        s = cvp.parse_spec_md(self.MD)
        self.assertEqual(s["title"], "My Title")
        self.assertEqual(s["outline"][0], ("fact-one", "octopus arms taste suckers"))
        self.assertIn("[V#1]", s["script"])
        self.assertEqual(s["sources"], [(1, "https://example.com/a")])

    def test_strip_tags(self):
        out = cvp.strip_tags('Hello "quoted text here" [V#1]. World [E].')
        self.assertNotIn("[V#1]", out)
        self.assertNotIn("[E]", out)
        self.assertIn("quoted text here", out)


class ResearchAudit(unittest.TestCase):
    def test_audit_pass_and_fail(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src.txt"
            src.write_text("A female carries about two thousand suction cups along eight arms.\n\n"
                           "Scientists estimate an octopus has around five hundred million neurons.\n")
            v = R.Vault(Path(td) / "v.db")
            R.ingest_path(v, src)
            good = 'Text. "A female carries about two thousand suction cups" [V#1]. More.'
            bad = 'Text. "This sentence is absolutely nowhere in any source" [V#1]. More.'
            self.assertTrue(R.audit_script(good, v)["ok"])
            res = R.audit_script(bad, v)
            self.assertFalse(res["ok"])
            self.assertEqual(res["checked"], 1)
            v.close()

    def test_memory_gate_and_search(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "s.txt"
            src.write_text("Octopus arms taste prey with hundreds of suckers.\n\n"
                           "Octopus neurons concentrate in the arms themselves.\n")
            v = R.Vault(Path(td) / "v.db")
            R.ingest_path(v, src)
            self.assertTrue(v.memory_saturated("octopus suckers taste", 1))
            self.assertFalse(v.memory_saturated("quantum zebra flux", 1))
            v.close()

    def test_preset_mapping(self):
        self.assertEqual(R.preset_for_runtime(60), "short")
        self.assertEqual(R.preset_for_runtime(240), "standard")
        self.assertEqual(R.preset_for_runtime(600), "deep")
        self.assertEqual(R.preset_for_runtime(60, deep=True), "deep")


class Helpers(unittest.TestCase):
    def test_frames_for(self):
        self.assertEqual(cvp.frames_for(2.5, 1), 3)
        self.assertEqual(cvp.frames_for(1, 24), 24)

    def test_parse_generated(self):
        self.assertEqual(cvp.parse_generated("intro:8", 5), ("intro", 8.0))
        self.assertEqual(cvp.parse_generated({"id": "demo"}, 5), ("demo", 5.0))


class DirectorBrief(unittest.TestCase):
    def test_missing_and_complete(self):
        self.assertEqual(cvp.director_brief_missing("# T\n\nno brief"), cvp.DIRECTOR_FIELDS)
        full = "## Director brief\n- Audience: x\n- Tone: y\n- Pacing: z\n- Visual: w\n- Narration: v\n- Thumbnail: u\n\n## Script\nbody"
        self.assertEqual(cvp.director_brief_missing(full), [])
        partial = "## Director brief\n- Audience: x\n\n## Script\nbody"
        self.assertIn("tone", cvp.director_brief_missing(partial))


if __name__ == "__main__":
    unittest.main()


class BundleAndEdl(unittest.TestCase):
    def test_bundle_unknown_key_rejected(self):
        import bundleflow
        errs = bundleflow.validate_bundle(
            {"schema_version": 2, "id": "x", "title": "T", "bogus": 1,
             "catalog": [], "timeline": []}, ROOT / "examples" / "tiny")
        self.assertTrue(any("unknown" in e for e in errs))

    def test_edl_bounds(self):
        import bundleflow
        manifest = {"iv": {"probe": {"duration_s": 14.0}}}
        bundle = {"fps": 24}
        edl = {"segments": [{"segId": "a", "kind": "raw", "ref": "iv",
                             "source_in": 12.0, "source_out": 20.0, "speed": 1}],
               "overlays": []}
        errs, _ = bundleflow.edl_validate(edl, manifest, bundle)
        self.assertTrue(any("outside" in e for e in errs))

    def test_brief_empty_value_missing(self):
        txt = "## Director brief\n- Audience:\n- Tone: x\n- Pacing: y\n- Visual: z\n- Narration: w\n- Thumbnail: v\n"
        self.assertIn("audience", cvp.director_brief_missing(txt))
