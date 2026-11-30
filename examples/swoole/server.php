<?php

use Swoole\Http\Server;

if (array_slice($argv, 1, 2) !== ['server', 'start']) {
    fwrite(STDERR, "Usage: {$argv[0]} server start [port]\n");
    exit(2);
}

$port = $argv[3] ?? '9501';
if (!preg_match('/^[0-9]+$/D', $port) || (int) $port > 65535) {
    fwrite(STDERR, "Expected a port between 0 and 65535\n");
    exit(2);
}
$server = new Server('127.0.0.1', (int) $port, SWOOLE_BASE);
$server->set(['worker_num' => 1]);
$server->on('workerStart', static function (Server $server): void {
    fwrite(STDOUT, "Listening on http://127.0.0.1:{$server->port}\n");
});
$server->on('request', static function ($request, $response): void {
    $response->header('Content-Type', 'application/json');
    $response->end(json_encode(['php' => PHP_VERSION, 'swoole' => swoole_version()]));
});
$server->start();
