"""Exercise Day 7 replay preparation without Docker, PDK files or a network."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools import replay_routing as replay


class ReplayRoutingTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.archive = root / "logs.zip"
        self.out = root / "replay"
        self.cache = root / "cache"
        self.cache.mkdir()
        (root / "src").mkdir()
        (root / "src/mpe.sdc").write_bytes(b"reference constraints")
        self.enterContext(patch.object(replay, "ROOT", root))
        self.enterContext(patch.object(replay, "SDC_SHA256", sha256(b"reference constraints").hexdigest()))
        with ZipFile(self.archive, "w") as zf:
            zf.writestr(replay.ODB_MEMBER, b"post CTS")
            zf.writestr("runs/wokwi/28-odb-applydeftemplate/other.odb", b"wrong stage")
            zf.writestr("../unexpected.tcl", b"untrusted Tcl")
        self.enterContext(patch.object(replay, "ARCHIVE_SHA256", sha256(self.archive.read_bytes()).hexdigest()))
        hashes = {key: sha256(key.encode()).hexdigest() for key in replay.LIBRARIES}
        self.enterContext(patch.object(replay, "LIBRARIES", hashes))
        self.network = self.enterContext(patch.object(replay, "urlopen"))
        for key in hashes:
            (self.cache / Path(key).name).write_bytes(key.encode())

    def test_offline_prepares_only_stage_38_and_known_files(self):
        replay.prepare(self.archive, self.out, self.cache, offline=True)
        self.network.assert_not_called()
        expected = {"38.odb", "mpe.sdc", "replay_routing.tcl"}
        expected.update(Path(key).name for key in replay.LIBRARIES)
        self.assertEqual({p.name for p in self.out.iterdir()}, expected)
        self.assertEqual((self.out / "38.odb").read_bytes(), b"post CTS")
        self.assertFalse((self.out.parent / "unexpected.tcl").exists())
        with self.assertRaises(FileExistsError):
            replay.prepare(self.archive, self.out, self.cache, offline=True)

    def test_wrong_archive_fails_before_reading_zip_or_looking_up_models(self):
        self.archive.write_bytes(b"wrong revision")
        with self.assertRaisesRegex(ValueError, "49122704203"):
            replay.prepare(self.archive, self.out, self.cache)
        self.network.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_reject_changed_constraints(self):
        (replay.ROOT / "src/mpe.sdc").write_bytes(b"different Tcl")
        with self.assertRaisesRegex(ValueError, "mpe.sdc"):
            replay.prepare(self.archive, self.out, self.cache)
        self.network.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_reject_corrupt_cached_or_downloaded_library(self):
        path = next(self.cache.iterdir())
        path.write_bytes(b"wrong revision")
        with self.assertRaisesRegex(ValueError, "library SHA-256"):
            replay.prepare(self.archive, self.out, self.cache)
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            replay.prepare(self.archive, self.out, self.cache, offline=True)
        self.network.assert_not_called()
        self.network.return_value.__enter__.return_value.read.return_value = b"wrong library"
        with self.assertRaisesRegex(ValueError, "library SHA-256"):
            replay.prepare(self.archive, self.out, self.cache)
        self.assertFalse(path.exists())
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
