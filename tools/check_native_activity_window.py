#!/usr/bin/env python3
"""Exercise real native desktop popup creation against an isolated local lab.

Use PTS_TEST_PKA for an optional user-owned activity; otherwise the original
synthetic activity test fixture is used. Run with xvfb-run on Linux.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"tests"))
from netsim.lab_import import import_pkt
from test_activity_interoperability import ActivityImportTests
import desktop
from PyQt6.QtCore import QEventLoop,QTimer,Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication,QMainWindow
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import QWebEngineProfile


def run(base,lab,synthetic):
    errors=[]
    app=None
    def js(view,expression):
        result=[]
        loop=QEventLoop()
        def done(value):
            result.append(value);loop.quit()
        timer=QTimer()
        timer.setSingleShot(True);timer.timeout.connect(loop.quit);timer.start(3000)
        view.page().runJavaScript(expression,done);loop.exec();timer.stop()
        if not result:raise TimeoutError(expression)
        return result[0]
    def wait(fn,label,seconds=6):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            result=fn()
            if result:return result
            QTest.qWait(70)
        raise AssertionError("Timed out: "+label)
    def popup():
        return next((w for w in app.topLevelWidgets() if isinstance(w,QWebEngineView) and w.isVisible()
                     and w.url().path()=="/activity.html"),None)
    def check():
        try:
            main=wait(lambda:next((w for w in app.topLevelWidgets() if isinstance(w,QMainWindow)),None),"main window")
            view=main.centralWidget()
            wait(lambda:js(view,"!!window.PacketTrackerActivity&&!document.getElementById('activityBtn').hidden"),"main ready")
            theme=js(view,r"""(()=>{
              const sheet=document.querySelector('link[href="/neutral-chrome.css"]');
              if(!sheet||!sheet.sheet)return null;
              const canvas=()=>[...document.querySelectorAll('#workspace,#nodes,#wires,#nodes .node,#nodes img,#wires path,#wires line,#wires polygon,#wires circle')].map(e=>{
                const c=getComputedStyle(e);return [c.backgroundColor,c.color,c.stroke,c.fill,c.filter,e.getAttribute('src')]
              });
              const after=canvas();sheet.sheet.disabled=true;const before=canvas();sheet.sheet.disabled=false;
              const grey=value=>{const c=value.match(/^rgb\((\d+), (\d+), (\d+)\)$/);return c&&c[1]===c[2]&&c[2]===c[3]};
              const areas=['#menuBar','#mainToolbar','#toolRail','#workspaceTabs','#timeStrip','#bottomDock','#categoryColumn','#subPalette','#scenarioPane','#pduPane','#statusBar'];
              return {canvasPreserved:JSON.stringify(before)===JSON.stringify(after),
                neutral:areas.every(sel=>{const c=getComputedStyle(document.querySelector(sel));return grey(c.backgroundColor)&&c.backgroundImage==='none'}),
                backgrounds:areas.map(sel=>[sel,getComputedStyle(document.querySelector(sel)).backgroundColor])};
            })()""")
            assert theme and theme["canvasPreserved"] and theme["neutral"],theme
            print("NEUTRAL CHROME PASS",theme["backgrounds"],flush=True)
            width=js(view,"document.getElementById('workspace').getBoundingClientRect().width")
            js(view,"document.getElementById('activityBtn').click()")
            activity=wait(popup,"native activity popup")
            wait(lambda:js(activity,"!document.getElementById('ptActivityCheck').disabled"),"instructions loaded")
            assert js(activity,"getComputedStyle(document.querySelector('.pt-activity-header')).backgroundColor")== "rgb(28, 28, 28)"
            assert activity.isWindow() and activity.parentWidget() is None
            assert activity.windowModality()==Qt.WindowModality.NonModal
            assert not activity.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
            assert js(view,"document.getElementById('workspace').getBoundingClientRect().width")==width
            assert js(view,"(()=>{const w=document.querySelector('#workspace'),r=w.getBoundingClientRect();return w.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2))})()")
            assert js(activity,"document.querySelectorAll('#ptActivityPages button').length")==len(lab.activity["pages"])
            assert js(activity,"document.querySelector('#ptActivityText').children.length")==0
            # Geometry requests are verified on X11/Xvfb; Wayland compositor
            # decides actual placement. No forced always-on-top or modality.
            activity.move(45,65);activity.resize(560,620);QTest.qWait(200)
            assert activity.width()==560 and activity.height()==620
            assert activity.x()==45 and activity.y()==65
            activity.showMinimized();QTest.qWait(150);assert activity.isMinimized()
            activity.showNormal()
            js(activity,"document.querySelector('#ptActivityNext').click()")
            js(activity,"document.querySelector('#ptActivityReview').click()")
            wait(lambda:js(activity,"document.getElementById('ptActivityStatus').textContent==='Study progress saved.'"),"review saved")
            before=json.load(urlopen(base+'/api/activity',timeout=2))['activity']
            request=Request(base+'/api/activity/action',data=json.dumps({
                'action':'mark_page','page':1,'reviewed':False,'activity_id':'0'*64
            }).encode(),headers={'Content-Type':'application/json'},method='POST')
            try:
                with urlopen(request,timeout=2):raise AssertionError('Stale activity identity accepted')
            except HTTPError as exc:
                assert exc.code==400
                exc.close()
            assert json.load(urlopen(base+'/api/activity',timeout=2))['activity']['completed_pages']==before['completed_pages']
            initial=js(activity,"document.getElementById('ptActivityCheckCount').textContent")
            if synthetic:
                js(view,"command('ip R1 g0/0 192.0.2.254/24')")
                wait(lambda:json.load(urlopen(base+'/api/activity',timeout=2))['activity']['supported_passed']==lab.activity['checks'].__len__(),"main configuration updated")
            js(activity,"document.getElementById('ptActivityCheck').click()")
            wait(lambda:js(activity,"document.getElementById('ptActivityStatus').textContent.startsWith('Checked current configuration')"),"results refreshed")
            if synthetic:assert initial!=js(activity,"document.getElementById('ptActivityCheckCount').textContent")
            if synthetic and os.environ.get("PT_PUBLIC_ACTIVITY_SCREENSHOT"):
                activity.resize(920,720)
                QTest.qWait(250)
                assert activity.grab().save(os.environ["PT_PUBLIC_ACTIVITY_SCREENSHOT"])

            # Repeated clicks must not spawn duplicate windows.
            js(view,"document.getElementById('activityBtn').click()");QTest.qWait(200)
            assert popup() is activity
            activity.close();QTest.qWait(250)
            assert popup() is None
            js(view,"document.getElementById('activityBtn').click()")
            reopened=wait(popup,"reopen")
            wait(lambda:js(reopened,"!document.getElementById('ptActivityCheck').disabled"),"reopened activity ready")
            assert js(reopened,"document.getElementById('ptActivityPosition').textContent").startswith("Section 2")
            assert js(reopened,"document.getElementById('ptActivityReview').checked")
            assert js(reopened,"document.getElementById('ptActivityText').textContent")==lab.activity["pages"][1]["text"]
            print("PASS: real parentless non-modal Qt activity window; movable/resizable/minimisable, no duplicates, main canvas interactive, section and review retained, results checked",flush=True)
            # Explicit in-page Close also closes the native popup.
            js(reopened,"document.getElementById('ptActivityClose').click()")
            wait(lambda:popup() is None,"close button")
        except Exception as exc:
            errors.append(repr(exc))
            import traceback
            traceback.print_exc()
        finally:
            for w in app.topLevelWidgets():
                if isinstance(w,QWebEngineView):w.close()
            app.exit(1 if errors else 0)
    def create(*args,**kwargs):
        nonlocal app
        app=QApplication(*args,**kwargs)
        profile=QWebEngineProfile.defaultProfile()
        profile.setPersistentStoragePath(os.environ["PT_ACTIVITY_TEST_PROFILE"])
        profile.setCachePath(os.environ["PT_ACTIVITY_TEST_PROFILE"]+"/cache")
        QTimer.singleShot(50,check)
        return app
    with patch("PyQt6.QtWidgets.QApplication",create):
        rc=desktop.desktop_window(base)
    if errors or rc:raise AssertionError(errors or rc)


def main():
    p=os.environ.get("PTS_TEST_PKA")
    original=Path(p).read_bytes() if p else ActivityImportTests().synthetic_activity()
    lab,_=import_pkt(original,filename=Path(p).name if p else "Demo CCNA.pka")
    with tempfile.TemporaryDirectory(prefix="pt-native-activity-") as tmp:
        root=Path(tmp);state=root/"lab.json";ready=root/"ready.json"
        lab.save(str(state))
        proc=subprocess.Popen([sys.executable,str(ROOT/"desktop.py"),"--server","--port","0","--state",str(state),"--ready-file",str(ready)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if ready.exists():break
                if proc.poll() is not None:raise RuntimeError("isolated server exited")
                time.sleep(.05)
            base="http://127.0.0.1:"+str(json.loads(ready.read_text())["port"])
            os.environ["PT_ACTIVITY_TEST_PROFILE"]=str(root/"qt")
            run(base,lab,not p)
        finally:
            proc.terminate();proc.wait(timeout=5)
    if p:assert hashlib.sha256(Path(p).read_bytes()).digest()==hashlib.sha256(original).digest()
if __name__=="__main__":main()
