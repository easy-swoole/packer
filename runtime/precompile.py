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
               "-dopcache.optimization_level=0"]
        for start in range(0, len(inputs), 128):
            batch = inputs[start:start + 128]
            with tempfile.TemporaryDirectory(prefix="packer-queue-", dir=cache) as tmp:
                queue = Path(tmp)
                for i, (name, path, _) in enumerate(batch):
                    (queue / f"{i}.json").write_text(json.dumps([name, path, start + i]))
                subprocess.run([*cmd, f"--repeat={len(batch)}", ROOT / "runtime/opcode/compile.php", queue],
                               stdout=subprocess.DEVNULL, check=True)
                hashes = (queue / "digests").read_text().splitlines()
                if len(hashes) != len(batch):
                    raise ValueError("incomplete opcode compiler output")
                for i in range(start, start + len(batch)):
                    shutil.move(str(queue / f"{i}.bin"), output_dir / f"{i}.bin")
                digests.extend(hashes)
    return str(runtime), digests


if __name__ == "__main__":
    try:
        print(json.dumps(compile_files(json.load(sys.stdin), os.environ["PACKER_TARGET"], Path(sys.argv[1]))))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"packer: {exc}")
