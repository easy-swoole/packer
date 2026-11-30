"""Check manifest spelling on both case-sensitive and case-insensitive build hosts."""
import json
import os
from pathlib import Path
import tempfile
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
from manifest import check_spelling, collect


class ManifestPaths(unittest.TestCase):
    def test_case_and_protection(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary).resolve()
            app = project / "App"
            app.mkdir()
            (app / "Order.php").write_text("<?php return 1;")
            (app / "console").write_text("#!php\n<?php echo 1;")
            (app / "readme.md").write_text("Example: <?php echo 1;")
            (app / "custom.tpl").write_text("<?= 1 ?>")
            manifest = project / "packer.json"
            config = {"entry": "App/Order.php", "include": ["App"], "exclude": ["optional"],
                      "protect": {"App": "PRIVATE", "App/custom.tpl": "DECLARATIONS"}}
            manifest.write_text(json.dumps(config))
            protected = collect(manifest).protected
            self.assertEqual(protected, {"App/Order.php": "PRIVATE", "App/console": "PRIVATE",
                                         "App/custom.tpl": "DECLARATIONS"})
            for field, value in [("entry", "App/order.php"), ("include", ["app"]),
                                 ("exclude", ["App/README.md"]), ("protect", {"aPp": "PRIVATE"})]:
                with self.subTest(field=field):
                    manifest.write_text(json.dumps({**config, field: value}))
                    with self.assertRaisesRegex(ValueError, field + " path .*case mismatch"):
                        collect(manifest)
            (app / "link").symlink_to(app / "Order.php")
            manifest.write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError, "symlink"):
                collect(manifest)

    @unittest.skipIf(os.geteuid() == 0, "root can list search-only directories")
    def test_source_through_search_only_ancestor(self):
        with tempfile.TemporaryDirectory() as temporary:
            transit = Path(temporary).resolve() / "transit"
            project = transit / "project"
            project.mkdir(parents=True)
            (project / "Index.php").touch()
            manifest = project / "packer.json"
            manifest.write_text(json.dumps({"entry": "Index.php", "include": ["Index.php"]}))
            transit.chmod(0o111)
            try:
                root = Path(manifest.anchor)
                check_spelling(root, manifest.relative_to(root), "source", {})
                self.assertEqual(collect(manifest).entry, "Index.php")
                with self.assertRaisesRegex(ValueError, "case mismatch"):
                    check_spelling(root, manifest.with_name("PACKER.JSON").relative_to(root), "source", {})
                project.chmod(0o111)
                with self.assertRaises(PermissionError):
                    collect(manifest)
            finally:
                project.chmod(0o700)
                transit.chmod(0o700)

    def test_distinct_case_sensitive_names(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary).resolve()
            (project / "Foo.php").touch()
            if (project / "foo.php").exists():
                self.skipTest("requires a case-sensitive filesystem")
            (project / "foo.php").touch()
            manifest = project / "packer.json"
            config = {"entry": "Foo.php", "include": ["Foo.php", "foo.php"]}
            manifest.write_text(json.dumps(config))
            self.assertEqual(set(collect(manifest).files), set(config["include"]))
            manifest.write_text(json.dumps({**config, "entry": "FOO.php"}))
            with self.assertRaisesRegex(ValueError, "Foo.php, foo.php"):
                collect(manifest)


if __name__ == "__main__":
    unittest.main()
