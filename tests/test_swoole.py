"""Build the Swoole-enabled runtime first, then run this file with --target=OS/ARCH."""
import argparse
import http.client
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent.parent


def wait_workers(server, work, previous):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if server.poll() is not None or (work / "worker-error").exists():
            raise RuntimeError("Swoole exited or reported a worker failure")
        workers = {}
        for i in range(2):
            status = work / f"worker-{i}.json"
            if status.exists():
                pid, master, port = json.loads(status.read_bytes())
                if master != server.pid or port <= 0:
                    raise AssertionError(f"unexpected master PID or port in {status}")
                if pid not in previous:
                    workers[i] = pid
        if len(set(workers.values())) == 2 and (not previous or (work / "reloaded").exists()):
            return workers, port
        time.sleep(0.05)
    raise TimeoutError("timed out waiting for both Swoole workers")


def check_requests(port, workers):
    seen = set()
    for _ in range(32):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/", headers={"Connection": "close"})
            response = conn.getresponse()
            worker, pid, result = json.loads(response.read())
            if response.status != 200 or workers.get(worker) != pid or result != 42:
                raise AssertionError(f"unexpected response from worker {worker}, pid {pid}")
            seen.add(worker)
        finally:
            conn.close()
        if seen == workers.keys():
            return
    raise AssertionError(f"workers answering requests: {seen}, expected {workers}")


def run_server(app):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        with (work / "server.log").open("w+") as log:
            server = subprocess.Popen([app], cwd=work, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                first, port = wait_workers(server, work, ())
                check_requests(port, first)
                server.send_signal(signal.SIGUSR1)
                second, new_port = wait_workers(server, work, first.values())
                if new_port != port:
                    raise AssertionError("listener changed during reload")
                check_requests(port, second)
                server.terminate()
                if server.wait(timeout=10) != 0 or (work / "worker-error").exists():
                    raise RuntimeError("Swoole did not shut down cleanly")
            except BaseException:
                # Also reap workers if startup failed or the master has already exited.
                try:
                    os.killpg(server.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                server.wait()
                log.seek(0)
                sys.stderr.write(log.read())
                raise
        print(f"Swoole worker startup, HTTP and reload OK: {first} -> {second}", flush=True)


def exercise_swoole(target):
    sys.path.insert(0, str(ROOT / "runtime"))
    from targets import image_name, needs_container
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        app = work / "app"
        for flags in ([], ["--no-opcode"]):
            with app.open("wb") as output:
                subprocess.run([ROOT / "packer", "--target=" + target, *flags, ROOT / "tests/swoole/packer.json"],
                               stdout=output, check=True)
            app.chmod(0o755)
            if not needs_container(target):
                run_server(app)
            else:
                subprocess.run(["docker", "run", "--rm", "--network=none", "--platform", target,
                                "-v", f"{app}:/app:ro", "-v", f"{Path(__file__).resolve()}:/probe.py:ro",
                                image_name(target), "python3", "/probe.py", "--run-app", "/app"], check=True)


class SwooleTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("PACKER_TEST_SWOOLE"), "set PACKER_TEST_SWOOLE to the Swoole runtime target")
    def test_worker_reload(self):
        exercise_swoole(os.environ["PACKER_TEST_SWOOLE"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--target", choices=["darwin/arm64", "linux/amd64", "linux/arm64"])
    command.add_argument("--run-app", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.run_app:
        run_server(args.run_app.resolve())
    else:
        exercise_swoole(args.target)
