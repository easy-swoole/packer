"""Build targets, cached toolchains, and executable format checks."""
from contextlib import contextmanager
import fcntl
import hashlib
import os
import platform
from pathlib import Path
import re
import subprocess
from typing import Optional, Sequence, Union

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = ROOT / "runtime/Dockerfile"
# Docker platform -> (compiler baseline, GNU readelf machine name).
LINUX_TARGETS = {
    "linux/amd64": ("x86-64", "Advanced Micro Devices X86-64"),
    "linux/arm64": ("armv8-a", "AArch64"),
}
MAC_TARGET = "darwin/arm64"
TARGETS = (*LINUX_TARGETS, MAC_TARGET)
CACHE = Path("/packer-cache")
RUNTIME_ABI = "bundle-resources-5"


def local_cache_dir(target: str) -> Path:
    return ROOT / ".build" / target.replace("/", "-")


def cache_dir(target: str) -> Path:
    if target in LINUX_TARGETS and os.environ.get("PACKER_DOCKER_CACHE") == "1":
        return CACHE
    return local_cache_dir(target)


@contextmanager
def lock_cache(directory: Path, mode: int):
    # The directory itself is stable across builds and can be opened on read-only caches.
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, mode)
        yield
    finally:
        os.close(fd)


def _host_platform() -> str:
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(machine, machine)
    return f"{system}/{arch}"


def needs_container(target: str) -> bool:
    if target == _host_platform():
        return False
    if target == MAC_TARGET:
        raise ValueError(f"{MAC_TARGET} requires an Apple Silicon macOS build host")
    return True


def host_target() -> str:
    target = _host_platform()
    if target not in TARGETS:
        raise ValueError(f"unsupported native target {target}; specify a supported target explicitly")
    return target


def runtime_dir(target: str) -> Path:
    cache = cache_dir(target)
    try:
        name = (cache / "runtime.ready").read_text().strip()
    except FileNotFoundError:
        name = ""
    stamp = cache / name / ".complete"
    if not name or not stamp.is_file() or stamp.read_text().strip() != RUNTIME_ABI:
        raise ValueError(f"missing or outdated runtime for {target}; run make TARGET={target}")
    return cache / name


def image_name(target: str) -> str:
    digest = hashlib.sha256(DOCKERFILE.read_bytes()).hexdigest()[:16]
    arch = target.split("/")[1]
    # Retain the existing amd64 image name for previously built runtimes.
    tag = digest if target == "linux/amd64" else f"{arch}-{digest}"
    return "php-packer-toolchain:" + tag


def prepare_toolchain(target: str) -> None:
    image = image_name(target)
    if subprocess.run(["docker", "image", "inspect", image], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode == 0:
        return
    with DOCKERFILE.open("rb") as recipe:
        subprocess.run(["docker", "build", "--platform", target, "-t", image, "-"],
                       stdin=recipe, check=True)


def volume_name(target: str) -> str:
    arch = target.split("/")[1]
    return f"php-packer-{arch}-" + hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:16]


def container(target: str, args: Sequence[Union[str, Path]], mounts: Sequence[Path] = (),
              writing: bool = False, opcode_output: Optional[Path] = None) -> list[Union[str, Path]]:
    image = image_name(target)
    volume = volume_name(target)
    if not writing:
        # docker run -v would silently create a missing named volume.
        images = subprocess.check_output(["docker", "image", "ls", "-q", image], text=True)
        volumes = subprocess.check_output(["docker", "volume", "ls", "-q", "--filter", f"name=^{volume}$"], text=True)
        if not images.strip() or volume not in volumes.splitlines():
            raise ValueError(f"missing build environment for {target}; run make TARGET={target}")
    cmd = ["docker", "run", "--pull=never", "--rm", "-i", "--platform", target, "--network=none",
           "-e", "PACKER_DOCKER_CACHE=1", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", f"PACKER_TARGET={target}",
           "-v", f"{volume}:{CACHE}" + ("" if writing else ":ro")]
    # Commands refer to tools in the Linux image or mounted build sources.
    cmd.extend(["-e", "PKG_CONFIG=" + (os.environ.get("PACKER_DOCKER_PKG_CONFIG") or "pkg-config --static")])
    for path in sorted({ROOT, *(p for p in mounts if not p.is_relative_to(ROOT))}):
        cmd.extend(["-v", f"{path}:{path}:ro"])
    if opcode_output is not None:
        cmd.extend(["-v", f"{opcode_output}:/packer-output:rw"])
    if writing:
        image_id = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True)
        cmd.extend(["-e", "PACKER_IMAGE_ID=" + image_id.strip()])
    if (writing or opcode_output is not None) and os.environ.get("JOBS"):
        cmd.extend(["-e", "JOBS=" + os.environ["JOBS"]])
    return [*cmd, image, *args]


def verify_executable(path: Path, target: str) -> None:
    def inspect(flag: str) -> str:
        return subprocess.check_output(["readelf", "-W", flag, path], text=True, env={**os.environ, "LC_ALL": "C"})
    if target == MAC_TARGET:
        subprocess.run(["lipo", "-verify_arch", "arm64", path], check=True)
        return
    header = inspect("-h")
    machine = LINUX_TARGETS[target][1]
    if not re.search(r"Class:\s+ELF64", header) or not re.search(r"Machine:\s+" + re.escape(machine) + r"\s*$", header, re.MULTILINE):
        raise ValueError(f"expected an ELF64 executable for {target}")
    if re.search(r"^\s*INTERP\s", inspect("-l"), re.MULTILINE) or "(NEEDED)" in inspect("-d"):
        raise ValueError("executable requires a dynamic loader or shared library")
