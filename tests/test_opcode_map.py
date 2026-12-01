"""Check VM mapping, Zend diagnostics and compatibility between embedded images."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
from opcode_map import CONTIGUOUS_RANGES, PINNED_OPCODES, build_opcode_permutation, randomize_opcode_tables

PHP_ZEND = ROOT / "sources/php-8.4.28/Zend"


class OpcodeMapTests(unittest.TestCase):
    def _load_opcodes(self, header: Path) -> tuple[dict[str, int], int]:
        opcodes = {}
        last = None
        for name, value in re.findall(r"^#define\s+(ZEND_[A-Z0-9_]+)\s+(\d+)\s*$", header.read_text(), re.M):
            if name == "ZEND_VM_LAST_OPCODE":
                last = int(value)
            elif not name.startswith("ZEND_VM_"):
                opcodes[name] = int(value)
        assert last is not None
        return opcodes, last

    @unittest.skipUnless((PHP_ZEND / "zend_vm_opcodes.h").is_file(), "requires local php-8.4.28 source")
    def test_permutation_determinism_and_constraints(self):
        opcodes, last = self._load_opcodes(PHP_ZEND / "zend_vm_opcodes.h")
        m1 = build_opcode_permutation(opcodes, last, "seed-alpha")
        m2 = build_opcode_permutation(opcodes, last, "seed-alpha")
        m3 = build_opcode_permutation(opcodes, last, "seed-beta")
        self.assertEqual(m1, m2)
        self.assertNotEqual(m1, m3)
        self.assertEqual(len(m1), last + 1)
        self.assertEqual(set(m1.values()), set(range(last + 1)))
        for name, pinned in PINNED_OPCODES.items():
            self.assertEqual(m1[opcodes[name]], pinned)
        for first_name, last_name in CONTIGUOUS_RANGES:
            start, end = opcodes[first_name], opcodes[last_name]
            mapped = [m1[slot] for slot in range(start, end + 1)]
            self.assertEqual(mapped, list(range(mapped[0], mapped[0] + len(mapped))))

    @unittest.skipUnless((PHP_ZEND / "zend_vm_execute.h").is_file(), "requires local php-8.4.28 source")
    def test_mapped_tables_and_system_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            zend = work / "Zend"
            zend.mkdir()
            for filename in ("zend_vm_opcodes.h", "zend_vm_opcodes.c", "zend_vm_execute.h", "zend_system_id.c"):
                shutil.copyfile(PHP_ZEND / filename, zend / filename)

            orig_opcodes, orig_last = self._load_opcodes(zend / "zend_vm_opcodes.h")
            orig_c = (zend / "zend_vm_opcodes.c").read_text()
            orig_flags = [
                x.strip()
                for x in re.search(r"zend_vm_opcodes_flags\[\d+\]\s*=\s*\{(.*?)\};", orig_c, re.S).group(1).split(",")
                if x.strip()
            ]
            orig_exec = (zend / "zend_vm_execute.h").read_text()
            orig_specs = [
                x.strip()
                for x in re.search(r"static const uint32_t specs\[\]\s*=\s*\{(.*?)\};", orig_exec, re.S).group(1).split(",")
                if x.strip()
            ]

            mapping = randomize_opcode_tables(work, "release-2026")

            new_opcodes, new_last = self._load_opcodes(zend / "zend_vm_opcodes.h")
            self.assertEqual(new_last, orig_last)
            for name, old_id in orig_opcodes.items():
                self.assertEqual(new_opcodes[name], mapping[old_id])

            new_c = (zend / "zend_vm_opcodes.c").read_text()
            names = re.search(r"zend_vm_opcodes_names\[\d+\]\s*=\s*\{(.*?)\};", new_c, re.S).group(1)
            entries = [x.strip() for x in names.split(",") if x.strip()]
            self.assertEqual(len(entries), new_last + 1)
            for name, index in new_opcodes.items():
                self.assertEqual(entries[index], f'"{name}"')
            for slot in set(range(new_last + 1)) - set(new_opcodes.values()):
                self.assertEqual(entries[slot], "NULL")

            digest = hashlib.sha256(bytes(mapping[i] for i in range(orig_last + 1))).hexdigest()
            self.assertIn(digest, (zend / "zend_system_id.c").read_text())
            new_flags = [
                x.strip()
                for x in re.search(r"zend_vm_opcodes_flags\[\d+\]\s*=\s*\{(.*?)\};", new_c, re.S).group(1).split(",")
                if x.strip()
            ]
            self.assertEqual(len(new_flags), len(orig_flags))
            for old_id, flag in enumerate(orig_flags):
                self.assertEqual(new_flags[mapping[old_id]], flag)

            new_exec = (zend / "zend_vm_execute.h").read_text()
            new_specs = [
                x.strip()
                for x in re.search(r"static const uint32_t specs\[\]\s*=\s*\{(.*?)\};", new_exec, re.S).group(1).split(",")
                if x.strip()
            ]
            self.assertEqual(len(new_specs), 256)
            for old_id in range(orig_last + 1):
                self.assertEqual(new_specs[mapping[old_id]], orig_specs[old_id])
            self.assertEqual(new_specs[orig_last + 1 :], orig_specs[orig_last + 1 :])

    def test_other_php_version_rejected_before_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            (work / "sapi/cli").mkdir(parents=True)
            (work / "sapi/cli/php_cli.c").touch()
            (work / "main").mkdir()
            (work / "main/php_version.h").write_text("#define PHP_VERSION_ID 80427\n")
            config = work / "runtime.json"
            config.write_text(json.dumps({"php": "."}))
            for options in (["--opcode"], ["--no-opcode", "--random-opcode"], ["--no-opcode", "--opcode-seed=test"]):
                with self.subTest(options=options):
                    result = subprocess.run([sys.executable, ROOT / "build-runtime", "--target=linux/arm64",
                                             *options, config], capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("require PHP 8.4.28", result.stderr)

    @unittest.skipUnless(sys.platform == "darwin" and os.environ.get("PACKER_TEST_OTHER_VM"),
                         "requires a built native macOS test runtime")
    def test_zend_name_lookup_roundtrip(self):
        runtime = Path(os.environ["PACKER_TEST_OTHER_VM"]).resolve(strict=True)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "names.c"
            source.write_text("""#include "zend.h"
#include "zend_vm_opcodes.h"
int main(void) {
    for (int i = 0; i <= ZEND_VM_LAST_OPCODE; ++i) {
        const char *name = zend_get_opcode_name(i);
        if (name && (!*name || zend_get_opcode_id(name, strlen(name)) != i)) {
            fprintf(stderr, "opcode %d: %s", i, name);
            return 1;
        }
    }
    return 0;
}
""")
            exe = source.with_suffix("")
            subprocess.run(["cc", "-I", runtime, "-I", runtime / "Zend", "-I", runtime / "main",
                            "-I", runtime / "TSRM", source, runtime / "Zend/zend_vm_opcodes.o", "-o", exe], check=True)
            subprocess.run([exe], check=True)

    @unittest.skipUnless(sys.platform == "darwin" and os.environ.get("PACKER_TEST_OTHER_VM"),
                         "requires a second native macOS runtime with the same configuration and a different map")
    def test_embedded_images_are_bound_to_their_vm(self):
        from manifest import collect
        from payload import write_payload
        from targets import MAC_TARGET, runtime_dir

        current = runtime_dir(MAC_TARGET)
        other = Path(os.environ["PACKER_TEST_OTHER_VM"]).resolve(strict=True)
        self.assertNotEqual(current, other)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            (work / "entry.php").write_text("<?php echo 'executed';")
            manifest = work / "packer.json"
            manifest.write_text(json.dumps({"entry": "entry.php", "include": ["entry.php"],
                                            "protect": {"entry.php": "PRIVATE"}}))
            for compiler in (current, other):
                with tempfile.TemporaryFile() as payload:
                    with patch("precompile.runtime_dir", return_value=compiler):
                        self.assertEqual(write_payload(payload, collect(manifest), MAC_TARGET, work), str(compiler))
                    for loader in (current, other):
                        with self.subTest(compiler=compiler.name, loader=loader.name):
                            payload.seek(0)
                            app = work / "probe"
                            with app.open("wb") as binary:
                                subprocess.run([sys.executable, ROOT / "runtime/link-payload", loader], stdin=payload,
                                               stdout=binary, env={**os.environ, "PACKER_TARGET": MAC_TARGET}, check=True)
                            app.chmod(0o755)
                            result = subprocess.run([app], capture_output=True)
                            if loader == compiler:
                                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                                self.assertEqual(result.stdout, b"executed")
                            else:
                                self.assertNotEqual(result.returncode, 0)
                                self.assertIn(b"Invalid or incompatible embedded opcodes", result.stdout + result.stderr)
                                self.assertNotIn(b"executed", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
