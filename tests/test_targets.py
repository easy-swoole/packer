"""Routing and cache selection must agree for building, precompiling, and linking."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
import targets


class TargetTests(unittest.TestCase):
    def test_host_and_explicit_target(self):
        for system, machine, native in (("Linux", "x86_64", "linux/amd64"),
                                        ("Linux", "aarch64", "linux/arm64"),
                                        ("Darwin", "arm64", "darwin/arm64")):
            with self.subTest(system=system, machine=machine), patch("platform.system", return_value=system), \
                    patch("platform.machine", return_value=machine):
                self.assertEqual(targets.host_target(), native)
                self.assertFalse(targets.needs_container(native))
                for target in targets.LINUX_TARGETS:
                    self.assertEqual(targets.needs_container(target), target != native)
                if system == "Linux":
                    with self.assertRaisesRegex(ValueError, "Apple Silicon"):
                        targets.needs_container(targets.MAC_TARGET)

    def test_native_and_container_caches(self):
        with patch.dict(os.environ, {"PACKER_DOCKER_CACHE": ""}):
            for target in targets.TARGETS:
                self.assertEqual(targets.cache_dir(target), targets.ROOT / ".build" / target.replace("/", "-"))
        with patch("subprocess.check_output", return_value="test-image"):
            command = targets.container("linux/amd64", ["true"], writing=True)
        self.assertIn("PACKER_DOCKER_CACHE=1", command)
        self.assertTrue(any(arg.endswith(":/packer-cache") for arg in command))
        with patch.dict(os.environ, {"PACKER_DOCKER_CACHE": "1"}):
            self.assertEqual(targets.cache_dir("linux/amd64"), Path("/packer-cache"))

    def test_container_pkg_config_is_independent_of_host(self):
        with patch.dict(os.environ, {"PKG_CONFIG": "/opt/homebrew/bin/pkg-config",
                                     "PACKER_DOCKER_PKG_CONFIG": ""}), \
                patch("subprocess.check_output", return_value="test-image"):
            command = targets.container("linux/arm64", ["true"], writing=True)
            self.assertIn("PKG_CONFIG=pkg-config --static", command)
            with patch.dict(os.environ, {"PACKER_DOCKER_PKG_CONFIG": "custom-pkg --static"}):
                command = targets.container("linux/arm64", ["true"], writing=True)
                self.assertIn("PKG_CONFIG=custom-pkg --static", command)
                volume = targets.volume_name("linux/arm64")
                with patch("subprocess.check_output", side_effect=["image-id", volume]), \
                        patch.dict(os.environ, {"JOBS": "2"}):
                    command = targets.container("linux/arm64", ["true"], opcode_output=Path("/test-output"))
                self.assertIn("PKG_CONFIG=custom-pkg --static", command)
                self.assertIn("JOBS=2", command)
