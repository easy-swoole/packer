<?php
declare(strict_types=1);

use PackerRuntime\Bundle;

require dirname(__DIR__) . '/bootstrap.php';
[$name, $path] = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
$source = file_get_contents($path);
if ($source === false) {
    exit(1);
}
Bundle::$files = [$name => base64_encode($source)];
Bundle::$directories = [];
stream_wrapper_register('app', Bundle::class);
if (!opcache_compile_file("app://bundle/$name")) {
    exit(1);
}
echo hash('sha256', $source);
