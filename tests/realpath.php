<?php

// Run as a packed entry so this exercises PHP's global realpath() handler.
$directory = __DIR__;
$name = basename(__FILE__);
$cases = [
    [$directory . '//./' . $name, __FILE__],
    [$directory . '/.', $directory],
    ['app://bundle/', 'app://bundle'],
    [$directory . '/missing', false],
    [$directory . '/missing/../' . $name, false],
    [__FILE__ . '/..', false],
    [__FILE__ . '/', false],
    ['app://bundle/../', false],
    ['app://other/file', false],
    ['.', getcwd()],
    [PHP_BINARY, PHP_BINARY],
];
if ($directory !== 'app://bundle') {
    $cases[] = [$directory . '/../' . basename($directory), $directory];
}
foreach ($cases as [$input, $expected]) {
    $actual = realpath($input);
    if ($actual !== $expected) {
        throw new RuntimeException(sprintf('realpath(%s): expected %s, got %s',
            $input, var_export($expected, true), var_export($actual, true)));
    }
}
try {
    realpath(__FILE__ . "\0");
    throw new RuntimeException('Expected ValueError for a NUL byte');
} catch (ValueError $e) {
}
echo "realpath OK\n";
