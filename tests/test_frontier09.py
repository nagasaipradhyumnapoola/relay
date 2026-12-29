"""Grounded intelligence regressions; OS effects tested independently in CI."""
from dataclasses import replace
import json
import random
import threading
import time
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from PIL import Image,ImageDraw

from relay.agent.desktop import DesktopAgent,Frame,Receipt,Task,decode_action
from relay.agent.fastpath import compile_steps,ground
from relay.agent.transfer import parse_transfer,action_for
from relay.agent.workspace import Workspace
from relay.perception.semantic import ScreenSnapshot,UIElement
from relay.perception.visual_grounding import direct_target,locate
from relay.perception.vision import VisualFrame
from relay.system.windows import WindowInfo
from relay.intent import parse,Kind
from relay.memory.journal import ExecState
from tests.test_frontier_agent import fixture,button,snap


@pytest.mark.parametrize("color,shape,fill",[("teal","circle","#087e83"),("red","square","#e61818"),
    ("green","rectangle","#20a020"),("blue","circle","#2050d9"),("orange","square","#d78926")])
def test_visual_grounding_random_positions_and_scale(color,shape,fill):
    rng=random.Random(15)
    for _ in range(12):
        w,h=rng.choice([(640,400),(1000,700),(1280,900)])
        x,y=rng.randint(100,w-100),rng.randint(90,h-90)
        rad=rng.randint(25,55)
        im=Image.new("RGB",(w,h),"white")
        d=ImageDraw.Draw(im)
        if shape=="circle":
            d.ellipse((x-rad,y-rad,x+rad,y+rad),fill=fill)
        elif shape=="square":
            d.rectangle((x-rad,y-rad,x+rad,y+rad),fill=fill)
        else:
            d.rectangle((x-rad,y-rad//2,x+rad,y+rad//2),fill=fill)
        vf=VisualFrame(1,"app.exe","Canvas",(50,80,w+50,h+80),im,time.monotonic())
        a=locate(vf,direct_target(f"click the {color} {shape} on the canvas"))
        assert a is not None
        px,py=vf.point(a["x"],a["y"])
        assert abs(px-x-50)<=3 and abs(py-y-80)<=3


def test_ambiguous_visual_candidates_and_multi_step_goal_abstain():
    im=Image.new("RGB",(480,300),"white")
    d=ImageDraw.Draw(im)
    d.ellipse((40,80,120,160),fill="#087e83")
    d.ellipse((300,80,380,160),fill="#087e83")
    vf=VisualFrame(1,"app.exe","Canvas",(0,0,480,300),im,0)
    assert locate(vf,direct_target("click the teal circle")) is None
    assert direct_target("click the teal circle then click Save") is None
    assert direct_target("don't click the teal circle") is None


def test_direct_visual_skips_inference():
    im=Image.new("RGB",(400,300),"white")
    ImageDraw.Draw(im).ellipse((140,100,240,200),fill="#087e83")
    vf=VisualFrame(1,"app.exe","Canvas",(0,0,400,300),im,0)
    s=NS(assistant=NS(router=NS(stream=Mock())),uses_local_ai=lambda:True,cancel=threading.Event())
    a=DesktopAgent(s,visual_provider=lambda _:vf);a.task=Task("Visually click the teal circle")
    action=a._decide(Frame.build(ScreenSnapshot(1,"app.exe","Canvas",foreground_hwnd=1),a.task.goal),None)
    assert action["action"]=="visual_click"
    assert a.task.model_calls==0 and a.task.visual_groundings==1
    s.assistant.router.stream.assert_not_called()


def test_small_semantic_screen_uses_text_not_full_image():
    s=NS(assistant=NS(router=NS(stream=Mock(return_value=iter(['{"action":"click","target":"c1"}'])))),
         uses_local_ai=lambda:True,cancel=threading.Event())
    provider=Mock(side_effect=AssertionError("unnecessary screenshot"))
    a=DesktopAgent(s,visual_provider=provider);a.task=Task("Show the next screen")
    a._decide(Frame.build(snap(1,button("Next")),a.task.goal),None)
    assert a.task.model_calls==1
    provider.assert_not_called()


def test_toggle_desired_state_already_true_never_clicks():
    el=replace(button("Show grid"),role="CheckBox",states={"toggled":True})
    a,s,_,_=fixture([snap(2,el)])
    a.task=Task("turn on Show grid")
    f=Frame.build(snap(1,el),a.task.goal)
    r=a._execute(ground(compile_steps(a.task.goal)[0],f),f)
    assert r.state=="verified"
    s.executor.agent_invoke.assert_not_called()


def test_toggle_is_verified_against_desired_state():
    el=replace(button("Show grid"),role="CheckBox",states={"toggled":False})
    on=replace(el,states={"toggled":True})
    a,s,_,_=fixture([snap(2,el),snap(3,el),snap(4,on)])
    s.executor.agent_set_toggle=Mock(return_value=NS(state=ExecState.EXECUTED))
    a.task=Task("turn on Show grid")
    r=a._execute({"action":"set_toggle","target":"c1","state":"on"},Frame.build(snap(1,el),a.task.goal))
    assert r.state=="verified"
    s.executor.agent_set_toggle.assert_called_once()
    with pytest.raises(ValueError):
        decode_action('{"action":"set_toggle","target":"c1","state":"flip"}')


def test_exact_transfer_derives_capture_switch_focus_insert():
    txt="A copper bird sits on a blue fence."
    source=UIElement(1,txt,"Text",(1,1,500,100),stable_id="text")
    goal="Copy the exact sentence beginning A copper from the current page into the open Notepad notes.txt."
    intent=parse_transfer(goal,{"notepad.exe":("notepad",)})
    assert intent
    w=WindowInfo(20,"notes.txt - Notepad","notepad.exe")
    wrong=WindowInfo(21,"other.txt - Notepad","notepad.exe")
    fs=Frame.build(ScreenSnapshot(1,"edge.exe","Source",elements=[source],foreground_hwnd=1),goal,windows=[wrong,w])
    ws=Workspace()
    assert action_for(intent,fs,ws,[])=={"action":"capture","target":"c1","slot":"exact_text"}
    assert ws.put("exact_text",txt,"edge.exe","Source")
    assert action_for(intent,fs,ws,[])=={"action":"switch_window","window":"w2"}
    e=UIElement(1,"Editor","Edit",(1,1,400,300),stable_id="edit")
    d=ScreenSnapshot(2,"notepad.exe",w.title,e,[e],foreground_hwnd=20)
    f=Frame.build(d,goal,windows=[wrong,w])
    assert action_for(intent,f,ws,[])=={"action":"insert_capture","target":"c1","slot":"exact_text"}
    assert action_for(intent,f,ws,[Receipt("insert_capture","verified","present")])=={"action":"done","evidence":[]}
    assert txt not in json.dumps(ws.public())


def test_transfer_ambiguity_and_complex_instruction_abstain():
    goal="Copy the text beginning A fox into the open Notepad."
    intent=parse_transfer(goal,{"notepad.exe":("notepad",)})
    e=UIElement(1,"A fox jumps","Text",(1,1,200,30),stable_id="1")
    other=replace(e,name="A fox sleeps",bbox=(1,50,200,80),stable_id="2")
    f=Frame.build(snap(1,e,other),goal)
    assert action_for(intent,f,Workspace(),[]) is None
    assert parse_transfer(goal+" Then send it to Bob.",{"notepad.exe":("notepad",)}) is None


def test_receipts_keep_grounded_subject_not_generated_content():
    first,second=button("Next"),button("Details",2)
    a,s,_,_=fixture([snap(1,first),snap(2,first),snap(3,second),snap(4,second)])
    a.start("click Next")
    assert a.task.receipts[0].subject=="Next"


def test_natural_outcome_tasks_route_to_adaptive_controller():
    assert parse("I want the list ordered by newest modification first.").kind==Kind.AGENT_TASK
    assert parse("Switch to the open window titled Quarterly report.").kind==Kind.AGENT_TASK
    assert parse("Sort the list by date.").kind==Kind.AGENT_TASK
    assert parse("What is the capital of India?").kind==Kind.ASK


def test_ambiguous_direct_visual_never_delegates_a_guess_to_model():
    im=Image.new("RGB",(500,300),"white")
    d=ImageDraw.Draw(im)
    d.ellipse((40,70,130,160),fill="#087e83")
    d.ellipse((320,70,410,160),fill="#087e83")
    vf=VisualFrame(1,"app.exe","Canvas",(0,0,500,300),im,0)
    s=NS(assistant=NS(router=NS(stream=Mock())),uses_local_ai=lambda:True,cancel=threading.Event())
    a=DesktopAgent(s,visual_provider=lambda _:vf);a.task=Task("Visually click the teal circle")
    assert a._decide(Frame.build(ScreenSnapshot(1,"app.exe","Canvas"),a.task.goal),None)["action"]=="ask"
    assert "Several matching" in a._trusted_question
    s.assistant.router.stream.assert_not_called()


def test_long_voice_goals_use_unbiased_wider_beam():
    import numpy as np
    from relay.audio.stt import WhisperSTT,SAMPLE_RATE
    stt=WhisperSTT()
    stt._transcribe=Mock(return_value="decoded")
    stt.transcribe_command(np.zeros(SAMPLE_RATE))
    assert stt._transcribe.call_args.args[-2:]==(None,5)
    stt.transcribe_command(np.zeros(SAMPLE_RATE*8))
    assert stt._transcribe.call_args.args[-2:]==(None,5)
    stt.transcribe_content(np.zeros(SAMPLE_RATE*8),beam_size=10)
    assert stt._transcribe.call_args.args[-2:]==(None,10)


def test_document_only_accessibility_tree_extracts_exact_sentence():
    from relay.agent.transfer import extract_match
    goal="Copy the exact sentence beginning The amber from the current page into the open Notepad."
    intent=parse_transfer(goal,{"notepad.exe":("notepad",)})
    doc=UIElement(1,"Article","Document",(1,1,600,400),value="Heading\nThe amber lamp shines. The blue bird flies.",stable_id="doc")
    f=Frame.build(snap(1,doc),goal)
    assert action_for(intent,f,Workspace(),[])=={"action":"capture","target":"document","slot":"exact_text"}
    assert extract_match(doc.value,intent)=="The amber lamp shines."
    assert extract_match("The amber lamp shines. The amber fox runs.",intent) is None
    assert extract_match("The amber incomplete",intent) is None


@pytest.mark.parametrize("goal,option,wrong",[
    ("I want these records ordered from most recent to oldest.","Newest first","Oldest first"),
    ("Sort files by newest modification first","Date modified, newest first","Date modified, oldest first"),
    ("Order the results from oldest to newest","Earliest first","Latest first"),
    ("Arrange the list Z to A","Name Z to A","Name A to Z"),
])
def test_order_goal_grounds_the_desired_direction(goal,option,wrong):
    from relay.agent.ordering import action_for
    f1=Frame.build(snap(1,button("Sort records"),button("Filter")),goal)
    a=action_for(goal,f1,[])
    assert f1.controls[a["target"]].name=="Sort records"
    f2=Frame.build(snap(2,button("Sort records"),button(wrong),button(option)),goal)
    a=action_for(goal,f2,[Receipt("click","observed","menu opened")])
    assert f2.controls[a["target"]].name==option
    assert action_for("Do not "+goal,f2,[]) is None
    assert action_for(goal+" then send an email",f2,[]) is None


def test_order_already_visible_is_not_repeated():
    from relay.agent.ordering import action_for
    goal="Sort by newest first"
    state=replace(button("Current order: newest first"),role="Text")
    f=Frame.build(snap(1,button("Sort"),state),goal)
    assert action_for(goal,f,[])["action"]=="done"


def test_contextual_click_retry_requires_exact_acoustic_alternative():
    from relay.audio.navigation import click_target,nearby_labels,exact_retry
    from relay.intent.compound import split_steps
    original="Click Next, Artable."
    labels=["Next article","Wrong article","Exit"]
    target=click_target(original)
    hints=nearby_labels(target,labels)
    assert hints==("Next article",)
    assert exact_retry(original,"Click next article.",hints)=="click Next article"
    assert exact_retry(original,"Click wrong article.",hints)==original
    assert nearby_labels("next article",labels)==()
    assert nearby_labels(target,["Next article","Next article"])==()
    assert split_steps(original) is None
    assert split_steps("Read the page, next click Settings")==["Read the page","click Settings"]


def test_capture_unicode_input_never_uses_clipboard():
    from relay.executor.input_backend import unicode_inputs,KEYEVENTF_UNICODE,KEYEVENTF_KEYUP
    text="A\u03a9\U0001f642"
    events=unicode_inputs(text)
    units=[int.from_bytes(text.encode("utf-16-le")[i:i+2],"little")
           for i in range(0,len(text.encode("utf-16-le")),2)]
    assert len(events)==2*len(units)
    for i,unit in enumerate(units):
        assert events[2*i].u.ki.wScan==unit
        assert events[2*i].u.ki.dwFlags==KEYEVENTF_UNICODE
        assert events[2*i+1].u.ki.dwFlags==KEYEVENTF_UNICODE|KEYEVENTF_KEYUP


@pytest.mark.parametrize("existing",["","Existing draft."])
def test_native_capture_insertion_preserves_existing_content(monkeypatch,existing):
    import sys
    from relay.executor import uia_actions
    vp=NS(Value=existing,IsReadOnly=False,SetValue=Mock())
    ctrl=NS(HasKeyboardFocus=True,GetValuePattern=lambda:vp)
    monkeypatch.setattr(uia_actions,"_walk_find",lambda *args,**kwargs:ctrl)
    monkeypatch.setitem(sys.modules,"uiautomation",NS(GetFocusedControl=lambda:ctrl))
    send=Mock()
    ok,_=uia_actions.insert_capture("Editor","Edit",(0,0,1,1),"Captured text",lambda:True,send)
    assert ok
    if existing:
        vp.SetValue.assert_not_called();send.assert_called_once_with("Captured text")
    else:
        vp.SetValue.assert_called_once_with("Captured text");send.assert_not_called()


def test_uncertain_native_insertion_is_never_repeated(monkeypatch):
    import sys
    from relay.executor import uia_actions
    vp=NS(Value="",IsReadOnly=False,SetValue=Mock(side_effect=RuntimeError("unknown result")))
    ctrl=NS(HasKeyboardFocus=True,GetValuePattern=lambda:vp)
    monkeypatch.setattr(uia_actions,"_walk_find",lambda *args,**kwargs:ctrl)
    monkeypatch.setitem(sys.modules,"uiautomation",NS(GetFocusedControl=lambda:ctrl))
    send=Mock()
    ok,_=uia_actions.insert_capture("Editor","Edit",(0,0,1,1),"Captured text",lambda:True,send)
    assert not ok
    send.assert_not_called()


def test_independent_transfer_oracle_requires_stable_exact_disk_content(tmp_path):
    import threading
    from relay.agent.live_benchmark import score_transfer_settled
    dst=tmp_path/"editor.txt"
    text="A checked sentence from a separate application."
    dst.write_text("",encoding="utf-8")
    timer=threading.Timer(.12,lambda:dst.write_text(text,encoding="utf-8"))
    timer.start()
    try:
        assert score_transfer_settled(dst,text,timeout=.8)
    finally:
        timer.join()
    dst.write_text(text+" EXTRA",encoding="utf-8")
    assert not score_transfer_settled(dst,text,timeout=.25)

def test_navigation_hierarchy_uses_current_native_evidence_without_model():
    from relay.agent.navigation import action_for, intent, evidence
    goal="Show the keyboard accessibility options in this app."
    phase1=Frame.build(snap(1,button("Accessibility"),button("Audio",2)),goal)
    a=action_for(goal,phase1,[])
    assert phase1.controls[a["target"]].name=="Accessibility"
    receipts=[Receipt("click","observed","panel opened",subject="Accessibility")]
    phase2=Frame.build(snap(2,button("Keyboard accessibility",3),button("Display accessibility",4)),goal)
    a=action_for(goal,phase2,receipts)
    assert phase2.controls[a["target"]].name=="Keyboard accessibility"
    receipts.append(Receipt("click","observed","changed",subject="Keyboard accessibility"))
    phase3=Frame.build(snap(3,UIElement(5,"Keyboard accessibility enabled","Text",(0,0,200,20))),goal)
    assert action_for(goal,phase3,receipts)["action"]=="done"
    assert not evidence(intent(goal),phase3,[])

def test_navigation_abstains_for_ambiguous_mixed_and_mutating_goals():
    from relay.agent.navigation import action_for, intent
    goal="Show the keyboard accessibility options in this app."
    assert action_for(goal,Frame.build(snap(1,button("Keyboard"),button("Accessibility",2)),goal),[]) is None
    for g in ["Show the keyboard options and delete everything","Change keyboard settings","Open security settings","Open Calculator"]:
        assert intent(g) is None
    toggle=replace(button("Keyboard accessibility"),states={"toggled":False})
    assert action_for(goal,Frame.build(snap(1,toggle),goal),[]) is None
    assert action_for(goal,Frame.build(snap(1,button("Keyboard accessibility")),goal),[Receipt("click","observed","already activated",subject="Keyboard accessibility")]) is None

def test_stale_navigation_and_sort_can_recover_without_repeating_a_mutation():
    from relay.agent.ordering import action_for
    goal="Sort the records by newest modification first"
    f=Frame.build(snap(1,button("Sort by")),goal)
    assert action_for(goal,f,[Receipt("click","stale","no input",subject="Sort records")])["action"]=="click"
    assert action_for(goal,f,[Receipt("click","observed","input sent",subject="Sort records")]) is None

def test_capture_waits_for_late_same_window_document():
    goal="Copy the exact sentence beginning The from the current page into the open Notepad."
    sentence="The blue lantern is beside the window."
    doc=UIElement(1,"Article","Document",(1,1,500,200),stable_id="doc")
    a,s,*_=fixture([snap(2,doc),snap(3,doc),snap(4,doc)])
    a.task=Task(goal);s.uses_local_ai=lambda:True
    s.worker.run=Mock(side_effect=[(("Demo",""),True),(("Demo",sentence),True),(("Demo",sentence),True)])
    result=a._capture({"target":"document","slot":"exact_text"},Frame.build(snap(1,doc),goal))
    assert result.state=="verified"
    assert a.task.workspace.captures["exact_text"].text==sentence

def test_capture_never_retries_into_a_different_window():
    goal="Copy the exact sentence beginning The from the current page into the open Notepad."
    doc=UIElement(1,"Article","Document",(1,1,500,200),stable_id="doc")
    a,s,*_=fixture([snap(2,doc),snap(3,doc,title="Other page")])
    a.task=Task(goal);s.uses_local_ai=lambda:True
    s.worker.run=Mock(return_value=(("Demo",""),True))
    result=a._capture({"target":"document","slot":"exact_text"},Frame.build(snap(1,doc),goal))
    assert result.state=="stale" and not a.task.workspace.captures
    s.worker.run.assert_called_once()
