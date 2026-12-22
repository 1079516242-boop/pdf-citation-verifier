#!/usr/bin/env python3
"""FilmIsland 24/7 node — zero-dependency always-on web service (Render Free).

Endpoints
---------
GET /                 : service index (JSON)
GET /health           : liveness + uptime + in-process heartbeat state
GET /keepalive        : lightweight keep-alive hit counter (called by cron)
GET /task/cpu?n=...   : real CPU job (sieve of Eratosthenes) with timing
GET /task/llm?q=...   : real LLM call through Groq / OpenRouter free tier
                        (only if the matching env var is configured; no key
                        is ever logged or returned)

Pure Python standard library — no pip dependencies.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

SERVICE = "filmisland-node"
VERSION = "1.0.0"
START_MONO = time.monotonic()
STARTED_AT = datetime.now(timezone.utc).isoformat()
HOSTNAME = socket.gethostname()

LOCK = threading.Lock()
STATE = {
    "requests": 0,
    "keepalive_hits": 0,
    "last_keepalive": None,
    "cpu_tasks": 0,
    "cpu_last_ms": None,
    "llm_tasks": 0,
    "llm_last": None,
    "heartbeats": 0,
    "last_heartbeat": None,
    "heartbeat_history": [],
}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def uptime_s() -> float:
    return round(time.monotonic() - START_MONO, 3)


def heartbeat_loop() -> None:
    """In-process heartbeat: proves the process is alive between requests."""
    while True:
        time.sleep(60)
        with LOCK:
            STATE["heartbeats"] += 1
            now = utcnow()
            STATE["last_heartbeat"] = now
            STATE["heartbeat_history"].append(now)
            if len(STATE["heartbeat_history"]) > 30:
                STATE["heartbeat_history"] = STATE["heartbeat_history"][-30:]
            hb = STATE["heartbeats"]
        print(f"[heartbeat] seq={hb} at={utcnow()} uptime_s={uptime_s()}", flush=True)


def cpu_task(n: int) -> dict:
    """Real CPU workload: sieve of Eratosthenes up to n; deterministic digest."""
    t0 = time.perf_counter()
    n = max(2, min(int(n), 5_000_000))
    sieve = bytearray(b"\x01") * (n + 1)
    sieve[0:2] = b"\x00\x00"
    limit = int(n ** 0.5)
    for p in range(2, limit + 1):
        if sieve[p]:
            start = p * p
            sieve[start : n + 1 : p] = b"\x00" * (((n - start) // p) + 1)
    count = sum(sieve)
    tail = [i for i in range(max(2, n - 50), n + 1) if sieve[i]][-5:]
    digest = hashlib.sha256(
        f"{n}|{count}|{tail}".encode("utf-8")
    ).hexdigest()[:16]
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    with LOCK:
        STATE["cpu_tasks"] += 1
        STATE["cpu_last_ms"] = elapsed_ms
    return {
        "task": "sieve_of_eratosthenes",
        "n": n,
        "primes_count": count,
        "last_primes": tail,
        "digest_sha256_16": digest,
        "elapsed_ms": elapsed_ms,
        "measured_at": utcnow(),
        "uptime_s": uptime_s(),
    }


def _post_json(url: str, payload: dict, headers: dict, timeout: int = 40) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in headers.items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def llm_task(prompt: str, backend: str | None = None) -> dict:
    """Real LLM call via a free-tier backend; keys read from env only."""
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    backends = []
    if backend in (None, "", "groq") and groq_key:
        backends.append(("groq", "openai/gpt-oss-20b", "https://api.groq.com/openai/v1/chat/completions", groq_key))
    if backend in (None, "", "openrouter") and or_key:
        backends.append(("openrouter", "nvidia/nemotron-3.5-lightning:free", "https://openrouter.ai/api/v1/chat/completions", or_key))
    if not backends:
        return {"ok": False, "error": "no LLM backend key configured on this node"}
    errors = []
    for name, model, url, key in backends:
        t0 = time.perf_counter()
        try:
            body = _post_json(
                url,
                {
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 512,
                },
                {"Authorization": f"Bearer {key}"},
            )
            choices = body.get("choices") or []
            content = ""
            if choices:
                content = (choices[0].get("message") or {}).get("content") or ""
            usage = body.get("usage") or {}
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            result = {
                "ok": True,
                "backend": name,
                "model": model,
                "content": content[:2000],
                "usage": {
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                    "total_tokens": usage.get("total_tokens"),
                    "cost": usage.get("cost", 0 if name == "openrouter" else None),
                },
                "elapsed_ms": elapsed_ms,
                "measured_at": utcnow(),
                "uptime_s": uptime_s(),
            }
            with LOCK:
                STATE["llm_tasks"] += 1
                STATE["llm_last"] = {"backend": name, "model": model, "ok": True,
                                     "elapsed_ms": elapsed_ms, "at": result["measured_at"]}
            return result
        except urllib.error.HTTPError as exc:  # status only, never the key
            errors.append(f"{name}: HTTP {exc.code}")
        except Exception as exc:  # noqa: BLE001 — keep failure summary short
            errors.append(f"{name}: {type(exc).__name__}")
    with LOCK:
        STATE["llm_tasks"] += 1
        STATE["llm_last"] = {"ok": False, "errors": errors, "at": utcnow()}
    return {"ok": False, "errors": errors, "measured_at": utcnow()}


class Handler(BaseHTTPRequestHandler):
    server_version = f"{SERVICE}/{VERSION}"

    def log_message(self, fmt: str, *args) -> None:  # keep logs compact, no query dump
        sys.stdout.write(f"[http] {self.address_string()} {self.command} {self.path.split('?')[0]}\n")
        sys.stdout.flush()

    def _send(self, code: int, body: dict) -> None:
        raw = json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)
        with LOCK:
            STATE["requests"] += 1
            req_no = STATE["requests"]

        if path == "/":
            self._send(200, {
                "service": SERVICE,
                "version": VERSION,
                "status": "up",
                "uptime_s": uptime_s(),
                "started_at": STARTED_AT,
                "hostname": HOSTNAME,
                "endpoints": ["/health", "/keepalive", "/task/cpu?n=300000", "/task/llm?q=Reply+OK"],
            })
            return

        if path == "/health":
            with LOCK:
                st = dict(STATE)
                st["heartbeat_history"] = list(st["heartbeat_history"][-10:])
            self._send(200, {
                "ok": True,
                "service": SERVICE,
                "version": VERSION,
                "status": "up",
                "uptime_s": uptime_s(),
                "started_at": STARTED_AT,
                "now": utcnow(),
                "hostname": HOSTNAME,
                "python": sys.version.split()[0],
                "platform": platform.platform(),
                "cpu_count": os.cpu_count(),
                "requests": req_no,
                "state": st,
                "env_keys_present": {
                    "GROQ_API_KEY": bool(os.environ.get("GROQ_API_KEY")),
                    "OPENROUTER_API_KEY": bool(os.environ.get("OPENROUTER_API_KEY")),
                },
            })
            return

        if path == "/keepalive":
            with LOCK:
                STATE["keepalive_hits"] += 1
                STATE["last_keepalive"] = utcnow()
                hits = STATE["keepalive_hits"]
            self._send(200, {
                "ok": True,
                "keepalive_hits": hits,
                "at": utcnow(),
                "uptime_s": uptime_s(),
            })
            return

        if path == "/task/cpu":
            try:
                n = int((qs.get("n") or ["300000"])[0])
            except ValueError:
                n = 300000
            self._send(200, cpu_task(n))
            return

        if path == "/task/llm":
            prompt = (qs.get("q") or ["Reply with exactly: OK"])[0][:2000]
            backend = (qs.get("backend") or [""])[0] or None
            res = llm_task(prompt, backend)
            self._send(200 if res.get("ok") else 502, res)
            return

        self._send(404, {"ok": False, "error": "not_found", "path": path})


def main() -> None:
    port = int(os.environ.get("PORT", "10000"))
    threading.Thread(target=heartbeat_loop, daemon=True).start()
    print(f"[boot] {SERVICE} v{VERSION} pid={os.getpid()} host={HOSTNAME} port={port} at={utcnow()}", flush=True)
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
