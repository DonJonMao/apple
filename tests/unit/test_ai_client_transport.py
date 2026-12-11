"""Only controlled loopback servers exercise endpoint and proxy routing."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from healthzip.ai.client import AIClient, AIConfig

CARDS = [{"id": "synthetic-observation", "title": "合成观察", "status": "usable", "summary": "合成记录保持原值。",
          "facts": [], "limitations": [], "allowed_actions": ["continue_observation"]}]


@pytest.fixture
def servers():
    active = []

    def create(*, redirect=None, status=200):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                received.append({"method": "GET", "path": self.path})
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append({"path": self.path, "body": payload})
                self.send_response(status)
                if redirect:
                    self.send_header("Location", redirect)
                content = {"summary": CARDS[0]["summary"], "evidence_ids": [CARDS[0]["id"]],
                           "limitations": [], "allowed_actions": CARDS[0]["allowed_actions"]}
                body = json.dumps({"choices": [{"message": {"content": json.dumps(content)}}]}).encode()
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
        thread.start()
        active.append((server, thread))
        return f"http://127.0.0.1:{server.server_port}", received

    yield create
    for server, thread in active:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _proxy(monkeypatch, url):
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        monkeypatch.setenv(name, url)
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    # urllib's shared opener can predate a test's explicit proxy environment.
    monkeypatch.setattr("urllib.request._opener", None)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_loopback_endpoint_bypasses_environment_proxy_without_no_proxy(servers, monkeypatch, host):
    endpoint, endpoint_requests = servers()
    proxy, proxy_requests = servers(status=502)
    _proxy(monkeypatch, proxy)
    endpoint = endpoint.replace("127.0.0.1", host)
    answer = AIClient(AIConfig(endpoint, "synthetic", "synthetic-key")).explain(CARDS)
    assert answer.source == "ai", {"reason": answer.error, "endpoint_requests": len(endpoint_requests),
                                   "proxy_requests": len(proxy_requests)}
    assert len(endpoint_requests) == 1
    assert proxy_requests == []


def test_remote_endpoint_keeps_environment_proxy(servers, monkeypatch):
    proxy, proxy_requests = servers()
    _proxy(monkeypatch, proxy)
    answer = AIClient(AIConfig("http://remote-model.example.test", "synthetic", "synthetic-key")).explain(CARDS)
    assert answer.source == "ai"
    assert len(proxy_requests) == 1
    assert proxy_requests[0]["path"] == "http://remote-model.example.test/v1/chat/completions"


@pytest.mark.parametrize("status", [302, 307, 308])
def test_model_redirect_cannot_resend_payload_to_another_endpoint(servers, monkeypatch, status):
    other, other_requests = servers()
    endpoint, endpoint_requests = servers(redirect=other + "/capture", status=status)
    proxy, proxy_requests = servers(status=502)
    _proxy(monkeypatch, proxy)
    answer = AIClient(AIConfig(endpoint, "synthetic", "synthetic-key")).explain(CARDS)
    assert answer.source == "deterministic_fallback" and answer.error == "HTTPError"
    assert len(endpoint_requests) == 1
    assert other_requests == proxy_requests == []
