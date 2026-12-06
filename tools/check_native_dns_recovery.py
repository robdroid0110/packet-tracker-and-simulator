#!/usr/bin/env python3
"""Native Qt desktop acceptance for the isolated DNS recovery sample."""
import json, os, subprocess, sys, tempfile, time
from pathlib import Path
from PyQt6.QtCore import QEventLoop, QTimer, QUrl, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from PyQt6.QtWebEngineWidgets import QWebEngineView

ROOT=Path(__file__).resolve().parents[1]

def main():
    with tempfile.TemporaryDirectory(prefix="pt-native-dns-") as directory:
        ready=Path(directory)/"ready.json"
        server=subprocess.Popen([sys.executable,str(ROOT/"desktop.py"),"--server","--port","0",
            "--state",str(Path(directory)/"lab.json"),"--ready-file",str(ready)],cwd=ROOT,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if ready.exists():break
                if server.poll() is not None:raise RuntimeError("test server exited")
                time.sleep(.05)
            url="http://127.0.0.1:"+str(json.loads(ready.read_text())["port"])
            app=QApplication(sys.argv[:1])
            view=QWebEngineView()
            view.setWindowTitle("Packet Tracker - isolated DNS desktop test")
            view.resize(1100,800)
            view.show()
            view.setUrl(QUrl(url))
            page=view.page()
            def js(expression):
                result=[];loop=QEventLoop();timer=QTimer()
                timer.setSingleShot(True);timer.timeout.connect(loop.quit)
                def finish(value):result.append(value);loop.quit()
                page.runJavaScript(expression,finish);timer.start(3000);loop.exec();timer.stop()
                if not result:raise RuntimeError("Qt script timeout")
                return result[0]
            def wait(expression):
                for _ in range(70):
                    if js(expression):return
                    QTest.qWait(75)
                raise AssertionError(expression)
            def button(label):
                assert js("(()=>{const b=[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==="+json.dumps(label)+"&&b.getClientRects().length);if(!b)return false;b.click();return true})()"),label
            def device(name,tab):
                assert js("""(()=>{selected=%s;dialogTab=%s;desktopTool=dialogTab==='desktop'?'cmd':null;
                dialogIface=Object.keys(state.devices[selected].interfaces)[0];pcPromptHistory='';cliHistory=selected+'> ';
                document.querySelector('#deviceDialog').classList.remove('hidden');renderDialog();return true})()"""%(json.dumps(name),json.dumps(tab)))
            def command(text,selector,out,expected):
                assert js("(()=>{const e=document.querySelector("+json.dumps(selector)+");e.value='';e.focus();return document.activeElement===e})()")
                QTest.qWait(30)
                widget=view.focusProxy() or view
                QTest.keyClicks(widget,text);QTest.keyClick(widget,Qt.Key.Key_Return)
                wait("document.querySelector("+json.dumps(out)+")?.textContent.includes("+json.dumps(expected)+")")
            def tab(partial,complete):
                assert js("(()=>{const e=document.querySelector('#pcCmdIn');e.value='';e.focus();return document.activeElement===e})()")
                widget=view.focusProxy() or view
                QTest.keyClicks(widget,partial);QTest.keyClick(widget,Qt.Key.Key_Tab)
                wait("document.querySelector('#pcCmdIn')?.value.trim()==="+json.dumps(complete))
            wait("Boolean(window.PacketTrackerSamples&&window.PacketTrackerDeviceConfig)")
            js("PacketTrackerSamples.open();true")
            wait("Boolean(document.querySelector('#ptSampleSelect'))")
            js("(()=>{const s=document.querySelector('#ptSampleSelect');s.value='troubleshoot-dns-policy';s.dispatchEvent(new Event('change'));return true})()")
            button("Load sample")
            wait("document.querySelector('#ptSampleResult')?.textContent.includes('Loaded sample')")
            js("document.querySelector('#ptSamples').close();true")
            device("Client","desktop")
            tab("nslo","nslookup")
            command("nslookup lesson.example","#pcCmdIn","#pcCmdOut","unreachable or denied")
            device("Web","services")
            js("document.querySelector('[data-pt-service=DNS]').click();true")
            wait("document.querySelector('.pt-dns-form')?.textContent.includes('No queries have reached')")
            device("R1","cli")
            for text in ("enable","configure terminal","ip access-list extended POLICY","no 10","end"):
                command(text,"#deviceCliIn","#deviceCliOut",text)
                QTest.qWait(80)
            device("Client","desktop")
            command("nslookup lesson.example","#pcCmdIn","#pcCmdOut","NXDOMAIN")
            device("Web","services")
            js("document.querySelector('[data-pt-service=DNS]').click();true")
            wait("document.querySelector('.pt-dns-form')?.textContent.includes('nxdomain')")
            js("(()=>{document.querySelector('#ptDnsName').value='lesson.example';document.querySelector('#ptDnsIp').value='198.51.100.2';return true})()")
            button("Add")
            wait("state.devices.Web.dns_records['lesson.example']==='198.51.100.2'")
            device("Web","desktop")
            tab("dns-service lo","dns-service log")
            device("Client","desktop")
            command("nslookup lesson.example","#pcCmdIn","#pcCmdOut","198.51.100.2")
            command("curl http://lesson.example/lesson","#pcCmdIn","#pcCmdOut","Packet Tracker runtime lesson")
            device("Web","services")
            js("document.querySelector('[data-pt-service=DNS]').click();true")
            wait("document.querySelector('.pt-dns-form')?.textContent.includes('cached')")
            js("document.querySelector('#deviceDialog').classList.add('hidden');PacketTrackerSamples.open();true")
            wait("document.querySelector('#ptSamples')?.open")
            button("Check current lab")
            wait("document.querySelector('#ptSampleResult')?.textContent.startsWith('Passed')")
            print("PASS: Native Qt sample load, real keyboard completion and commands, DNS log, record edit, HTTP recovery, retained-policy grading",flush=True)
        finally:
            server.terminate()
            try:server.wait(timeout=3)
            except subprocess.TimeoutExpired:server.kill();server.wait()

if __name__=="__main__":main()
