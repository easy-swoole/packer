"""CLI regressions for atomic publication and unambiguous config files."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class OutputTests(unittest.TestCase):
    def test_partial_write_keeps_existing_binary(self):
        executable_output = runpy.run_path(str(ROOT / "packer"))["executable_output"]
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            app.write_bytes(b"previous")
            app.chmod(0o700)
            with self.assertRaises(OSError), executable_output(app, 0o755) as output:
                output.write(b"incomplete binary")
                raise OSError("link interrupted")
            self.assertEqual(app.read_bytes(), b"previous")
            self.assertEqual(app.stat().st_mode & 0o777, 0o700)
            self.assertEqual(list(Path(tmp).iterdir()), [app])

    def test_cli_output_and_overlap(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            source = work / "index.php"
            source.write_text("<?php echo 'hello';")
            app = work / "app"
            cmd = [ROOT / "packer", "-o", app, source]
            result = subprocess.run(cmd, capture_output=True, check=True)
            self.assertEqual(result.stdout, b"")
            self.assertEqual(subprocess.check_output([app]), b"hello")
            app.chmod(0o700)
            subprocess.run(cmd, capture_output=True, check=True)
            self.assertEqual(app.stat().st_mode & 0o777, 0o700)
            # A failure after the linker starts must also preserve the published executable.
            tools = work / "tools"
            tools.mkdir()
            make = tools / "make"
            make.write_text("#!/bin/sh\nexit 23\n")
            make.chmod(0o755)
            before = app.stat()
            failure = subprocess.run(cmd, env={**os.environ, "PATH": str(tools) + os.pathsep + os.environ["PATH"]},
                                     capture_output=True)
            self.assertNotEqual(failure.returncode, 0)
            self.assertTrue(os.path.samestat(before, app.stat()))
            self.assertEqual(list(work.glob(".packer-*")), [])
            manifest = work / "packer.json"
            manifest.write_text('{"entry":"index.php","include":["."]}')
            for dest in (app, manifest, source, work / "future-app"):
                result = subprocess.run([ROOT / "packer", manifest, "-o", dest], capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"output", result.stderr)
            self.assertTrue(os.access(app, os.X_OK))
            self.assertEqual(subprocess.check_output([app]), b"hello")

    def test_duplicate_keys_fail_at_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            config = work / "config.json"
            app = work / "app"
            app.write_bytes(b"previous")
            for args, content, key in [
                ([ROOT / "packer", "-o", app], '{"protect":{"A":"PRIVATE"},"protect":{}}', "protect"),
                ([ROOT / "packer", "-o", app], '{"protect":{"A":"PRIVATE","A":"DECLARATIONS"}}', "A"),
                ([ROOT / "build-runtime"], '{"extensions":{"swoole":{"source":"a","source":"b"}}}', "source"),
            ]:
                with self.subTest(key=key):
                    config.write_text(content)
                    result = subprocess.run([*args, config], capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"duplicate JSON key {key!r}".encode(), result.stderr)
                    self.assertIn(str(config).encode(), result.stderr)
                    self.assertEqual(app.read_bytes(), b"previous")

    def test_missing_output_directory_fails_before_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            config = project / "packer.json"
            config.write_text("invalid manifest")
            directory = project / "missing"
            result = subprocess.run([ROOT / "packer", config, "-o", directory / "app"], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"output directory", result.stderr)
            self.assertIn(str(directory).encode(), result.stderr)
            self.assertFalse(directory.exists())
