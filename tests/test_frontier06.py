"""Task continuity, visual grounding and independent-oracle regressions.

These fixtures are not an OSWorld score. The separate live benchmark exercises
the actual local model and independently inspects file/pointer effects.
"""
import json
import threading
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from PIL import Image,ImageDraw
from relay.agent.desktop import DesktopAgent,Frame,Task,decode_action
from relay.agent.workspace import Workspace
from relay.agent.live_benchmark import score_transfer,score_visual
from relay.memory.journal import ExecState
from relay.perception.semantic import ScreenSnapshot,UIElement
from relay.perception.vision import VisualFrame
from relay.reading.attention import identity,changed
from relay.safety import PermissionEngine
from relay.session import Session
from relay.intent import parse,Kind


def snapshot(v,app,title,hwnd,el=None,**kw):
    return ScreenSnapshot(v,app,title,el,[el] if el else [],foreground_hwnd=hwnd,**kw)


def session(observations):
    return NS(worker=NS(observe=Mock(side_effect=observations)),uses_local_ai=lambda:True,
        cancel=threading.Event(),emergency=NS(is_engaged=False),say=Mock(),ctx=NS(last_narrated=None),
        engine=PermissionEngine(),executor=NS(type_text=Mock(return_value=NS(state=ExecState.EXECUTED)),agent_insert_capture=Mock(return_value=NS(state=ExecState.EXECUTED)),
        agent_visual_click=Mock(return_value=NS(state=ExecState.EXECUTED)),window_op=Mock(return_value=NS(state=ExecState.EXECUTED))),
        verifier=NS(verify=Mock()),accessibility_mode=False,_BLANK=Session._BLANK,ask_phrase=Mock())


@pytest.mark.parametrize("bad",[
    {"action":"visual_click","x":True,"y":500,"label":"circle"},
    {"action":"visual_click","x":1001,"y":500,"label":"circle"},
    {"action":"visual_click","x":500,"y":500,"label":""},
    {"action":"capture","target":"clipboard","slot":"a"},
    {"action":"insert_capture","target":"document","slot":"a"},
    {"action":"capture","target":"c1","slot":"../x"},
    {"action":"switch_window","window":"123456"},
    {"action":"save_current","name":"../file.txt"},
])
def test_new_actions_have_strict_schema(bad):
    with pytest.raises(ValueError): decode_action(json.dumps(bad))


def test_verified_capture_and_cross_application_insert():
    value="The amber lantern rests beside the cedar shelf."
    source=UIElement(1,value,"Text",(15,15,300,70),stable_id="source")
    start=snapshot(1,"msedge.exe","Source",100,source)
    fresh=replace(start,observation_version=2)
    final=replace(start,observation_version=3)
    edit=UIElement(1,"Text editor","Edit",(20,40,400,300),stable_id="edit",value="")
    dest=snapshot(4,"notepad.exe","destination.txt - Notepad",200,edit)
    dest_fresh=replace(dest,observation_version=5)
    dest_after=replace(dest,observation_version=6,focus=replace(edit,value=value),elements=[replace(edit,value=value)])
    s=session([fresh,final,dest_fresh,dest_after]);a=DesktopAgent(s)
    a.task=Task("Copy the visible sentence from Edge into Notepad")
    r=a._execute({"action":"capture","target":"c1","slot":"fact"},Frame.build(start,a.task.goal))
    assert r.state=="verified" and a.task.workspace.captures["fact"].text==value
    assert value not in json.dumps(a.task.workspace.public())
    r=a._execute({"action":"insert_capture","target":"c1","slot":"fact"},Frame.build(dest,a.task.goal))
    assert r.state=="verified"
    s.executor.agent_insert_capture.assert_called_once_with(edit,value,s.cancel,200)


def test_capture_never_leaks_private_data_or_writes_unsafe_destination():
    ws=Workspace();assert not ws.put("a","person@example.com","edge.exe","Page")
    assert not ws.put("a","password is fake","edge.exe","Page")
    assert ws.put("a","A short public fact","edge.exe","Page")
    e=UIElement(1,"Message","Edit",(1,1,100,100),stable_id="edit")
    start=snapshot(1,"whatsapp.exe","Draft",200,e)
    s=session([replace(start,observation_version=2)]);a=DesktopAgent(s)
    a.task=Task("Copy the fact into WhatsApp",workspace=ws)
    r=a._execute({"action":"insert_capture","target":"c1","slot":"a"},Frame.build(start,a.task.goal))
    assert r.state=="waiting";s.executor.agent_insert_capture.assert_not_called()


def test_same_title_different_window_is_never_clicked():
    e=UIElement(1,"Next","Button",(10,10,100,50),stable_id="next")
    start=snapshot(1,"app.exe","Same",100,e)
    other=snapshot(2,"app.exe","Same",200,e)
    a=DesktopAgent(session([other]));a.task=Task("navigate")
    assert a._fresh_target(Frame.build(start,"navigate"),"c1")[0] is None


def test_visual_point_maps_to_physical_window_and_rejects_pixel_change():
    img=Image.new("RGB",(400,200),"white");ImageDraw.Draw(img).ellipse((170,70,230,130),fill="blue")
    frame=VisualFrame(10,"app.exe","canvas",(-400,100,400,500),img,0)
    assert frame.point(500,500)==(0,300)
    assert frame.point(0,500) is None
    assert frame.same_target(replace(frame,image=img.copy()),500,500)
    moved=img.copy();ImageDraw.Draw(moved).rectangle((175,75,225,125),fill="red")
    assert not frame.same_target(replace(frame,image=moved),500,500)
    assert not frame.same_target(replace(frame,hwnd=11),500,500)


def test_visual_confirmation_refuses_stale_pixels(monkeypatch):
    image=Image.new("RGB",(200,200),"white");ImageDraw.Draw(image).ellipse((75,75,125,125),fill="blue")
    v=VisualFrame(5,"app.exe","Canvas",(0,0,200,200),image,0)
    start=snapshot(1,"app.exe","Canvas",5)
    fresh=replace(start,observation_version=2)
    s=session([fresh]);a=DesktopAgent(s);a.task=Task("Click the visible icon")
    a._visual_frame=v;a._vision_observed=True
    receipt=a._execute({"action":"visual_click","x":500,"y":500,"label":"blue circle"},Frame.build(start,a.task.goal))
    assert receipt.state=="waiting" and s.ask_phrase.call_args.args[0]=="confirm visual click"
    a.task.state="waiting"
    altered=Image.new("RGB",image.size,"red")
    monkeypatch.setattr("relay.perception.vision.capture_frame",lambda _:replace(v,image=altered))
    s.ask_phrase.call_args.args[2]()
    s.executor.agent_visual_click.assert_not_called()


def test_visual_unknown_never_executes_without_local_image():
    s=session([]);s.uses_local_ai=lambda:False
    a=DesktopAgent(s);a.task=Task("Click an icon")
    assert a._execute({"action":"visual_click","x":500,"y":500,"label":"icon"},Frame.build(snapshot(1,"app.exe","Canvas",5),a.task.goal)).state=="stale"
    s.ask_phrase.assert_not_called();s.executor.agent_visual_click.assert_not_called()


def test_attention_ignores_animation_but_detects_same_title_new_content():
    doc=UIElement(1,"Article","Document",(0,0,800,600),value="First article",stable_id="doc")
    old=snapshot(1,"chrome.exe","Same title",10,doc)
    idle=replace(old,observation_version=2,elements=[doc,UIElement(2,"Clock","Text",(1,1,10,10),value="11:00")])
    assert not changed(identity(old),identity(idle))
    new=replace(old,observation_version=3,focus=replace(doc,value="Different article"),elements=[replace(doc,value="Different article")])
    assert changed(identity(old),identity(new))
    assert changed(identity(old),identity(replace(old,foreground_hwnd=11)))


def test_independent_oracle_does_not_accept_model_or_partial_output(tmp_path):
    dest=tmp_path/"actual.txt";dest.write_text("The expected sentence plus extra words.")
    assert not score_transfer(dest,"The expected sentence.")
    dest.write_text("The expected sentence.",encoding="utf-8")
    assert score_transfer(dest,"The expected sentence.")
    assert score_visual(["correct"]) and not score_visual(["wrong","correct"]) and not score_visual([])


def test_natural_cross_app_and_visual_requests_reach_agent():
    assert parse("copy this paragraph into Notepad").kind==Kind.AGENT_TASK
    assert parse("click the teal circle on the canvas").kind==Kind.AGENT_TASK
