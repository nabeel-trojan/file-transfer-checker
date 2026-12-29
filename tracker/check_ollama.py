"""Tests the link to Ollama, on this PC or another one, from where the monitor runs.

  python check_ollama.py                                   address from OLLAMA_URL or config.json
  docker compose exec monitor python check_ollama.py       the same test from inside Docker
"""
import json, os, sys, time, urllib.request
from pathlib import Path
from explain import ask

cfg = json.loads((Path(__file__).resolve().parent / "config.json").read_text(encoding="utf-8"))
o = cfg["ollama"]
o["url"] = os.environ.get("OLLAMA_URL") or o["url"]
o["model"] = os.environ.get("OLLAMA_MODEL") or o["model"]
o["timeout_sec"] = 300  # the first answer includes loading the model
print(f"Ollama address: {o['url']}")
try:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(o["url"].rstrip("/") + "/api/tags", timeout=10) as r:
        names = [m["name"] for m in json.load(r)["models"]]
except (OSError, ValueError, KeyError) as e:
    sys.exit(f"FAILED: cannot reach Ollama ({e}).\nCheck that the Ollama PC is on, Ollama is running, and its firewall allows this PC.")
print("OK  Connected")
if o["model"] not in names:
    sys.exit(f"FAILED: {o['model']} is not installed there. On the Ollama PC run: ollama pull {o['model']}")
print(f"OK  {o['model']} is installed. Asking a test question (the first answer can be slow)...")
began = time.monotonic()
try:
    a = ask(cfg, "FACTS: file TEST.csv, push error 'Permission denied'. 'reason': the likely cause in one sentence.", ("reason",))
except (OSError, ValueError, KeyError, TypeError) as e:
    sys.exit(f"FAILED: no usable answer ({type(e).__name__}: {e}). On the Ollama PC, look at: ollama ps")
print(f"OK  Answer in {time.monotonic() - began:.0f} seconds: {a['reason']}\nEverything works.")
