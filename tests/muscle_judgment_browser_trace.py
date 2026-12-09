"""Trace the unmodified transport for public-source, synthetic-only browser runs."""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit


def install(path: Path):
    from healthzip.ai import muscle_judgment

    lock = threading.Lock()
    if getattr(muscle_judgment._send, "synthetic_browser_trace", False):
        return
    send = muscle_judgment._send

    def traced(endpoint, config, payload, timeout):
        if urlsplit(endpoint).hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Synthetic browser tracing only permits loopback inference")
        model_input = payload["messages"][1]["content"]
        case = json.loads(model_input)["case"]
        wire = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        receipt = {"entry": case["entry"], "target": case["target"], "model": payload["model"],
                   "temperature": payload["temperature"], "timeout": timeout,
                   "wire_sha256": hashlib.sha256(wire).hexdigest(),
                   "system_sha256": hashlib.sha256(payload["messages"][0]["content"].encode()).hexdigest(),
                   "request_sha256": hashlib.sha256(model_input.encode()).hexdigest()}
        started = perf_counter()
        try:
            reply = send(endpoint, config, payload, timeout)
            receipt["response_text"] = reply
            receipt["response_chars"] = len(reply)
            receipt["response_sha256"] = hashlib.sha256(reply.encode()).hexdigest()
            return reply
        except Exception as error:
            receipt["error_type"] = type(error).__name__
            raise
        finally:
            receipt["seconds"] = round(perf_counter() - started, 3)
            with lock, path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(receipt, ensure_ascii=False) + "\n")

    traced.synthetic_browser_trace = True
    muscle_judgment._send = traced
