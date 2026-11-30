"""Check dependency discovery without installing or linking any native libraries."""
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class LinkTests(unittest.TestCase):
    def test_configured_pkg_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "libcrypto.a").touch()
            (work / "protected-index.inc").touch()
            (work / "Makefile").write_text("EXTRA_LIBS = -lssl -lcrypto -lpng16\n")
            probe = work / "pkg-probe"
            probe.write_text('echo "$*" >> "$PROBE_DIR/calls"\n'
                             'if [ "$2" = "--variable=libdir" ]; then echo "$PROBE_DIR"; fi\n')
            loader = ROOT / "runtime/protection/loader.c"
            subprocess.run(["make", "-n", "-f", "Makefile", "-f", ROOT / "runtime/link.mk",
                            "-f", ROOT / "runtime/protection/link.mk", f"PACKER_WORK={work}",
                            f"PACKER_LOADER={loader}", work / "loader.o"], cwd=work, check=True,
                           stdout=subprocess.DEVNULL, env={**os.environ, "PROBE_DIR": str(work),
                                                         "PKG_CONFIG": "sh ./pkg-probe --static"})
            calls = (work / "calls").read_text().splitlines()
            self.assertIn("--static --cflags libcrypto", calls)
            self.assertIn("--static --variable=libdir libcrypto", calls)
            if platform.system() == "Darwin":
                self.assertIn("--static --variable=libdir openssl", calls)
                self.assertIn("--static --variable=libdir libpng", calls)
