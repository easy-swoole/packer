"""Compile bundle files using the runtime that will execute them."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from targets import ROOT, runtime_dir


def compile_files(inputs, target, output_dir):
    runtime = runtime_dir(target)
    compiler = runtime / "opcode-php"
    if not compiler.is_file():
        raise ValueError(f"missing matching opcode compiler; run make TARGET={target}")
    digests = []
    with tempfile.TemporaryDirectory(prefix="packer-opcache-") as cache:
        cmd = [compiler, "-n", "-ddisplay_errors=stderr", "-dopcache.enable_cli=1",
               "-dopcache.file_cache_only=1", f"-dopcache.file_cache={cache}",
               "-dopcache.file_update_protection=0", "-dopcache.validate_timestamps=0",
               "-dopcache.optimization_level=0", ROOT / "runtime/opcode/compile.php"]
        for index, (name, path, mode) in enumerate(inputs):
            result = subprocess.run(cmd, input=json.dumps([name, path]).encode(),
                                    stdout=subprocess.PIPE, check=True)
            # PHP 8.4 appends the bundle URI to the system ID in its cache path.
            caches = list(Path(cache).glob("*app:"))
            image = caches[0] / "bundle" / (name + ".bin") if len(caches) == 1 else None
            if image is None or not image.is_file():
                raise ValueError(f"OPcache did not compile {name}")
            # Remove the cache entry before processing another path, e.g. a.php.bin/child.php.
            shutil.move(str(image), output_dir / f"{index}.bin")
            digests.append(result.stdout.decode("ascii").strip())
    return str(runtime), digests


if __name__ == "__main__":
    try:
        print(json.dumps(compile_files(json.load(sys.stdin), os.environ["PACKER_TARGET"], Path(sys.argv[1]))))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"packer: {exc}")
