"""Private, setup-free inference owned by this Relay instance.

No network downloads or user credentials. The release bundles llama.cpp and pinned
GGUF weights; the server is started lazily, listens only on a random loopback port,
and accepts only a random process-specific bearer key. Screens remain on the PC.
"""
from __future__ import annotations

import atexit
import http.client
import os
import secrets
import socket
import sys
import subprocess
import threading
import time
from pathlib import Path

from relay.config import models_dir
from relay.diagnostics import get_logger
from relay.llm.client import Route

log = get_logger("llm.local")
MODEL = "Qwen3VL-2B-Instruct-Q4_K_M.gguf"
PROJECTOR = "mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf"
ALIAS = "relay-local"
START_TIMEOUT = 90.0


class LocalRuntime:
    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root is not None else models_dir() / "local"
        self._lock = threading.RLock()
        self._proc = None
        self._route = None
        self._closed = threading.Event()
        atexit.register(self.close)

    @property
    def binary(self):
        return self.root / "runtime" / ("llama-server" if sys.platform=="darwin" else "llama-server.exe")

    def available(self):
        return all(p.is_file() and p.stat().st_size > 0 for p in (
            self.binary, self.root / MODEL, self.root / PROJECTOR))

    def owns(self, route):
        return bool(route is self._route and self._proc is not None and self._proc.poll() is None)

    @staticmethod
    def _port():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    @staticmethod
    def _healthy(port, key):
        # http.client does not use the user's HTTP proxy configuration.
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            conn.request("GET", "/v1/models", headers={"Authorization": "Bearer " + key})
            response = conn.getresponse()
            body = response.read(65536)
            # An unrelated process claiming the random port cannot be treated as the model.
            return response.status == 200 and b'"relay-local"' in body
        except (OSError, http.client.HTTPException):
            return False
        finally:
            conn.close()

    def start(self, cancel=None):
        # App startup may already be warming the model. A voice request waiting
        # for that warmup must remain cancellable, rather than blocking on the
        # startup lock for up to START_TIMEOUT.
        while not self._lock.acquire(timeout=.1):
            if self._closed.is_set() or (cancel is not None and cancel.is_set()):
                return None
        try:
            if self._closed.is_set() or (cancel and cancel.is_set()) or not self.available():
                return None
            if self._route is not None and self.owns(self._route):
                return self._route
            self._terminate()
            from relay import inference_threads
            args = [
                str(self.binary), "--model", str(self.root / MODEL), "--mmproj", str(self.root / PROJECTOR),
                "--host", "127.0.0.1", "--port", "0", "--alias", ALIAS,
                "--ctx-size", "8192", "--threads", str(inference_threads()), "--parallel", "1",
                "--n-gpu-layers", "0", "--no-mmproj-offload", "--no-webui", "--log-disable",
            ]
            # Try Metal first on an Apple Silicon physical machine, then recover
            # automatically to CPU if the GPU runtime cannot initialize.
            use_metal=False
            if sys.platform=="darwin":
                import platform
                use_metal=platform.machine()=="arm64" and os.environ.get("RELAY_LOCAL_CPU_ONLY")!="1"
            env=dict(os.environ)
            for name in list(env):
                if name.startswith("LLAMA_") or name.startswith("GGML_"):
                    env.pop(name,None)
            if getattr(sys,"frozen",False):
                env["PATH"]=str(Path(sys.executable).parent/"_internal")+os.pathsep+env.get("PATH","")
            for metal in ((True,False) if use_metal else (False,)):
                if self._closed.is_set() or (cancel and cancel.is_set()):return None
                launch=list(args)
                if metal:
                    launch[launch.index("--n-gpu-layers")+1]="99"
                    launch.remove("--no-mmproj-offload")
                # A new isolated port/key on a retry ensures no stale health
                # response from the failed process is ever accepted.
                port,key=self._port(),secrets.token_urlsafe(32)
                launch[launch.index("--port")+1]=str(port)
                env["LLAMA_API_KEY"]=key
                try:
                    self._proc=subprocess.Popen(launch,cwd=str(self.binary.parent),env=dict(env),
                        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                except OSError:
                    log.warning("bundled inference runtime did not start")
                    continue
                end=time.monotonic()+(min(40,START_TIMEOUT) if metal else START_TIMEOUT)
                while time.monotonic()<end:
                    if self._closed.is_set() or (cancel and cancel.is_set()):
                        self._terminate();return None
                    if self._proc.poll() is not None:break
                    if self._healthy(port,key):
                        self._route=Route("bundled-local",f"http://127.0.0.1:{port}/v1",key,ALIAS,
                                          timeout=90.0,ttft_hint=1.5 if metal else 5.0)
                        return self._route
                    self._closed.wait(.25)
                self._terminate()
                if metal:log.warning("Metal initialization unavailable; retrying the private CPU runtime")
            log.warning("bundled model did not become ready in time")
            return None
        finally:
            self._lock.release()

    def _terminate(self):
        proc, self._proc = self._proc, None
        self._route = None
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except (OSError, subprocess.TimeoutExpired):
                    pass

    def close(self):
        self._closed.set()
        with self._lock:
            self._terminate()
