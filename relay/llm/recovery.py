"""Explicit provider -> private local recovery, never partial-answer splicing."""
from __future__ import annotations
from relay.llm.router import Router, NoRoute

class PrivateFallbackRouter:
    def __init__(self,route,runtime):
        self.routes=[route]
        self.runtime=runtime
        self.remote=Router(self.routes,first_token_timeout=35)
        self._local=None
        self._local_route=None
        self.last_route=""
        self.last_ttft=0.0

    def local_router(self,cancel=None):
        route=self.runtime.start(cancel=cancel)
        if route is None:raise NoRoute("Bundled private model unavailable")
        if self._local_route is not route:
            self._local_route=route;self._local=Router([route],first_token_timeout=75)
        return self._local

    def stream(self,messages,**kwargs):
        cancel=kwargs.get("cancel")
        # Defense in depth: no image-bearing request can reach a remote route.
        pixels=any(isinstance(m.get("content"),list) and any(
            isinstance(part,dict) and part.get("type")=="image_url" for part in m["content"]) for m in messages)
        if not pixels:
            output=False
            try:
                for token in self.remote.stream(messages,**kwargs):
                    if cancel and cancel.is_set():return
                    if token:output=True;yield token
                self.last_route=self.remote.last_route;self.last_ttft=self.remote.last_ttft
                if output or (cancel and cancel.is_set()):return
            except Exception:
                if output or (cancel and cancel.is_set()):raise
        if cancel and cancel.is_set():return
        private=self.local_router(cancel)
        yield from private.stream(messages,**kwargs)
        self.last_route=private.last_route;self.last_ttft=private.last_ttft

    def warm(self):
        self.remote.warm()
