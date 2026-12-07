"""Exercise the real proxy and three loopback chat servers. Run with the router venv."""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]


class Worker(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/v1/chat/completions" or body["model"] != self.server.model:
            self.send_error(400)
            return
        self.server.entered.set()
        if self.server.gate:
            self.server.gate.wait(timeout=15)
        data = json.dumps({
            "id": "chatcmpl-smoke", "object": "chat.completion", "created": int(time.time()),
            "model": body["model"], "choices": [{
                "index": 0, "message": {"role": "assistant", "content": self.server.label},
                "finish_reason": "stop",
            }], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def run(workdir):
    client_key = secrets.token_hex(32)
    (workdir / "fleet-client-key").write_text(client_key)
    environment = dict(os.environ, CREDENTIALS_DIRECTORY=str(workdir),
                       LITELLM_MASTER_KEY="sk-" + secrets.token_hex(32),
                       LITELLM_LOCAL_MODEL_COST_MAP="True", LITELLM_TELEMETRY="False")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        proxy_port = sock.getsockname()[1]
    gate = threading.Event()
    workers = []
    for label, model in [("STANDARD_A", "example-standard"), ("STANDARD_B", "example-standard"),
                         ("FAST", "another-family")]:
        worker = ThreadingHTTPServer(("127.0.0.1", 0), Worker)
        worker.model = model
        worker.label = label
        worker.entered = threading.Event()
        worker.gate = gate if label.startswith("STANDARD") else None
        workers.append(worker)
        environment.update({label + "_MODEL": "openai/" + model, label + "_KEY": "local",
                            label + "_BASE": f"http://127.0.0.1:{worker.server_port}/v1"})
        threading.Thread(target=worker.serve_forever, daemon=True).start()

    def request(path, key=client_key, payload=None):
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = "Bearer " + key
        data = None if payload is None else json.dumps(payload).encode()
        req = Request(f"http://127.0.0.1:{proxy_port}" + path, data=data, headers=headers)
        with urlopen(req, timeout=25) as response:
            return json.load(response)

    def chat(alias):
        result = request("/v1/chat/completions", payload={
            "messages": [{"role": "user", "content": "Hello"}], "model": alias,
        })
        return result["choices"][0]["message"]["content"]

    with (workdir / "proxy.log").open("w+") as log:
        proxy = subprocess.Popen([
            str(Path(sys.executable).parent / "litellm"), "--config", str(ROOT / "config.yaml"),
            "--host", "127.0.0.1", "--port", str(proxy_port), "--num_workers", "1",
        ], cwd=workdir, env=environment, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(150):
                if proxy.poll() is not None:
                    raise RuntimeError("Proxy exited during startup")
                try:
                    models = request("/v1/models")
                    break
                except HTTPError:
                    raise
                except URLError:
                    time.sleep(0.2)
            else:
                raise RuntimeError("Proxy did not become ready")
            assert {m["id"] for m in models["data"]} == {"chat-standard", "chat-fast"}
            for key in (None, "incorrect"):
                try:
                    request("/v1/models", key)
                except HTTPError as error:
                    assert error.code == 401, error.code
                else:
                    raise AssertionError("Unauthenticated request succeeded")
            assert chat("chat-fast") == "FAST"
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(chat, "chat-standard")
                deadline = time.monotonic() + 10
                while not any(w.entered.is_set() for w in workers[:2]) and time.monotonic() < deadline:
                    time.sleep(0.02)
                second = pool.submit(chat, "chat-standard")
                try:
                    assert all(w.entered.wait(timeout=5) for w in workers[:2]), "Expected both workers busy"
                finally:
                    gate.set()
                assert {first.result(), second.result()} == {"STANDARD_A", "STANDARD_B"}
            print("Passed model discovery, client authentication, family selection and concurrent routing")
        finally:
            gate.set()
            proxy.terminate()
            try:
                proxy.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proxy.kill()
                proxy.wait()
            for worker in workers:
                worker.shutdown()
                worker.server_close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        run(Path(directory))
