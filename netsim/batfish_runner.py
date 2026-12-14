"""Start one operator-configured Batfish worker on isolated change inputs."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from . import change_analysis
from .execution_provider import ProviderLifecycle, RuntimeUnavailable


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "compare_batfish.py"
DEADLINE_SECONDS = 75


class BatfishRunner:
    def __init__(self, assets, python, java, unshare):
        self.assets, self.python, self.java, self.unshare = assets, python, java, unshare
        self.lifecycle = ProviderLifecycle("batfish")

    @classmethod
    def configured(cls):
        base = os.environ.get("PACKETTRACKER_BATFISH_ASSETS")
        if not base or sys.platform != "linux" or not SCRIPT.is_file():
            return None
        assets = Path(base).expanduser().resolve()
        python = Path(os.environ.get("PACKETTRACKER_BATFISH_PYTHON", assets / "venv" / "bin" / "python")).expanduser().absolute()
        java = shutil.which(os.environ.get("PACKETTRACKER_BATFISH_JAVA", "java"))
        unshare = shutil.which("unshare")
        if (not java or not unshare or not shutil.which("ip") or not python.is_file() or not os.access(python, os.X_OK)
                or not (assets / "allinone-bundle.jar").is_file() or not (assets / "questions").is_dir()):
            return None
        return cls(assets, python, os.path.abspath(java), os.path.abspath(unshare))

    def analyze(self, packet):
        with self.lifecycle.acquire() as job, TemporaryDirectory(prefix="pt-change-batfish-") as temporary:
            folder = Path(temporary)
            input_file, output_file = folder / "inputs.json", folder / "report.json"
            input_file.write_bytes(change_analysis.encode(packet))
            command = [self.unshare, "--user", "--map-root-user", "--net", "--pid", "--fork",
                       "--kill-child", "--mount-proc", str(self.python), "-IB", str(SCRIPT),
                       "--assets", str(self.assets), "--java", self.java, "--change-input", str(input_file),
                       "--report", str(output_file), "--private-from", os.readlink("/proc/self/ns/net"),
                       "--watch-parent"]
            env = {key: value for key, value in os.environ.items() if not key.lower().endswith("_proxy")}
            self.lifecycle.running(job)
            deadline = monotonic() + DEADLINE_SECONDS
            try:
                with subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.PIPE,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
                    try:
                        while process.poll() is None:
                            job.cancel_event.wait(0.1)
                            job.check()
                            if monotonic() >= deadline:
                                raise RuntimeUnavailable("Independent analysis exceeded its time limit.")
                    finally:
                        # The worker watches this pipe as namespace PID 1.
                        process.stdin.close()
                        try:
                            process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=3)
                    if process.returncode not in (0, 1, 3) or not output_file.is_file():
                        raise RuntimeUnavailable("The local Batfish worker failed. Check its installation and Linux namespace access.")
                with output_file.open("rb") as result:
                    raw = result.read(change_analysis.MAX_RESULT + 1)
                if len(raw) > change_analysis.MAX_RESULT:
                    raise RuntimeUnavailable("The independent result exceeds the report size limit.")
                output = json.loads(raw)
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                raise RuntimeUnavailable("The isolated Batfish worker could not produce a report.") from exc
            if (not isinstance(output, dict) or output.get("binding") != change_analysis.binding(packet)
                    or output.get("provider") != "batfish"):
                raise RuntimeUnavailable("The independent result does not match the captured change inputs.")
            return output
