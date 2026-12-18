"""One stable-diffusion.cpp server per rendering session."""
import base64
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import urllib.error
import urllib.request


class ImageServer:
    def __init__(self, models):
        self.models = Path(models)
        self.process = None
        self.url = "http://127.0.0.1:7861"

    def start(self):
        args = [
            os.environ["SD_SERVER"], "--listen-ip", "127.0.0.1", "--listen-port", "7861",
            "--diffusion-model", str(self.models / "z-image-turbo-Q4_K_M.gguf"),
            "--llm", str(self.models / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"),
            "--vae", str(self.models / "ae.safetensors"), "-t", "4",
            "--weight-residency-ttl", "-1",
        ]
        # Inherit stdout so inference and model-loading diagnostics reach Actions logs.
        self.process = subprocess.Popen(args, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                break
            try:
                with urllib.request.urlopen(self.url + "/sdapi/v1/options", timeout=2):
                    print("[Image runtime] Shared server ready", flush=True)
                    return
            except (OSError, urllib.error.URLError):
                time.sleep(2)
        self.close()
        raise RuntimeError("Image server failed to start; see server log above")

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process = None

    def _heartbeat(self, stop, started):
        while not stop.wait(30):
            rss = "unknown"
            try:
                status = Path(f"/proc/{self.process.pid}/status").read_text()
                rss = next(line.split(":", 1)[1].strip() for line in status.splitlines()
                           if line.startswith("VmRSS:"))
            except (AttributeError, OSError, StopIteration):
                pass
            print(f"[Image runtime] Waiting {int(time.monotonic() - started)}s; server RSS {rss}", flush=True)

    def generate(self, prompt, output):
        if self.process is None or self.process.poll() is not None:
            self.close()
            self.start()
        payload = {
            "prompt": prompt, "negative_prompt": "nudity, sexual content, graphic injury, dangerous acts, illustration, cartoon, text, lettering",
            "width": 288, "height": 512, "steps": 8, "cfg_scale": 1.0,
            "seed": 42, "batch_size": 1,
        }
        request = urllib.request.Request(
            self.url + "/sdapi/v1/txt2img",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        stop = threading.Event()
        monitor = threading.Thread(target=self._heartbeat, args=(stop, time.monotonic()), daemon=True)
        monitor.start()
        try:
            with urllib.request.urlopen(request, timeout=480) as response:
                result = json.load(response)
            encoded = result["images"][0].split(",", 1)[-1]
            Path(output).write_bytes(base64.b64decode(encoded, validate=True))
        except urllib.error.HTTPError as exc:
            print(f"[Image runtime] HTTP {exc.code}: {exc.read(1000).decode(errors='replace')}", flush=True)
            raise
        except (OSError, urllib.error.URLError):
            print("[Image runtime] Request failed or timed out; restarting for next image", flush=True)
            self.close()
            raise
        finally:
            stop.set()
            monitor.join(timeout=1)
