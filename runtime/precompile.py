"""Compile bundle files using the runtime that will execute them."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from targets import ROOT, runtime_dir


def compile_files(inputs: list[dict[str, str]], target: str, output_dir: Path) -> dict:
    runtime = runtime_dir(target)
    compiler = runtime / "opcode-php"
    if not compiler.is_file():
        raise ValueError(f"missing matching opcode compiler; run make TARGET={target}")
    digests = {}
    with tempfile.TemporaryDirectory(prefix="packer-opcache-") as cache:
        # Zend includes the internal function table in its image compatibility ID.
        cmd = [compiler, "-n", "-denable_dl=0", "-ddisable_functions=dl", "-ddisplay_errors=stderr", "-dopcache.enable_cli=1",
               "-dopcache.file_cache_only=1", f"-dopcache.file_cache={cache}",
               "-dopcache.file_update_protection=0", "-dopcache.validate_timestamps=0",
               "-dopcache.optimization_level=0"]
        for start in range(0, len(inputs), 128):
            batch = inputs[start:start + 128]
            with tempfile.TemporaryDirectory(prefix="packer-queue-", dir=cache) as tmp:
                queue = Path(tmp)
                for i, record in enumerate(batch):
                    job = {"name": record["name"], "path": record["path"], "number": start + i}
                    (queue / f"{i}.json").write_text(json.dumps(job))
                subprocess.run([*cmd, f"--repeat={len(batch)}", ROOT / "runtime/opcode/compile.php", queue],
                               stdout=subprocess.DEVNULL, check=True)
                receipts = [json.loads(line) for line in (queue / "digests").read_text().splitlines()]
                hashes = {receipt["name"]: receipt["digest"] for receipt in receipts}
                if len(receipts) != len(batch) or hashes.keys() != {item["name"] for item in batch}:
                    raise ValueError("incomplete opcode compiler output")
                for i in range(start, start + len(batch)):
                    shutil.move(str(queue / f"{i}.bin"), output_dir / f"{i}.bin")
                digests.update(hashes)
    return {"runtime": str(runtime), "digests": digests}


if __name__ == "__main__":
    try:
        print(json.dumps(compile_files(json.load(sys.stdin), os.environ["PACKER_TARGET"], Path(sys.argv[1]))))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"packer: {exc}")
