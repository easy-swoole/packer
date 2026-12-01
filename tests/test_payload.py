"""Compatibility checks for the packer/linker wire format."""
import io
import json
import os
import re
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
from manifest import Manifest
from payload import read_section, seal_files, write_payload, write_resources, write_section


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

    def test_missing_host_openssl_is_reported_before_opcode_compilation(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # Exercise the real host preflight with an unavailable OpenSSL function.
            php = shutil.which("php")
            self.assertIsNotNone(php)
            wrapper = work / "php"
            log = work / "php-error"
            wrapper.write_text('#!/bin/sh\nexec "$TEST_PHP" -d disable_functions=openssl_encrypt "$@" 2>"$TEST_LOG"\n')
            wrapper.chmod(0o755)
            manifest = Manifest("a.php", {"a.php": work / "a.php"}, {""}, {}, {"a.php": "PRIVATE"})
            env = {"TEST_PHP": php, "TEST_LOG": str(log), "PATH": str(work) + os.pathsep + os.environ["PATH"]}
            with patch.dict(os.environ, env), \
                    patch("payload.compile_files") as compile_files:
                with self.assertRaises(subprocess.CalledProcessError):
                    seal_files(manifest, "darwin/arm64", work, work)
                compile_files.assert_not_called()
                self.assertIn(b"host PHP CLI with OpenSSL", log.read_bytes())

    def test_plain_payload_requires_no_host_php(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            entry = work / "entry.php"
            entry.write_bytes(b"<?php echo 1;")
            manifest = Manifest("entry.php", {"entry.php": entry}, {""}, {}, {})
            with patch("payload.shutil.which", side_effect=AssertionError("unexpected tool lookup")):
                self.assertIsNone(write_payload(io.BytesIO(), manifest, None, work))

    def test_resource_index_follows_public_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            source = work / "source"
            source.write_bytes(b"actual source")
            view = work / "view"
            view.write_bytes(b"declaration")
            empty = work / "empty"
            empty.touch()
            inputs = {"42": source, "api/订单.php": source, "empty": empty, "private.php": source}
            manifest = Manifest("42", inputs, {"", "api", "unused"}, {}, {})
            stream = io.BytesIO()
            write_resources(stream, manifest, {"api/订单.php": view, "private.php": 13})
            stream.seek(0)
            read_section(stream, work / "bootstrap")
            read_section(stream, work / "resources")
            code = (work / "bootstrap").read_bytes()
            location = re.search(rb"json_decode\(resource_read\(([0-9]+), ([0-9]+)\)", code)
            self.assertIsNotNone(location)
            offset, length = map(int, location.groups())
            raw = (work / "resources").read_bytes()
            self.assertEqual(raw[:offset], b"actual sourcedeclaration")
            self.assertEqual(len(raw), offset + length)
            listing, files = json.loads(raw[offset:])
            self.assertEqual(listing["unused"], [".", ".."])
            self.assertEqual(listing["api"], [".", "..", "订单.php"])
            self.assertEqual(files, {"42": [0, 13], "api/订单.php": [13, 11],
                                     "empty": [24, 0], "private.php": 13})
