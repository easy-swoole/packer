"""Run after make OPCODE=1 and installing runtime/protection's Composer dependencies."""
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
    manifest = project / "packer.json"
    config = json.loads(manifest.read_text())
    config["include"].append("ClassLoader.php")
    manifest.write_text(json.dumps(config))

    # Inspect authenticated records before linking. A strings scan of ciphertext
    # would also pass for the former source-encryption format.
    _, files, _, _, protected = packer["collect"](manifest)
    compiler = packer["runtime_dir"]("darwin/arm64") / "opcode-php"
    archive = packer["seal_files"](files, protected, compiler)
    assert archive["opcode"] and len(archive["files"]) == len(protected)
    for record in archive["files"]:
        subprocess.run(["php", "-r", CHECK_IMAGE], input=json.dumps([record, archive["key"]]),
                       text=True, check=True)

    app = work / "app"
    with app.open("wb") as output:
        subprocess.run([ROOT / "packer", "--opcode", manifest], stdout=output, check=True)
    app.chmod(0o755)
    shutil.rmtree(project)
    assert b"opcode-source-only-marker" not in app.read_bytes()
    subprocess.run([app], cwd=work, check=True)
    print("opcode images, source-free execution and Composer autoload OK")
