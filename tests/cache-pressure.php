<?php
// Run from tests/test_opcode.py --pressure, in a fresh process with the default 128 MiB cache.
$hot = __DIR__ . '/App/value.php';
$cold = __DIR__ . '/App/cold.php';
if ((include $hot) !== 20) {
    throw new RuntimeException('protected warmup failed');
}
for ($i = 0; $i < 320; ++$i) {
    $file = tempnam(sys_get_temp_dir(), 'packer-pressure-');
    try {
        file_put_contents($file, "<?php return '" . str_repeat('Z', 512 * 1024) . $i . "';");
        touch($file, time() - 60);
        clearstatcache(true, $file);
        opcache_compile_file($file);
        if (!opcache_is_script_cached($file)) {
            break;
        }
    } finally {
        unlink($file);
    }
}
if ((include $hot) !== 20) {
    throw new RuntimeException('cached protected script unavailable under pressure');
}
$before = memory_get_usage();
for ($i = 0; $i < 100; ++$i) {
    try {
        include $cold;
    } catch (Error $error) {
        if (str_contains($error->getMessage(), 'OPcache shared storage unavailable')) {
            continue;
        }
        throw $error;
    }
    throw new RuntimeException('expected shared cache capacity error');
}
if (memory_get_usage() - $before > 256 * 1024) {
    throw new RuntimeException('repeated failed loads retained request memory');
}
echo "OPcache pressure OK\n";
