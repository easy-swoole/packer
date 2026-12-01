"""Exercise cache deletion with disposable native caches and scoped Docker volumes."""
import fcntl
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
import clean
import targets


class CleanTests(unittest.TestCase):
    def test_native_cache_scope_and_repeat(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(targets, "ROOT", Path(tmp).resolve()), \
                patch.object(clean, "needs_container", return_value=False):
            target = targets.host_target()
            cache = targets.cache_dir(target)
            clean.clean(target)
            self.assertFalse(cache.exists())
            cache.mkdir(parents=True)
            sources = targets.ROOT / "sources"
            sources.mkdir()
            other = cache.parent / "other-target"
            other.mkdir()
            (cache / "runtime-not-a-build").mkdir()
            for digit in ("1", "2"):
                work = cache / ("runtime-" + digit * 24)
                work.mkdir()
                (work / "objects").touch()
            (cache / ("runtime-" + "a" * 24)).symlink_to(sources, target_is_directory=True)
            (cache / "runtime.ready").write_text(work.name)
            (cache / "runtime.ready.new").touch()
            clean.clean(target)
            clean.clean(target)
            self.assertEqual({p.name for p in cache.iterdir()}, {"build.lock", "runtime-not-a-build"})
            self.assertTrue(sources.is_dir())
            self.assertTrue(other.is_dir())
            with self.assertRaisesRegex(ValueError, "run make"):
                targets.runtime_dir(target)

    def test_docker_volume_scope(self):
        target = "linux/arm64"
        volume = targets.volume_name(target)
        with patch.object(clean, "needs_container", return_value=True), \
                patch("subprocess.check_output", side_effect=[volume + "\n", ""]), patch("subprocess.run") as run:
            clean.clean(target)
            clean.clean(target)
            run.assert_called_once_with(["docker", "volume", "rm", volume], check=True)

    def test_all_cleans_every_local_target_without_docker(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(targets, "ROOT", Path(tmp).resolve()), \
                patch("shutil.which", return_value=None), patch("subprocess.check_output") as docker:
            markers = []
            for target in targets.TARGETS:
                cache = targets.local_cache_dir(target)
                cache.mkdir(parents=True)
                marker = cache / "runtime.ready"
                marker.touch()
                markers.append(marker)
            clean.clean_all()
            self.assertFalse(any(marker.exists() for marker in markers))
            docker.assert_not_called()

    def test_all_selects_only_current_project_volumes(self):
        volumes = sorted(targets.volume_name(target) for target in targets.LINUX_TARGETS)
        listing = "\n".join([*volumes, volumes[0] + "-other", "database"])
        with patch.object(clean, "clean_directory") as local, patch("shutil.which", return_value="docker"), \
                patch("subprocess.check_output", return_value=listing), patch("subprocess.run") as run:
            clean.clean_all()
            self.assertEqual(local.call_count, len(targets.TARGETS))
            run.assert_called_once_with(["docker", "volume", "rm", *volumes], check=True)

    def test_clean_conflicts_with_native_reader(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(targets, "ROOT", Path(tmp).resolve()), \
                patch.object(clean, "needs_container", return_value=False):
            target = targets.host_target()
            cache = targets.cache_dir(target)
            cache.mkdir(parents=True)
            marker = cache / "runtime.ready"
            marker.touch()

            def nonblocking_lock(directory, mode):
                return targets.lock_cache(directory, mode | fcntl.LOCK_NB)

            with targets.lock_cache(cache, fcntl.LOCK_SH), patch.object(clean, "lock_cache", nonblocking_lock):
                with self.assertRaises(BlockingIOError):
                    clean.clean(target)
                self.assertTrue(marker.exists())
            clean.clean(target)
            self.assertFalse(marker.exists())
