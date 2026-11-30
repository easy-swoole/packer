"""Inspect the same sealed payload and delivered executable, including an authentication failure."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
from manifest import collect
from payload import read_section, write_payload
from targets import MAC_TARGET, container, host_target, image_name


class ReleaseTests(unittest.TestCase):
    def test_key_and_authentication(self):
        target = host_target()
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            (work / "entry.php").write_text("<?php echo 'verified';")
            config = work / "packer.json"
            config.write_text(json.dumps({"entry": "entry.php", "include": ["entry.php"],
                                          "protect": {"entry.php": "PRIVATE"}}))
            app = work / "app"
            with tempfile.TemporaryFile() as payload:
                runtime = write_payload(payload, collect(config), target, work)
                payload.seek(0)
                read_section(payload, work / "bootstrap")
                read_section(payload, work / "resources")
                trailer_offset = payload.tell()
                archive = json.load(payload)
                record = archive["files"][0]
                key = bytes.fromhex(archive["key"])
                link = [sys.executable, ROOT / "runtime/link-payload", runtime]
                run = [app]
                if target != MAC_TARGET:
                    link = container(target, ["python3", *link[1:]])
                    run = ["docker", "run", "--rm", "--platform", target, "--network=none",
                           "-v", f"{app}:/app:ro", image_name(target), "/app"]
                raw = bytearray(base64.b64decode(record["sealed"]))
                raw[12] ^= 1  # First tag byte follows the 96-bit IV.
                header = bytearray.fromhex(record["aad_header"])
                header[-1] ^= 1  # Change access mode without changing the authentic ciphertext.
                for mutation in ({}, {"sealed": base64.b64encode(raw).decode()}, {"aad_header": header.hex()}):
                    if mutation:
                        archive["files"][0] = {**record, **mutation}
                        payload.seek(trailer_offset)
                        payload.write(json.dumps(archive).encode())
                        payload.truncate()
                    payload.seek(0)
                    with app.open("wb") as out:
                        subprocess.run(link, stdin=payload, stdout=out, env={**os.environ, "PACKER_TARGET": target},
                                       check=True)
                    binary = app.read_bytes()
                    self.assertFalse(key in binary or key.hex().encode() in binary, "embedded raw package key")
                    app.chmod(0o755)
                    result = subprocess.run(run, capture_output=True)
                    if mutation:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(b"Protected file authentication failed", result.stdout + result.stderr)
                        self.assertNotIn(b"verified", result.stdout)
                    else:
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                        self.assertEqual(result.stdout, b"verified")
