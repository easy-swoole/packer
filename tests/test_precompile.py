"""Verify parallel batch isolation and deterministic output without a PHP build."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
import precompile


class BatchTests(unittest.TestCase):
    def test_concurrent_batches_use_private_caches_and_global_image_numbers(self):
        inputs = [{"name": f"{i}.php", "path": f"/src/{i}.php"} for i in range(5)]
        caches = set()
        concurrent = threading.Barrier(2)

        def compile_queue(command, **kwargs):
            queue = command[-1]
            cache = Path(next(arg.split("=", 1)[1] for arg in command if str(arg).startswith("-dopcache.file_cache=")))
            self.assertEqual(queue.parent, cache)
            caches.add(cache)
            jobs = [json.loads(p.read_text()) for p in sorted(queue.glob("*.json"))]
            if jobs[0]["number"] < 4:
                concurrent.wait(timeout=10)
            with (queue / "digests").open("w") as output:
                for job in jobs:
                    (queue / f"{job['number']}.bin").write_text(job["name"])
                    print(json.dumps({"name": job["name"], "digest": job["path"]}), file=output)

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "opcode-php").touch()
            with patch("precompile.runtime_dir", return_value=work), patch.object(precompile, "BATCH_SIZE", 2), \
                    patch.dict(os.environ, {"JOBS": "2"}), patch("precompile.subprocess.run", side_effect=compile_queue):
                result = precompile.compile_files(inputs, "linux/amd64", work)
            self.assertEqual(len(caches), 3)
            self.assertTrue(all(not p.exists() for p in caches))
            self.assertEqual(result["digests"], {record["name"]: record["path"] for record in inputs})
            for i, record in enumerate(inputs):
                self.assertEqual((work / f"{i}.bin").read_text(), record["name"])

    def test_invalid_jobs(self):
        with tempfile.TemporaryDirectory() as tmp, patch("precompile.runtime_dir", return_value=Path(tmp)):
            (Path(tmp) / "opcode-php").touch()
            for value in ("0", "-1", "auto"):
                with self.subTest(value=value), patch.dict(os.environ, {"JOBS": value}):
                    with self.assertRaisesRegex(ValueError, "JOBS"):
                        precompile.compile_files([], "linux/arm64", Path(tmp))
