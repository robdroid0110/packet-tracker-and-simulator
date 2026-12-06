#!/usr/bin/env python3
"""Native Qt WebEngine acceptance for the AI connection dialog.

Uses a temporary lab and a fake Tailscale executable. Never enables real Funnel.
Run under xvfb-run on Linux or in a suitable graphical session.
"""
import json,os,subprocess,sys,tempfile,time
from pathlib import Path
from PyQt6.QtCore import QEventLoop,QTimer,QUrl,Qt,QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication,QMainWindow
from PyQt6.QtWebEngineWidgets import QWebEngineView

ROOT=Path(__file__).resolve().parents[1]

def main():
    with tempfile.TemporaryDirectory(prefix="pt-native-ai-") as temp:
        root=Path(temp);ready=root/"ready.json";marker=root/"route.json";fake=root/"tailscale"
        fake.write_text("#!"+sys.executable+"\n"+'''import sys,json,signal,time,os
from pathlib import Path
p=Path(os.environ["PT_FAKE_FUNNEL"])
a=sys.argv[1:]
if a==["status","--json"]:print(json.dumps({"BackendState":"Running","Self":{"DNSName":"packet-native.example.ts.net."}}))
elif a==["serve","status","--json"]:
 d={"TCP":{"443":{}}}
 if p.exists():d["Foreground"]={"owned":json.loads(p.read_text())}
 print(json.dumps(d))
elif len(a)==3 and a[:2]==["funnel","--https=8443"] and a[2].startswith("http://127.0.0.1:"):
 h="packet-native.example.ts.net:8443"
 def stop(*args):
  p.unlink(missing_ok=True);sys.exit(0)
 signal.signal(signal.SIGTERM,stop)
 p.write_text(json.dumps({"TCP":{"8443":{}},"Web":{h:{"Handlers":{"/":{"Proxy":a[2]}}}},"AllowFunnel":{h:True}}))
 while True:time.sleep(.1)
else:sys.exit(9)
''')
        fake.chmod(0o700)
        env={**os.environ,"PATH":str(root)+os.pathsep+os.environ.get("PATH",""),"PT_FAKE_FUNNEL":str(marker)}
        proc=subprocess.Popen([sys.executable,str(ROOT/"desktop.py"),"--server","--port","0",
            "--state",str(root/"lab.json"),"--ready-file",str(ready)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if ready.exists():break
                if proc.poll() is not None:raise RuntimeError("Private simulator exited")
                time.sleep(.05)
            port=json.loads(ready.read_text())["port"]
            app=QApplication(sys.argv[:1]);win=QMainWindow();view=QWebEngineView(win);win.setCentralWidget(view);win.resize(1600,900);win.show()
            page=view.page()
            def js(expr):
                loop=QEventLoop();out=[]
                def done(x):out.append(x);loop.quit()
                page.runJavaScript(expr,done);timer=QTimer();timer.setSingleShot(True);timer.timeout.connect(loop.quit);timer.start(5000);loop.exec();timer.stop()
                if not out:raise TimeoutError("Qt JavaScript timeout")
                return out[0]
            def wait(expr,seconds=12):
                deadline=time.monotonic()+seconds
                while time.monotonic()<deadline:
                    if js(expr):return
                    QTest.qWait(80)
                raise AssertionError("Timed out: "+expr+" / "+str(js("document.querySelector('#aiStatus')?.textContent")))
            view.setUrl(QUrl(f"http://127.0.0.1:{port}"))
            wait("document.readyState==='complete'&&!!document.getElementById('aiConnectBtn')")
            # Native pointer click on the toolbar button; all further actions
            # exercise the actual dialog controls inside Qt's WebEngine.
            xy=js("(()=>{const b=document.getElementById('aiConnectBtn');b.scrollIntoView();const r=b.getBoundingClientRect();return [Math.round(r.x+r.width/2),Math.round(r.y+r.height/2)]})()")
            QTest.mouseClick(view.focusProxy() or view,Qt.MouseButton.LeftButton,pos=QPoint(*xy))
            wait("document.querySelector('.ai-connect-dialog').open&&document.getElementById('aiStatus').textContent==='Ready'")
            assert str(port) in js("document.getElementById('aiConfig').value")
            js("document.getElementById('aiWrite').click()")
            wait("document.getElementById('aiConfig').value.includes('--write')")
            js("document.getElementById('aiWrite').click()")
            wait("!document.getElementById('aiConfig').value.includes('--write')")
            js("document.getElementById('aiInvestigations').click()")
            wait("document.getElementById('aiConfig').value.includes('--investigations')")
            js("document.getElementById('aiInvestigations').click()")
            wait("!document.getElementById('aiConfig').value.includes('--investigations')")
            js("document.getElementById('aiMode').value='remote';document.getElementById('aiMode').dispatchEvent(new Event('change'));window.confirm=()=>true")
            wait("!document.getElementById('aiStart').disabled")
            js("document.getElementById('aiStart').click()")
            wait("document.getElementById('aiURL').value==='https://packet-native.example.ts.net:8443/mcp'")
            js("document.getElementById('aiPair').click()")
            wait("document.getElementById('aiCode').value.length===43")
            js("document.getElementById('aiStop').click()")
            wait("document.getElementById('aiRemoteStatus').textContent.startsWith('Remote access off')&&document.getElementById('aiStop').disabled")
            assert not marker.exists()
            assert js("document.getElementById('aiCode').value")==""
            print("NATIVE QT AI CONNECTION PASS: local setup, read/write toggle, remote route, pairing, revoke")
            win.close();app.processEvents()
        finally:
            proc.terminate();proc.wait(timeout=10)

if __name__=="__main__":main()
