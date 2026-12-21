"""Fail-closed regression tests for the offline CMOS5L assembly preview."""

import tempfile
import unittest
from pathlib import Path

from tools.run_density_preview import GLOBAL_MIN, LAYERS, MODEL, PDK, TOP, assess, measure


class DensityPreviewTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.log = self.folder / "density.log"
        self.xml = self.folder / "density.lyrdb"
        self.log.write_text("".join(f"{name}  Density % = 36.25%\n" for name in LAYERS)
                            + "KLayout DRC run for density table completed in 20s\n")
        self.xml.write_text(f"<report-database><top-cell>{MODEL}</top-cell>"
                            "<items/></report-database>")

    def test_missing_wrong_or_incomplete_data(self):
        with self.assertRaises(FileNotFoundError):
            measure(self.folder, MODEL, minimum=True)
        with self.assertRaises(ValueError):
            measure(self.folder, TOP)
        for missing in ("Metal3", "completed in"):
            original = self.log.read_text()
            self.log.write_text(original.replace(missing, "missing"))
            with self.assertRaises(ValueError):
                measure(self.folder, MODEL)
            self.log.write_text(original)
        self.xml.write_text(self.xml.read_text().replace("<items/>", ""))
        with self.assertRaises(ValueError):
            measure(self.folder, MODEL)

    def test_all_marker_categories_count_even_if_klayout_returns_success(self):
        clean = measure(self.folder, MODEL)
        self.assertEqual(clean["percent"]["Metal3"], 36.25)
        items = "".join(f"<item><category>'{rule}'</category></item>"
                        for rule in sorted(GLOBAL_MIN))
        self.xml.write_text(self.xml.read_text().replace("<items/>", f"<items>{items}</items>"))
        found = measure(self.folder, MODEL)
        self.assertEqual(found["markers"], 4)
        self.assertEqual(set(found["categories"]), GLOBAL_MIN)
        self.assertEqual(assess(found, found, clean, clean), "preview passed")
        self.assertEqual(assess(clean, clean, found, clean), "preview failed")

    def test_minimum_drc_and_local_density_are_independent(self):
        clean = measure(self.folder, MODEL)
        (self.folder / f"{PDK}.log").write_text("KLayout DRC run for tables 'main' completed in 3s")
        (self.folder / f"{PDK}.lyrdb").write_text(self.xml.read_text().replace(
            "<items/>", "<items><item><category>'M2Fil.c'</category></item></items>"))
        failure = measure(self.folder, MODEL, minimum=True)
        self.assertEqual(assess(clean, clean, clean, failure), "preview failed")
        local = {"markers": 1, "categories": {"M2Fil.h": 1}}
        for prior in ((local, clean), (clean, local)):
            self.assertIn("unexpected", assess(*prior, clean, clean))


if __name__ == "__main__":
    unittest.main()
