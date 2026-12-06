"""Own a foreground Funnel process until the parent closes its pipe.

Never run --bg, reset, or elevation. Emit only a bounded diagnostic category;
do not expose arbitrary Tailscale output, account details, or hostnames.
"""
import json
import subprocess
import sys
import threading

def classify(raw):
    text=raw.lower()
    if any(x in text for x in ("access denied","permission denied","serve config denied","operator","sudo","administrator","not authorized","not permitted")):
        return "permission"
    if any(x in text for x in ("funnel not available","funnel is not enabled","enable funnel","funnel is disabled","nodeattr","funnel capability")):
        return "approval"
    if any(x in text for x in ("certificate","https is not enabled","magicdns","https certificate")):
        return "https"
    if any(x in text for x in ("already in use","already serving","port is in use","conflict")):
        return "conflict"
    if any(x in text for x in ("not logged in","not running","logged out","needs login")):
        return "login"
    return "unknown"

def main():
    executable,public_port,local_port=sys.argv[1:]
    proc=subprocess.Popen([executable,"funnel","--https="+public_port,"http://127.0.0.1:"+local_port],
                         stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    closed=threading.Event()
    data=bytearray()
    def wait_parent():
        try:sys.stdin.buffer.read()
        finally:closed.set()
    def consume():
        while True:
            chunk=proc.stdout.read(4096)
            if not chunk:break
            # Keep only the last 16 KiB.
            data.extend(chunk)
            if len(data)>16384:del data[:-16384]
    reader=threading.Thread(target=consume,daemon=True);reader.start()
    threading.Thread(target=wait_parent,daemon=True).start()
    try:
        while proc.poll() is None and not closed.wait(.25):pass
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
        reader.join(timeout=1)
        proc.stdout.close()
    print(json.dumps({"diagnostic":classify(data.decode("utf-8",errors="replace"))}),flush=True)
    return proc.returncode or 0
if __name__=="__main__":raise SystemExit(main())
