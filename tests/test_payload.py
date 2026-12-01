"""Compatibility checks for the packer/linker wire format."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
from payload import read_section, write_section


class PayloadTests(unittest.TestCase):
    def test_section_format_and_trailer(self):
        output = io.BytesIO()
        with write_section(output):
            output.write(b"A\0B")
        with write_section(output):
            pass
        trailer = b'{"files":[]}'
        output.write(trailer)
        expected = bytes.fromhex("0000000000000003") + b"A\0B" + bytes(8) + trailer
        self.assertEqual(output.getvalue(), expected)
        source = io.BytesIO(expected)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "section"
            read_section(source, dest)
            self.assertEqual(dest.read_bytes(), b"A\0B")
            read_section(source, dest)
            self.assertEqual(dest.read_bytes(), b"")
            self.assertEqual(source.read(), trailer)

    def test_truncated_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            for raw in (bytes(7), bytes.fromhex("0000000000000002") + b"x"):
                with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "incomplete payload"):
                    read_section(io.BytesIO(raw), Path(tmp) / "section")

    def test_sealer_rejects_inconsistent_records(self):
        base = {"name": "entry.php", "path": "unused", "mode": "PRIVATE"}
        for opcode, extra in [(True, {}), (True, {"image": "image"}),
                              (True, {"digest": "hash"}), (False, {"image": "image", "digest": "hash"})]:
            with self.subTest(opcode=opcode, extra=extra), tempfile.TemporaryDirectory() as tmp:
                request = {"opcode": opcode, "files": [{**base, **extra}]}
                result = subprocess.run(["php", ROOT / "runtime/protection/seal.php", tmp],
                                        input=json.dumps(request).encode(), capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b"")
                self.assertIn(b"image and digest", result.stderr)

    def test_protection_fits_memory_limit_smaller_than_total_ciphertext(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            source = work / "test.php"
            source.write_bytes(b"<?php /*" + b"x" * (2 << 20) + b"*/")
            files = [{"path": str(source), "name": f"{i}.php", "mode": "PRIVATE"} for i in range(18)]
            result = subprocess.run(["php", "-d", "memory_limit=32M", ROOT / "runtime/protection/seal.php", work],
                                    input=json.dumps({"opcode": False, "files": files}).encode(),
                                    capture_output=True, check=True)
            records = json.loads(result.stdout)["files"]
            self.assertEqual(len(records), len(files))
            self.assertLess(len(result.stdout), 8192)
            size = (work / "ciphertext").stat().st_size
            self.assertEqual(size, len(files) * (28 + source.stat().st_size))
            self.assertEqual(sum(r["size"] for r in records), size)
