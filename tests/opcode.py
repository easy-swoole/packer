"""Run after make TARGET=... and installing runtime/protection's Composer dependencies."""
import argparse
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
packer = runpy.run_path(str(ROOT / "packer"))
parser = argparse.ArgumentParser()
parser.add_argument("--target", choices=packer["TARGETS"], default=packer["host_target"]())
target = parser.parse_args().target
CHECK_IMAGE = r"""
[$record, $key] = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
$raw = base64_decode($record['sealed'], true);
$aad = 'PACKER-OPCODE1/' . $record['mode'] . '/app://bundle/' . $record['name'];
$image = openssl_decrypt(substr($raw, 28), 'aes-256-gcm', hex2bin($key), OPENSSL_RAW_DATA,
                         substr($raw, 0, 12), substr($raw, 12, 16), $aad);
exit(is_string($image) && str_starts_with($image, "OPCACHE\0")
     && !str_contains($image, 'opcode-source-only-marker')
     && !str_contains($image, '$multiply = static fn(int $n)') ? 0 : 1);
"""

with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp).resolve()
    project = work / "project"
    shutil.copytree(ROOT / "tests/protection", project)
    controller = project / "App/Controllers/Order.php"
    controller.write_text(controller.read_text().replace("$multiply =", "/* opcode-source-only-marker */ $multiply ="))
    shutil.copy(ROOT / "runtime/protection/vendor/composer/ClassLoader.php", project)
    entry = project / "entry.php"
    entry.write_text(entry.read_text().replace("require $path;", r"""
require __DIR__ . '/ClassLoader.php';
$loader = new Composer\Autoload\ClassLoader();
$loader->setPsr4('Probe\\', __DIR__ . '/App/Controllers');
$loader->register();
check(class_exists(Probe\Order::class));
check((new ReflectionClass(Probe\Order::class))->getDocComment() === '/** Public API. */');
"""))
    collision = project / "App/value.php.bin"
    collision.mkdir()
    (collision / "child.php").write_text("<?php return 42;")
    with entry.open("a") as script:
        script.write("""
$usage = memory_get_usage();
for ($i = 0; $i < 5000; ++$i) {
    check((include __DIR__ . '/App/value.php') === 20);
}
check(memory_get_usage() - $usage < 256 * 1024);
""")
        script.write("check((require __DIR__ . '/App/value.php.bin/child.php') === 42);\n")
    manifest = project / "packer.json"
    config = json.loads(manifest.read_text())
    config["include"].append("ClassLoader.php")
    manifest.write_text(json.dumps(config))

    # Inspect authenticated records before linking. A strings scan of ciphertext
    # would also pass for the former source-encryption format.
    _, files, _, _, protected = packer["collect"](manifest)
    archive, _ = packer["seal_files"](files, protected, target, project)
    assert archive["opcode"] and len(archive["files"]) == len(protected)
    for record in archive["files"]:
        subprocess.run(["php", "-r", CHECK_IMAGE], input=json.dumps([record, archive["key"]]),
                       text=True, check=True)

    # Missing and empty protect objects, and a stand-alone script, use ordinary packaging.
    simple = work / "simple.php"
    simple.write_text("<?php echo PHP_VERSION;")
    plain_manifest = work / "plain.json"
    plain_config = {"entry": "simple.php", "include": ["simple.php"]}
    for rules in (None, {}):
        if rules is not None:
            plain_config["protect"] = rules
        plain_manifest.write_text(json.dumps(plain_config))
        packed = subprocess.check_output([ROOT / "packer", "--target=" + target, plain_manifest])
        assert b"PACKER-OPCODE1/" not in packed
    assert b"PACKER-OPCODE1/" not in subprocess.check_output([ROOT / "packer", "--target=" + target, simple])
    bad = subprocess.run([ROOT / "packer", "--opcode", plain_manifest], capture_output=True)
    assert bad.returncode and not bad.stdout and b"protected PHP files" in bad.stderr

    # An invalid protected file must stop packaging before the linker emits a binary.
    simple.write_text("<?php function {")
    plain_config["protect"] = {"simple.php": "PRIVATE"}
    plain_manifest.write_text(json.dumps(plain_config))
    invalid = subprocess.run([ROOT / "packer", "--target=" + target, plain_manifest], capture_output=True)
    assert invalid.returncode and not invalid.stdout and b"simple.php" in invalid.stderr

    def execute(app):
        if target == packer["MAC_TARGET"]:
            subprocess.run([app], cwd=work, check=True)
        else:
            from targets import image_name
            subprocess.run(["docker", "run", "--rm", "--network=none", "--platform", target,
                            "-v", f"{work}:/test:ro", image_name(target), f"/test/{app.name}"], check=True)

    app = work / "app"
    fallback = work / "source-encrypted"
    for flags, prefix in [(["--no-opcode"], b"PACKER1"), (["--opcode"], b"PACKER-OPCODE1"), ([], b"PACKER-OPCODE1")]:
        with app.open("wb") as output:
            subprocess.run([ROOT / "packer", "--target=" + target, *flags, manifest], stdout=output, check=True)
        assert prefix + b"/PRIVATE/app://bundle/App/value.php" in app.read_bytes()
        if flags == ["--no-opcode"]:
            app.rename(fallback)
            fallback.chmod(0o755)
    app.chmod(0o755)
    shutil.rmtree(project)
    assert b"opcode-source-only-marker" not in app.read_bytes()
    execute(app)
    execute(fallback)
    print("opcode images, source-free execution and Composer autoload OK")
