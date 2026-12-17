import hashlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tools import nasa_archives as nasa


class Reply(io.BytesIO):
    def __init__(self, content, status=200, **headers):
        super().__init__(content)
        self.status = status
        self.headers = headers


class NasaArchivesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.target = self.root / "example.zip"
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("experiment/data/Matlab/RW3.mat", b"matlab fixture")
            archive.writestr("experiment/data/R/RW3.Rda", b"R fixture")
        self.content = stream.getvalue()
        self.spec = nasa.Archive(
            self.target.name,
            len(self.content),
            hashlib.sha256(self.content).hexdigest(),
            ("RW3",),
            entries=2,
        )
        self.partial = self.target.with_suffix(".zip.part")

    def test_verify_alternate_kit_filename_without_network(self):
        (self.root / nasa.KIT_PART_2).write_bytes(self.content)
        with (
            patch.dict(nasa.ARCHIVES, {2: self.spec}),
            patch.object(nasa.urllib.request, "urlopen") as opener,
            patch("sys.stdout", new_callable=io.StringIO) as stdout,
        ):
            self.assertEqual(
                nasa.main(["verify", "--part", "2", "--source-dir", str(self.root)]), 0
            )
        opener.assert_not_called()
        self.assertIn("cells RW3", stdout.getvalue())

    def test_resume_only_appends_correct_byte_range(self):
        self.partial.write_bytes(self.content[:12])
        end = len(self.content) - 1
        response = Reply(self.content[12:], 206, **{"Content-Range": f"bytes 12-{end}/{end + 1}"})
        with patch.object(nasa.urllib.request, "urlopen", return_value=response) as opener:
            nasa.download(self.target, self.spec)
        self.assertEqual(opener.call_args.args[0].get_header("Range"), "bytes=12-")
        self.assertFalse(self.partial.exists())
        self.assertEqual(self.target.read_bytes(), self.content)

    def test_wrong_range_preserves_existing_partial(self):
        self.partial.write_bytes(self.content[:12])
        response = Reply(b"wrong", 206, **{"Content-Range": "bytes 9-13/30"})
        with (
            patch.object(nasa.urllib.request, "urlopen", return_value=response),
            self.assertRaisesRegex(ValueError, "unexpected Content-Range"),
        ):
            nasa.download(self.target, self.spec)
        self.assertEqual(self.partial.read_bytes(), self.content[:12])
        self.assertFalse(self.target.exists())

    def test_bad_checksum_does_not_publish_zip(self):
        corrupted = self.content[:-1] + bytes([self.content[-1] ^ 1])
        with (
            patch.object(nasa.urllib.request, "urlopen", return_value=Reply(corrupted)),
            self.assertRaisesRegex(ValueError, "SHA-256 mismatch"),
        ):
            nasa.download(self.target, self.spec)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.partial.read_bytes(), corrupted)

    def test_completed_partial_verifies_offline(self):
        self.partial.write_bytes(self.content)
        with patch.object(nasa.urllib.request, "urlopen") as opener:
            nasa.download(self.target, self.spec)
        opener.assert_not_called()
        self.assertEqual(self.target.read_bytes(), self.content)
