"""Run after make TARGET=... and installing runtime/protection's Composer dependencies."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "runtime"))
from manifest import collect
from payload import seal_files
from targets import MAC_TARGET, TARGETS, container, host_target, image_name, needs_container


CHECK_IMAGE = r"""
['record' => $record, 'key' => $key] = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
$raw = file_get_contents($argv[1], false, null, $record['offset'], $record['size']);
$aad = pack('C3', 1, 1, (int) ($record['mode'] === 'DECLARATIONS')) . 'app://bundle/' . $record['name'];
$image = openssl_decrypt(substr($raw, 28), 'aes-256-gcm', hex2bin($key), OPENSSL_RAW_DATA,
                         substr($raw, 0, 12), substr($raw, 12, 16), $aad);
exit(is_string($image) && str_starts_with($image, "OPCACHE\0")
     && !str_contains($image, 'opcode-source-only-marker')
     && !str_contains($image, '$multiply = static fn(int $n)') ? 0 : 1);
"""


def exercise_opcode(target: str, pressure: bool = False) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        project = work / "project"
        shutil.copytree(ROOT / "tests/protection", project)
        controller = project / "App/Controllers/Order.php"
        controller.write_text(controller.read_text().replace("$multiply =", "/* opcode-source-only-marker */ $multiply ="))
        shutil.copy(ROOT / "runtime/protection/vendor/composer/ClassLoader.php", project)
        entry = project / "entry.php"
        entry.write_text(entry.read_text().replace("require $path;", r"""
function packer_resource_read() { return 'application'; }
check(packer_resource_read() === 'application');
check(function_exists('PackerRuntime\resource_read'));
require __DIR__ . '/ClassLoader.php';
$loader = new Composer\Autoload\ClassLoader();
$loader->setPsr4('Probe\\', __DIR__ . '/App/Controllers');
$loader->register();
check(class_exists(Probe\Order::class));
check((new ReflectionClass(Probe\Order::class))->getDocComment() === '/** Public API. */');
"""))
        entry.write_text(entry.read_text().replace("<?php", """<?php
if (($argv[1] ?? '') === '--mode') {
    echo ini_get('opcache.enable_cli') === '1' ? 'opcode' : 'source';
    return;
}
""", 1))
        collision = project / "App/value.php.bin"
        collision.mkdir()
        (collision / "child.php").write_text("<?php return 42;")
        (project / "App/notes.md").write_bytes(b"Example: <?php echo 1; ?>\0end")
        # These may be shipped together even though they cannot be loaded in one request.
        for name in ("first.php", "second.php"):
            (project / "App" / name).write_text("<?php function independent_definition() {}")
        alias = project / "App/Z.php.bin"
        alias.mkdir()
        (alias / "child.php").write_text("<?php return 4;")
        (project / "App/z.php").write_text("<?php return 3;")
        with entry.open("a") as script:
            script.write("""
check((include __DIR__ . '/App/Z.php.bin/child.php') === 4);
check((include __DIR__ . '/App/z.php') === 3);
$asset = __DIR__ . '/App/notes.md';
$raw = "Example: <?php echo 1; ?>\\0end";
check(file_get_contents($asset) === $raw);
foreach (['re', 'rbe'] as $mode) {
    $stream = fopen($asset, $mode);
    check(fseek($stream, -3, SEEK_END) === 0 && fread($stream, 3) === 'end');
    check(fstat($stream)['nlink'] === 1);
    fclose($stream);
}
check(stat($asset)['mtime'] === 0 && stat($asset)['blksize'] === -1);
foreach ([$asset . '/', __DIR__ . '/missing/../App/notes.md', __DIR__ . '/app/notes.md'] as $bad) {
    check(!file_exists($bad) && @file_get_contents($bad) === false && realpath($bad) === false);
}
check(!is_dir($asset . '/..') && @opendir($asset . '/..') === false);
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
        if pressure:
            shutil.copy(ROOT / "tests/cache-pressure.php", project)
            config["include"].append("cache-pressure.php")
            (project / "App/cold.php").write_text("<?php $v=0;\n" + "$v++;\n" * 30000 + "return $v;")
            entry.write_text(entry.read_text().replace("<?php", """<?php
if (($argv[1] ?? '') === '--pressure') {
    require __DIR__ . '/cache-pressure.php';
    return;
}
""", 1))
        manifest.write_text(json.dumps(config))

        # Inspect authenticated records before linking. A strings scan of ciphertext
        # would also pass for the former source-encryption format.
        bundle = collect(manifest)
        sealed_dir = work / "sealed"
        sealed_dir.mkdir()
        archive, runtime = seal_files(bundle, target, project, sealed_dir)
        assert archive["opcode"] and len(archive["files"]) == len(bundle.protected)
        offset = 0
        for record in archive["files"]:
            record["offset"] = offset
            offset += record["size"]
            subprocess.run(["php", "-r", CHECK_IMAGE, sealed_dir / "ciphertext"], input=json.dumps({"record": record, "key": archive["key"]}),
                           text=True, check=True)

        # Corrupt metadata must stop the batch once even when the CLI repeats the request.
        queue = work / "bad-queue"
        queue.mkdir()
        (queue / "0.json").write_text("{")
        cmd = [Path(runtime) / "opcode-php", "-n", "--repeat=4", ROOT / "runtime/opcode/compile.php"]
        if not needs_container(target):
            cmd.append(queue)
        else:
            cmd = container(target, [*cmd, "/packer-output"], opcode_output=queue)
        result = subprocess.run(cmd, capture_output=True)
        assert result.returncode and result.stderr.splitlines() == [b"packer: opcode queue record 0: Syntax error"], result.stderr
        assert (queue / "failed").exists() and not (queue / "digests").exists()

        def execute(app, *arguments):
            if not needs_container(target):
                return subprocess.check_output([app, *arguments], cwd=work)
            return subprocess.check_output(["docker", "run", "--rm", "--network=none", "--platform", target,
                                            "-v", f"{work}:/test:ro", image_name(target), f"/test/{app.name}", *arguments])

        # Missing and empty protect objects, and a stand-alone script, use ordinary packaging.
        simple = work / "simple.php"
        simple.write_text("<?php echo json_encode([function_exists('dl'), (bool) ini_get('enable_dl'), "
                          "(bool) ini_get('opcache.enable_cli')]);")
        plain_manifest = work / "plain.json"
        plain_config = {"entry": "simple.php", "include": ["simple.php"]}
        plain_app = work / "plain-app"
        for source, rules in ((plain_manifest, None), (plain_manifest, {}), (simple, None)):
            if rules is not None:
                plain_config["protect"] = rules
            plain_manifest.write_text(json.dumps(plain_config))
            with plain_app.open("wb") as output:
                subprocess.run([ROOT / "packer", "--target=" + target, source], stdout=output, check=True)
            plain_app.chmod(0o755)
            assert json.loads(execute(plain_app, "-denable_dl=1")) == [False, False, False]
        bad = subprocess.run([ROOT / "packer", "--opcode", plain_manifest], capture_output=True)
        assert bad.returncode and not bad.stdout and b"protected PHP files" in bad.stderr

        # An invalid protected file must stop packaging before the linker emits a binary.
        simple.write_text("<?php function {")
        plain_config["protect"] = {"simple.php": "PRIVATE"}
        plain_manifest.write_text(json.dumps(plain_config))
        invalid = subprocess.run([ROOT / "packer", "--target=" + target, plain_manifest], capture_output=True)
        assert invalid.returncode and not invalid.stdout and b"simple.php" in invalid.stderr

        app = work / "app"
        fallback = work / "source-encrypted"
        for flags in (["--no-opcode"], ["--opcode"], []):
            subprocess.run([ROOT / "packer", "--target=" + target, *flags, manifest, "-o", app], check=True)
            assert execute(app, "--mode") == (b"source" if flags == ["--no-opcode"] else b"opcode")
            binary = app.read_bytes()
            assert b"PACKER1/" not in binary and b"PACKER-OPCODE1/" not in binary
            if target == MAC_TARGET:
                subprocess.run(["codesign", "--verify", "--strict", app], check=True)
                symbols = subprocess.check_output(["nm", app], text=True)
                for name in ("packer_bootstrap", "packer_resources", "packer_resources_end", "packer_ciphertext",
                             "packer_ciphertext_end", "packer_install_protection", "packer_restore_opcodes",
                             "packer_cached_opcodes", "packer_activate_script", "packer_php_main", "packer_set_resources"):
                    assert not any(line.endswith(" _" + name) for line in symbols.splitlines()), name
            else:
                inspect = ["readelf", "-SW", app]
                if needs_container(target):
                    inspect = ["docker", "run", "--rm", "--network=none", "--platform", target,
                               "-v", f"{app}:/app:ro", image_name(target), "readelf", "-SW", "/app"]
                sections = subprocess.check_output(inspect)
                assert b".symtab" not in sections
            if flags == ["--no-opcode"]:
                app.rename(fallback)
                fallback.chmod(0o755)
        app.chmod(0o755)
        shutil.rmtree(project)
        assert b"opcode-source-only-marker" not in app.read_bytes()
        assert b"protection OK" in execute(app)
        assert b"protection OK" in execute(fallback)
        if pressure:
            assert b"OPcache pressure OK" in execute(app, "--pressure")
        print("opcode images, source-free execution and Composer autoload OK")


class OpcodeTests(unittest.TestCase):
    def test_native_bundle(self):
        exercise_opcode(host_target())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=TARGETS, default=host_target())
    parser.add_argument("--pressure", action="store_true", help="also exercise a full OPcache segment")
    args = parser.parse_args()
    exercise_opcode(args.target, args.pressure)
