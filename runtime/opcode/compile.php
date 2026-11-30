<?php
declare(strict_types=1);

use PackerRuntime\Bundle;

require dirname(__DIR__) . '/bootstrap.php';
// CLI --repeat starts a fresh Zend request for each file in this batch.
[$script, $queue] = $argv;
$cursor = "$queue/cursor";
if (is_file("$queue/failed")) {
    exit(1);
}
$index = is_file($cursor) ? (int) file_get_contents($cursor) : 0;
[$name, $path, $number] = json_decode(file_get_contents("$queue/$index.json"), true, flags: JSON_THROW_ON_ERROR);
try {
    $source = file_get_contents($path);
    if ($source === false) {
        throw new RuntimeException("cannot read source");
    }
    Bundle::$files = [$name => $source];
    Bundle::$directories = ['' => true];
    for ($parent = dirname($name); $parent !== '.'; $parent = dirname($parent)) {
        Bundle::$directories[$parent] = true;
    }
    stream_wrapper_register('app', Bundle::class);
    if (!opcache_compile_file("app://bundle/$name")) {
        throw new RuntimeException("OPcache could not compile file");
    }
    $roots = glob(ini_get('opcache.file_cache') . '/*app:');
    if (count($roots) !== 1) {
        throw new RuntimeException("OPcache image directory missing");
    }
    $bundle = $roots[0] . '/bundle';
    $image = "$bundle/$name.bin";
    if (!rename($image, "$queue/$number.bin")) {
        throw new RuntimeException("OPcache image missing");
    }
    // A synthetic .bin directory may alias a later cache filename on macOS.
    for ($parent = dirname($image); $parent !== $bundle; $parent = dirname($parent)) {
        if (!@rmdir($parent)) {
            break;
        }
    }
    if (file_put_contents("$queue/digests", hash('sha256', $source) . "\n", FILE_APPEND) === false ||
        file_put_contents($cursor, (string) ($index + 1)) === false) {
        throw new RuntimeException("cannot record compilation result");
    }
} catch (Throwable $error) {
    touch("$queue/failed");
    fwrite(STDERR, "packer: $name: {$error->getMessage()}\n");
    exit(1);
}
