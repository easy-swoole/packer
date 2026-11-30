<?php
declare(strict_types=1);

use PackerRuntime\Bundle;

// CLI --repeat starts a fresh Zend request for each file in this batch.
[, $queue] = $argv;
$cursor = "$queue/cursor";
$failed = "$queue/failed";
if (is_file($failed)) {
    exit(1);
}
// A Zend bailout can skip catch/finally. Only a fully recorded job clears this marker.
if (!touch($failed)) {
    exit(1);
}
$context = 'opcode queue';
try {
    require dirname(__DIR__) . '/bootstrap.php';
    $index = is_file($cursor) ? file_get_contents($cursor) : '0';
    if (!is_string($index) || !preg_match('/^[0-9]+$/D', $index)) {
        throw new RuntimeException("invalid queue cursor");
    }
    $context = "opcode queue record $index";
    $job = json_decode(file_get_contents("$queue/$index.json"), true, flags: JSON_THROW_ON_ERROR);
    if (!is_array($job) || !is_string($job['name'] ?? null) || !is_string($job['path'] ?? null) ||
        !is_int($job['number'] ?? null) || $job['number'] < 0) {
        throw new RuntimeException("invalid compilation record");
    }
    ['name' => $name, 'path' => $path, 'number' => $number] = $job;
    $context = $name;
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
    $digest = json_encode(['name' => $name, 'digest' => hash('sha256', $source)], JSON_THROW_ON_ERROR) . "\n";
    $next = (string) ((int) $index + 1);
    if (file_put_contents("$queue/digests", $digest, FILE_APPEND) !== strlen($digest) ||
        file_put_contents($cursor, $next) !== strlen($next)) {
        throw new RuntimeException("cannot record compilation result");
    }
    if (!unlink($failed)) {
        throw new RuntimeException("cannot complete queue record");
    }
} catch (Throwable $error) {
    fwrite(STDERR, "packer: $context: {$error->getMessage()}\n");
    exit(1);
}
