"""Remove runtime builds for the selected target."""
import argparse
import fcntl
import re
import shutil
import subprocess
import sys

from targets import LINUX_TARGETS, TARGETS, cache_dir, host_target, local_cache_dir, lock_cache, needs_container, volume_name


def clean_volumes(targets):
    names = {volume_name(target) for target in targets}
    volumes = subprocess.check_output(["docker", "volume", "ls", "-q", "--filter", "name=^php-packer-"], text=True)
    selected = sorted(names.intersection(volumes.splitlines()))
    if selected:
        # Docker refuses to remove a volume mounted by a build or packaging container.
        subprocess.run(["docker", "volume", "rm", *selected], check=True)


def clean_directory(directory):
    if directory != directory.resolve():
        raise ValueError(f"refusing to clean a symlinked runtime cache: {directory}")
    if not directory.exists():
        return
    with lock_cache(directory, fcntl.LOCK_EX), (directory / "build.lock").open("a") as build_lock:
        fcntl.flock(build_lock, fcntl.LOCK_EX)
        for marker in ("runtime.ready", "runtime.ready.new"):
            (directory / marker).unlink(missing_ok=True)
        for item in directory.iterdir():
            if not re.fullmatch(r"runtime-[0-9a-f]{24}", item.name):
                continue
            if item.is_symlink():
                item.unlink()
            elif item.is_dir():
                shutil.rmtree(item)


def clean(target):
    if needs_container(target):
        clean_volumes([target])
    else:
        clean_directory(cache_dir(target))


def clean_all():
    for target in TARGETS:
        clean_directory(local_cache_dir(target))
    print("Local runtime caches cleared.", flush=True)
    if shutil.which("docker") is None:
        print("Docker CLI unavailable; skipped Docker runtime volumes.", file=sys.stderr)
        return
    clean_volumes(LINUX_TARGETS)
    print("Docker runtime caches cleared for this project.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--target", choices=TARGETS)
    selection.add_argument("--all", action="store_true", help="clear all local targets and this project's Docker volumes")
    args = parser.parse_args()
    try:
        if args.all:
            clean_all()
        else:
            target = args.target or host_target()
            clean(target)
            print(f"Runtime cache cleared for {target}. Rebuild with make TARGET={target}.")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"clean: {exc}")
