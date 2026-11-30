<?php
use Swoole\Http\Server;

$server = new Server('127.0.0.1', 0, SWOOLE_PROCESS);
$server->set(['worker_num' => 2, 'reactor_num' => 1, 'dispatch_mode' => 1, 'max_wait_time' => 3]);
$server->on('WorkerStart', static function (Server $server, int $id) {
    // First application load happens after fork, including in replacement workers.
    $path = __DIR__ . '/Controller.php';
    require_once $path;
    if (Controller::value() !== 42 || @file_get_contents(__DIR__ . '/value.php') !== false ||
        !str_contains(file_get_contents($path), '/** Worker regression controller. */')) {
        throw new RuntimeException('Worker could not load its protected files');
    }
    $tmp = "worker-$id-" . getmypid() . '.tmp';
    file_put_contents($tmp, json_encode([getmypid(), $server->master_pid, $server->port], JSON_THROW_ON_ERROR));
    rename($tmp, "worker-$id.json");
});
$server->on('WorkerError', static function () { touch('worker-error'); });
$server->on('AfterReload', static function () { touch('reloaded'); });
$server->on('Request', static function ($request, $response) use ($server) {
    $response->end(json_encode([$server->worker_id, getmypid(), Controller::value()], JSON_THROW_ON_ERROR));
});
$server->start();
