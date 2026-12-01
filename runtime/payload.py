"""Stream a framed PHP bootstrap and public resources followed by optional protection metadata."""
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path, PurePosixPath
import shutil
from struct import Struct
import subprocess
import sys
import tempfile
from typing import BinaryIO, Iterator, Optional

from manifest import Manifest, ROOT_EXPRESSIONS
from precompile import compile_files
from targets import ROOT, container, needs_container

SECTION_LENGTH = Struct(">Q")


@contextmanager
def write_section(output: BinaryIO) -> Iterator[None]:
    header = output.tell()
    output.write(SECTION_LENGTH.pack(0))
    yield
    end = output.tell()
    output.seek(header)
    output.write(SECTION_LENGTH.pack(end - header - SECTION_LENGTH.size))
    output.seek(end)


def read_section(source: BinaryIO, dest: Path) -> None:
    header = source.read(SECTION_LENGTH.size)
    if len(header) != SECTION_LENGTH.size:
        raise ValueError("incomplete payload header")
    remaining = SECTION_LENGTH.unpack(header)[0]
    with dest.open("wb") as output:
        while remaining:
            chunk = source.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise ValueError("incomplete payload section")
            output.write(chunk)
            remaining -= len(chunk)


def php_bytes(data: bytes) -> str:
    encoded = base64.b64encode(data).decode("ascii")
    return f"base64_decode('{encoded}')"


def seal_files(manifest: Manifest, opcode_target: Optional[str], project: Path) -> tuple[dict, Optional[str]]:
    inputs = [{"name": name, "path": str(manifest.files[name]), "mode": mode}
              for name, mode in sorted(manifest.protected.items())]
    pinned_runtime = None
    with tempfile.TemporaryDirectory(prefix="packer-images-") as tmp:
        if opcode_target:
            output = Path(tmp).resolve()
            if not needs_container(opcode_target):
                compiled = compile_files(inputs, opcode_target, output)
            else:
                cmd = container(opcode_target, ["python3", ROOT / "runtime/precompile.py", "/packer-output"],
                                mounts=[project], opcode_output=output)
                result = subprocess.run(cmd, input=json.dumps(inputs).encode(), stdout=subprocess.PIPE, check=True)
                compiled = json.loads(result.stdout)
            pinned_runtime = compiled["runtime"]
            digests = compiled["digests"]
            if set(digests) != manifest.protected.keys():
                raise ValueError("incomplete opcode compiler output")
            for index, record in enumerate(inputs):
                record.update(image=str(output / f"{index}.bin"), digest=digests[record["name"]])
        result = subprocess.run(["php", ROOT / "runtime/protection/seal.php"],
                                input=json.dumps({"opcode": opcode_target is not None, "files": inputs}).encode(),
                                stdout=subprocess.PIPE, check=True)
        return json.loads(result.stdout), pinned_runtime


def write_payload(output: BinaryIO, manifest: Manifest, opcode_target: Optional[str], project: Path) -> Optional[str]:
    sealed = None
    pinned_runtime = None
    views = {}
    if manifest.protected:
        sealed, pinned_runtime = seal_files(manifest, opcode_target, project)
        views = {record["name"]: record.pop("view") for record in sealed["files"]}

    # Keep the bootstrap separate from user code. require preserves PHP file semantics.
    code = (ROOT / "runtime/bootstrap.php").read_text().removeprefix("<?php")
    with write_section(output):
        output.write(code.encode())
        children = {"": set()}
        for name in sorted(manifest.files.keys() | manifest.directories):
            path = PurePosixPath(name)
            if name in manifest.directories:
                children.setdefault(name, set())
            while path.parts:
                parent = path.parent
                key = parent.as_posix() if parent.parts else ""
                children.setdefault(key, set()).add(path.name)
                path = parent
        listing = {d: [".", "..", *sorted(names)] for d, names in children.items()}
        output.write(f"Bundle::$directories = json_decode({php_bytes(json.dumps(listing).encode())}, true);\n".encode())
        output.write(b"Bundle::$files = [\n")
        stdout_stat = os.fstat(sys.stdout.fileno())
        resources = []
        size = 0
        for name, path in sorted(manifest.files.items()):
            info = path.stat()
            if os.path.samestat(info, stdout_stat):
                raise ValueError(f"stdout is an included file: {name}")
            output.write(f"{php_bytes(name.encode())} => ".encode())
            view = views.get(name)
            if isinstance(view, int):
                output.write(str(view).encode())
            else:
                data = base64.b64decode(view, validate=True) if view is not None else path
                length = len(data) if isinstance(data, bytes) else info.st_size
                output.write(f"[{size},{length}]".encode())
                resources.append((data, length))
                size += length
            output.write(b",\n")
        output.write(b"];\nstream_wrapper_register('app', Bundle::class);\n")
        for name, origin in manifest.roots.items():
            output.write(f"if (!define('{name}', {ROOT_EXPRESSIONS[origin]})) {{ exit(1); }}\n".encode())
        output.write(b"array_shift($argv); $argc = count($argv);\n")
        output.write(b"$_SERVER['argv'] = $argv; $_SERVER['argc'] = $argc;\n")
        uri = php_bytes(("app://bundle/" + manifest.entry).encode())
        output.write(f"$_SERVER['SCRIPT_FILENAME'] = {uri};\nrequire $_SERVER['SCRIPT_FILENAME'];\n".encode())
        output.write(b"\0")
    with write_section(output):
        for data, length in resources:
            if isinstance(data, bytes):
                output.write(data)
            else:
                start = output.tell()
                with data.open("rb") as source:
                    shutil.copyfileobj(source, output)
                if output.tell() - start != length:
                    raise ValueError(f"file size changed during packaging: {data}")
    if sealed:
        output.write(json.dumps(sealed, separators=(",", ":")).encode())
    return pinned_runtime
