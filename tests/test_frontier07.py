"""Safety, responsiveness, attention and deterministic task regressions."""
import json
import threading
import time
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from relay.agent.desktop import DesktopAgent,Frame,Task,_same_editor_revision
from relay.agent.fastpath import compile_steps,ground
from relay.agent.workspace import Workspace
from relay.llm.client import LLMClient,Route,RouteError
from relay.llm.router import Router,NoRoute
from relay.memory.journal import ExecState
from relay.perception.semantic import ScreenSnapshot,UIElement,Dialog
from relay.perception.worker import UIAWorker
from relay.perception.events import WinEventMonitor
from relay.reading.attention import content_revision
from relay.system.windows import WindowInfo
from tests.test_frontier_agent import fixture,button,snap


def test_explicit_sequence_is_grounded_and_requires_no_model():
    first=button("Next"); second=button("Preview",2); third=button("Details",3)
    a,s,_,_=fixture([snap(1,first),snap(2,first),snap(3,second),
                     snap(4,second),snap(5,second),snap(6,third),snap(7,third)])
    a.start("click Next then click Preview")
    assert a.task.state=="finished"
    assert a.task.cursor==2 and a.metrics()["model_calls"]==0
    assert a.metrics()["native_steps"]==2
    s.assistant.router.stream.assert_not_called()
    assert s.executor.agent_invoke.call_count==2


def test_fastpath_does_not_guess_ambiguous_or_unknown_targets():
    first=button("Next"); second=replace(first,uid=2,stable_id="other",bbox=(140,10,240,40))
    frame=Frame.build(snap(1,first,second),"click Next")
    assert ground(compile_steps("click Next")[0],frame) is None
    assert not compile_steps("click Next then work out what the page means")
    assert not compile_steps("click the teal icon on the canvas")
    assert compile_steps('type "hello then world" then press tab')[0].argument=="hello then world"


def test_exact_transfer_never_guesses_destination_or_switches_other_editor():
    steps=compile_steps("Copy selected text into the open Notepad window")
    assert [s.action for s in steps]==["capture_selection","switch_editor","insert_selection"]
    ws=Workspace();assert ws.put("selected_text","A public phrase","edge.exe","Source")
    edit=UIElement(1,"Editor","Edit",(1,1,200,200),stable_id="edit")
    source=ScreenSnapshot(1,"edge.exe","Source",selection="A public phrase",foreground_hwnd=10)
    w=WindowInfo(21,"Notes","notepad.exe")
    f=Frame.build(source,"Transfer",windows=[w,WindowInfo(22,"Other","notepad.exe")])
    assert ground(steps[1],f,ws) is None
    dest=ScreenSnapshot(2,"notepad.exe","Notes",edit,[edit],foreground_hwnd=21)
    f=Frame.build(dest,"Transfer")
    assert ground(steps[2],f,ws,(22,"notepad.exe","Other")) is None
    assert ground(steps[2],f,ws,(21,"notepad.exe","Notes"))=={"action":"insert_capture","target":"c1","slot":"selected_text"}


def test_exact_native_switch_no_model_required():
    f=Frame.build(ScreenSnapshot(1,"edge.exe","Source"),"switch",windows=[WindowInfo(12,"Quarterly report","word.exe")])
    assert ground(compile_steps("switch to Quarterly report")[0],f)=={"action":"switch_window","window":"w1"}


def test_compact_projection_is_equivalent_smaller_and_private():
    controls=[UIElement(i,"Button "+str(i),"Button",(1,2,30,40),value="private value",stable_id=str(i))
              for i in range(1,50)]
    f=Frame.build(snap(1,*controls),"navigate")
    compact=f.compact();recovered=[dict(zip(compact["control_columns"],row)) for row in compact["controls"]]
    assert recovered==f.public()["controls"]
    assert len(json.dumps(compact))<.65*len(json.dumps(f.public()))
    assert "private value" not in json.dumps(compact)


def test_action_fingerprint_independent_of_model_control_id():
    first=button("Next"); second=button("Other",2)
    snapshot=snap(1,first,second)
    a=Frame(snapshot,{"c1":first,"c2":second})
    b=Frame(snapshot,{"c1":second,"c2":first})
    assert DesktopAgent._action_key(snapshot,a,{"action":"click","target":"c1"})==DesktopAgent._action_key(snapshot,b,{"action":"click","target":"c2"})


def test_dialog_appears_before_click_and_no_action_is_sent():
    el=button("Next")
    a,s,_,_=fixture([snap(2,el,dialogs=[Dialog("Delete?",("Yes","No"))])])
    a.task=Task("navigate")
    assert a._execute({"action":"click","target":"c1"},Frame.build(snap(1,el),"navigate")).state=="stale"
    s.executor.agent_invoke.assert_not_called()


def test_normal_mode_does_not_wait_for_action_narration():
    el=button("Next")
    a,s,_,_=fixture([snap(2,el),snap(3,button("Other",2))])
    s.accessibility_mode=False
    a.task=Task("navigate")
    assert a._execute({"action":"click","target":"c1"},Frame.build(snap(1,el),"navigate")).state=="observed"
    s.runner.say.assert_not_called()


@pytest.mark.parametrize("finish",["length","content_filter"])
def test_truncated_response_rejected_even_if_json_parseable(finish):
    obj={"choices":[{"delta":{"content":'{"action":"wait"}'},"finish_reason":finish}]}
    resp=NS(read1=Mock(side_effect=[("data: "+json.dumps(obj)+"\n\ndata: [DONE]\n\n").encode()]),read=Mock())
    with pytest.raises(RouteError):
        list(LLMClient._sse(resp,None,Mock(),require_complete=True))


def test_stream_without_terminal_marker_is_not_complete():
    obj={"choices":[{"delta":{"content":'{"action":"wait"}'}}]}
    resp=NS(read1=Mock(side_effect=[("data: "+json.dumps(obj)+"\n\n").encode(),b""]))
    with pytest.raises(RouteError):
        list(LLMClient._sse(resp,None,Mock(),require_complete=True))


def test_router_does_not_accept_partial_action_on_transport_error():
    class Broken:
        def stream_chat(self,*_,**__):
            yield '{"action":"wait"}'
            raise OSError("lost connection")
        def abort(self,*_):pass
    router=Router([Route("fixture","http://127.0.0.1",model="test")],client=Broken())
    with pytest.raises(NoRoute):
        list(router.stream([{"role":"user","content":"wait"}],require_complete=True))


def test_ui_action_does_not_queue_behind_slow_observation():
    entered=threading.Event();release=threading.Event();action=Mock()
    def observe(v):
        entered.set();release.wait(2)
        return ScreenSnapshot(v,"sample","Sample")
    w=UIAWorker(observe_fn=observe)
    t=threading.Thread(target=lambda:w.observe_fresh(3))
    t.start()
    assert entered.wait(2)
    try:
        assert w.run(action,timeout=.05)==(None,False)
    finally:
        release.set();t.join(3);w.stop()
    action.assert_not_called()


def test_event_storm_is_coalesced_without_starvation():
    seen=[]
    m=WinEventMonitor(lambda:seen.append(time.monotonic()),debounce_s=.03)
    deadline=time.monotonic()+.15
    try:
        while time.monotonic()<deadline:
            m._trigger_debounced();time.sleep(.003)
        assert m._dispatch_thread and 1<=len(seen)<=7
    finally:
        m.stop()


def test_reading_full_revision_detects_change_after_preview():
    prefix="Same preview "*100
    assert content_revision(prefix+"old ending")!=content_revision(prefix+"new ending")
    assert content_revision("Words\n    here")==content_revision("Words here")


def test_selection_change_affects_snapshot_fingerprint():
    s=snap(1,button())
    assert replace(s,selection="new selection").fingerprint()!=s.fingerprint()


def test_notepad_dirty_state_is_not_mistaken_for_different_document():
    s=ScreenSnapshot(1,"notepad.exe","notes.txt - Notepad",foreground_hwnd=42)
    dirty=replace(s,observation_version=2,foreground_title="*notes.txt - Notepad")
    assert _same_editor_revision(s,dirty)
    assert not _same_editor_revision(s,replace(dirty,foreground_title="*other.txt - Notepad"))
    assert not _same_editor_revision(s,replace(dirty,foreground_hwnd=43))


def test_model_warmup_lock_is_cancellable(tmp_path):
    from relay.llm.local import LocalRuntime
    runtime=LocalRuntime(tmp_path);ready=threading.Event();release=threading.Event()
    def warming():
        with runtime._lock:
            ready.set();release.wait(3)
    t=threading.Thread(target=warming);t.start()
    assert ready.wait(1)
    cancel=threading.Event();cancel.set();begin=time.monotonic()
    try:
        assert runtime.start(cancel) is None
        assert time.monotonic()-begin<.6
    finally:
        release.set();t.join();runtime.close()
