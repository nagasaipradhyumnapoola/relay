"""Zero-setup, optional settings, and stale narration regressions."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock
import threading

from relay.llm.local import LocalRuntime, MODEL, PROJECTOR
from relay.llm.settings import save_provider, optional_route
from relay.memory.db import connect
from relay.memory.store import MemoryStore
from relay.reading.reader import Reader
from relay.session import Session
from relay.agent.desktop import DesktopAgent, Frame
from relay.perception.semantic import ScreenSnapshot, UIElement
from relay.intent import Kind, parse


def test_local_runtime_is_unavailable_without_assets(tmp_path):
    runtime = LocalRuntime(tmp_path)
    assert not runtime.available()
    assert runtime.start() is None
    runtime.close()


def test_local_runtime_uses_loopback_and_random_key(tmp_path, monkeypatch):
    runtime = LocalRuntime(tmp_path)
    runtime.binary.parent.mkdir(parents=True)
    for path in (runtime.binary, tmp_path / MODEL, tmp_path / PROJECTOR):
        path.write_bytes(b"fixture")
    proc=Mock()
    proc.poll.return_value=None
    popen=Mock(return_value=proc)
    monkeypatch.setattr("relay.llm.local.subprocess.Popen", popen)
    monkeypatch.setattr(runtime, "_healthy", lambda port,key: True)
    route=runtime.start()
    assert route and route.base_url.startswith("http://127.0.0.1:")
    assert route.api_key and route.model=="relay-local"
    assert runtime.owns(route)
    args=popen.call_args.args[0]
    assert args[args.index("--host")+1]=="127.0.0.1"
    assert route.api_key not in args
    assert popen.call_args.kwargs["env"]["LLAMA_API_KEY"]==route.api_key
    runtime.close()
    proc.terminate.assert_called_once()


def test_provider_key_optional_and_secure(monkeypatch):
    monkeypatch.delenv("RELAY_OFFLINE",raising=False)  # no network I/O; inspect explicit route config
    store=MemoryStore(connect(":memory:"))
    secrets={}
    monkeypatch.setattr("relay.memory.secrets.save_secret",lambda n,k:secrets.update({n:k}))
    monkeypatch.setattr("relay.memory.secrets.get_secret",lambda n,d=None:secrets.get(n,d))
    assert save_provider(store,"local")[0]
    assert optional_route(store) is None
    assert save_provider(store,"Gemini","example-key-only-for-test")[0]
    route=optional_route(store)
    assert route.api_key=="example-key-only-for-test"
    monkeypatch.setenv("RELAY_OFFLINE","1");assert optional_route(store) is None
    monkeypatch.delenv("RELAY_OFFLINE",raising=False)
    assert route.base_url.startswith("https://generativelanguage.googleapis.com")
    assert store.get_pref("agent_screen_consent")=="0"
    assert not save_provider(store,"Custom","key","http://example.com/v1","test-model")[0]
    assert save_provider(store,"local")[0] and optional_route(store) is None


def test_clearing_reading_invalidates_late_completion():
    calls=[]; interrupt=Mock()
    reader=Reader(lambda text, cb:calls.append((text,cb)), lambda text:None, interrupt)
    reader.load("First paragraph " * 40 + "\n\n" + "Second paragraph " * 40)
    reader.read_all(intro=False)
    assert len(calls)==1
    callback=calls[0][1]
    reader.clear()
    callback(True)
    assert len(calls)==1 and not reader.has_content and not reader.reading
    assert not reader.resume()
    interrupt.assert_called_once()


def test_old_tab_reader_cleared_before_next_chunk():
    session=Session.__new__(Session)
    session._reading_scope=(1,"chrome.exe","Old tab")
    session.screen_scope=lambda:(1,"chrome.exe","New tab")
    session.reader=Mock()
    session.runner=NS(last_said="old speech")
    session.last_activity="reading"
    assert not session._reading_current()
    session.reader.clear.assert_called_once()
    assert session._reading_scope is None
    assert session.runner.last_said==""


def test_explicit_visual_command():
    assert parse("describe screen visually").kind==Kind.AGENT_TASK


def test_mode_off_suppresses_agent_delta():
    old=ScreenSnapshot(1,"chrome.exe","Old")
    new=ScreenSnapshot(2,"chrome.exe","New")
    s=NS(ctx=NS(last_narrated=None),accessibility_mode=False,say=Mock())
    a=DesktopAgent(s)
    a._narrate_delta(old,new,"click")
    s.say.assert_not_called()
    assert s.ctx.last_narrated==new


def test_cloud_agent_does_not_receive_screenshot(monkeypatch):
    router=NS(stream=Mock(return_value=iter(['{"action":"wait"}'])))
    session=NS(assistant=NS(router=router),uses_local_ai=lambda:False,cancel=threading.Event())
    agent=DesktopAgent(session)
    agent.task=NS(goal="describe screen visually",receipts=[])
    monkeypatch.setattr("relay.perception.vision.capture_frame",Mock(side_effect=AssertionError("cloud pixel leak")))
    frame=Frame.build(ScreenSnapshot(1,"app.exe","Demo"),"describe")
    assert agent._decide(frame,None)["action"]=="wait"
    assert isinstance(router.stream.call_args.args[0][-1]["content"],str)


def test_local_agent_attaches_foreground_image(monkeypatch):
    router=NS(stream=Mock(return_value=iter(['{"action":"wait"}'])))
    session=NS(assistant=NS(router=router),uses_local_ai=lambda:True,cancel=threading.Event())
    agent=DesktopAgent(session)
    agent.task=NS(goal="describe screen visually",receipts=[])
    monkeypatch.setattr("relay.perception.vision.capture_frame",lambda snap:NS(data_url=lambda:"data:image/jpeg;base64,YQ=="))
    frame=Frame.build(ScreenSnapshot(1,"app.exe","Demo"),"describe")
    agent._decide(frame,None)
    parts=router.stream.call_args.args[0][-1]["content"]
    assert parts[1]["type"]=="image_url"
    assert router.stream.call_args.kwargs["response_format"]=={"type":"json_object"}
