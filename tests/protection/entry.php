<?php
function check(bool $result): void {
    if (!$result) throw new RuntimeException('failed assertion at ' . debug_backtrace()[0]['line']);
}
check(!function_exists('dl') && !ini_get('enable_dl'));
check(ini_set('enable_dl', '1') === false);
if (extension_loaded('Zend OPcache')) {
    check(ini_get('opcache.file_cache') === '' && !ini_get('opcache.file_cache_only'));
    check(ini_set('opcache.file_cache', sys_get_temp_dir()) === false);
}
$path = __DIR__ . '/App/Controllers/Order.php';
require $path;
require_once __DIR__ . '/App/Controllers/../Controllers/./Order.php';
$order = new Probe\Order();
check($order->price() === 14);
check($order->label === 'property-hook-' . 'secret-a4c92');
check(realpath($path) === $path && in_array($path, get_included_files(), true));
$view = file_get_contents($path);
check(str_contains($view, '/** Public API. */') && str_contains($view, "#[Route('/price')]"));
check(str_contains($view, 'function price(int $quantity = 2): int'));
foreach (['body-secret-', 'property-hook-secret-', '$multiply'] as $hidden) {
    check(!str_contains($view, $hidden));
}
check(filesize($path) === strlen($view));
check(base64_decode(file_get_contents('php://filter/read=convert.base64-encode/resource=' . $path)) === $view);
check(!str_contains(highlight_file($path, true), 'body-secret-'));

$private = __DIR__ . '/App/value.php';
check(is_file($private) && realpath($private) === $private);
check(@file_get_contents($private) === false && @fopen($private, 'rb') === false);
check(!str_contains((string) @highlight_file($private, true), 'private-secret-'));
check((require_once $private) === 20);
check((require_once $private) === true);
echo "protection OK\n";
