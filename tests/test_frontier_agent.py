"""Adaptive computer task controller: deterministic fixtures, not a live Windows benchmark."""
from dataclasses import replace
import json
import threading
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from relay.agent.desktop import DesktopAgent, Frame, decode_action
from relay.intent import Kind, parse
from relay.memory.journal import ExecState
from relay.narration.delta import diff
from relay.perception.semantic import Dialog, ScreenSnapshot, UIElement
from relay.safety import PermissionEngine
from relay.session import Session


def button(name="Next", uid=1, **kw):
    return UIElement(uid, name, "Button", (10, 10, 120, 40), window_title="Demo",
                     stable_id=str(uid), **kw)


def snap(version, *elements, title="Demo", focus=None, dialogs=()):
    return ScreenSnapshot(version, "demo.exe", title, focus, list(elements), list(dialogs))


def fixture(screens, responses=()):
    spoken, events = [], []
    worker = NS(observe=Mock(side_effect=screens))
    router = NS(stream=Mock(side_effect=[iter([json.dumps(r)]) for r in responses]))
    executor = NS(agent_invoke=Mock(return_value=NS(state=ExecState.EXECUTED)),
                  type_text=Mock(return_value=NS(state=ExecState.EXECUTED)),
                  press=Mock(), hotkey=Mock())
    session = NS(worker=worker, assistant=NS(router=router), executor=executor,
                 cancel=threading.Event(), emergency=NS(is_engaged=False), ctx=NS(goal=""),
                 apps=NS(entries=[]), ocr=Mock(), engine=PermissionEngine(),
                 verifier=NS(verify=Mock()), runner=NS(say=Mock()),
                 say=lambda text, priority: spoken.append(text),
                 _emit=lambda event, data: events.append((event,data)), _in_steps=False,
                 _from_assistant=False, _pending=None, _offer=None, _capture=None)
    return DesktopAgent(session), session, spoken, events


@pytest.mark.parametrize("invalid", [
    '{"action":"shell","command":"whoami"}',
    '{"action":"click","target":"x","x":1}',
    '{"action":"click","target":"c1","target":"c2"}',
    '{"action":"key","key":"ctrl+shift+delete"}',
    '{"action":"save_as","name":"../../outside"}',
    '{"action":"type","target":"c1","text":"password is abcdef"}',
    '[]',
])
def test_schema_rejects_invalid_actions(invalid):
    with pytest.raises(ValueError):
        decode_action(invalid)


def test_public_projection_never_includes_field_values_or_password_controls():
    normal = UIElement(1,"Search field","Edit",(10,10,120,40),value="private customer data")
    secret = UIElement(2,"Password","Edit",(10,50,120,90),value="mysecret", states={"is_password":True})
    hidden = button("Hidden",3,states={"offscreen":True})
    output = json.dumps(Frame.build(snap(1,normal,secret,hidden,focus=normal),"search").public())
    assert "Search field" in output
    for value in ("private customer data", "mysecret", "Password", "Hidden"):
        assert value not in output


def test_adapts_across_two_changed_screens_and_reports_unverified_goal():
    first, second, third = button("Next"), button("Show preview",2), button("Preview ready",3)
    agent, session, spoken, events = fixture(
        [snap(1,first),snap(2,first),snap(3,second),snap(4,second),
         snap(5,second),snap(6,third),snap(7,third)],
        [{"action":"click","target":"c1"},{"action":"click","target":"c1"},
         {"action":"done","evidence":["c1"]}])
    agent.start("show preview")
    assert agent.task.state == "finished"
    assert session.executor.agent_invoke.call_count == 2
    assert [r.state for r in agent.task.receipts] == ["observed","observed"]
    assert "overall goal still needs your review" in spoken[-1]
    assert all(call.args[1] is False for call in session.verifier.verify.call_args_list)
    assert len([e for e in events if e[0]=="agent.receipt"]) == 2


def test_stale_window_is_never_clicked():
    b = button()
    agent, session, *_ = fixture([snap(2,b,title="Other")])
    agent.task = NS(goal="navigate")
    receipt = agent._execute({"action":"click","target":"c1"},Frame.build(snap(1,b),"navigate"))
    assert receipt.state == "stale"
    session.executor.agent_invoke.assert_not_called()


@pytest.mark.parametrize("el", [button("Send message"),button("Delete"),button("Visually visible",provenance="ocr")])
def test_sensitive_or_ocr_controls_require_user(el):
    agent, session, *_ = fixture([])
    agent.task = NS(goal="navigate")
    receipt = agent._execute({"action":"click","target":"c1"},Frame.build(snap(1,el),"navigate"))
    assert receipt.state == "waiting"
    session.executor.agent_invoke.assert_not_called()


def test_modal_dialog_requires_user_decision():
    b = button("OK")
    agent, session, *_ = fixture([])
    agent.task=NS(goal="navigate")
    receipt=agent._execute({"action":"click","target":"c1"},
        Frame.build(snap(1,b,dialogs=(Dialog("Are you sure?",("OK","Cancel")),)),"navigate"))
    assert receipt.state=="waiting"
    session.executor.agent_invoke.assert_not_called()


def test_cancelled_task_never_overwritten_as_paused():
    agent, session, *_ = fixture([])
    agent.task=NS(state="running",reason="",receipts=[])
    agent.cancel()
    agent._state("paused","unexpected")
    assert agent.task.state=="cancelled"


def test_cancel_after_narration_prevents_click():
    b=button()
    agent, session, *_ = fixture([])
    agent.task=NS(goal="navigate")
    session.runner.say.side_effect=lambda *args,**kwargs:session.cancel.set()
    r=agent._execute({"action":"click","target":"c1"},Frame.build(snap(1,b),"navigate"))
    assert r.state=="cancelled"
    session.executor.agent_invoke.assert_not_called()


def test_mode_commands_and_negated_confirmation():
    assert parse("turn on visually impaired mode").get("state")=="on"
    assert parse("turn off blind mode").get("state")=="off"
    assert parse("toggle accessibility mode").get("state")=="toggle"
    assert parse("automate create a report").kind==Kind.AGENT_TASK
    assert parse("change computer task to research trees").kind==Kind.AGENT_REDIRECT
    assert parse("continue workflow").kind==Kind.WORKFLOW_RESUME
    assert not Session._says_phrase("do not confirm sending","confirm send")
    assert Session._says_phrase("I confirm sending","confirm send")


def test_mode_toggle_persists_and_speaks_without_network():
    s = Session.__new__(Session)
    s.store = Mock()
    s.runner = NS(mode="quick", screen_narration=True)
    s.worker = NS(live=None)
    s.reader = Mock()
    s._answer_cancel = threading.Event()
    s._interrupt_speech = Mock()
    s.ctx = NS(last_narrated=None, references={}, last_ref_key=None)
    s.skills = NS(_last_list=None)
    s._emit = Mock()
    s.say = Mock()
    s.set_accessibility_mode(True)
    assert s.accessibility_mode and s.runner.mode=="guided"
    s.store.set_pref.assert_any_call("visually_impaired_mode","1")
    s.set_accessibility_mode(False)
    assert not s.accessibility_mode and s.runner.mode=="quick"
    assert not s.runner.screen_narration
    s.reader.clear.assert_called_once()
    s._interrupt_speech.assert_called_once()


def test_resume_needs_confirmation_for_uncertain_prior_step():
    s=Session.__new__(Session)
    s._chain_remaining=["type hello"]
    s._chain_ready=False
    s._pending=s._offer=s._capture=None
    s.emergency=NS(is_engaged=False)
    s.cancel=threading.Event()
    s.ask_phrase=Mock()
    s.say=Mock()
    s.run_steps=Mock(return_value=[])
    s.resume_workflow()
    s.run_steps.assert_not_called()
    phrase, summary, callback=s.ask_phrase.call_args.args
    assert phrase=="confirm resume workflow"
    callback()
    s.run_steps.assert_called_once_with(["type hello"])


def test_delta_reports_state_change_and_no_dangerous_default_on_dialog():
    e=UIElement(1,"Sound","CheckBox",(1,1,40,20),states={"toggled":False},stable_id="sound")
    checked=replace(e,states={"toggled":True})
    out=diff(snap(1,e),snap(2,checked,dialogs=[Dialog("Delete file",("Delete","Cancel"))]))
    assert any("Sound is checked" in line for line in out)
    assert not any("Say click Delete" in line for line in out)
