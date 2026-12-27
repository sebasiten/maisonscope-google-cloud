#!/usr/bin/env python3
"""Agent PC MaisonScope: poll cloud states, push local decisions. No inbound port.
Env: MAISONSCOPE_CLOUD_URL=https://... MAISONSCOPE_API_TOKEN=... (PC only)
Usage: agent_pc.py etat | set ms-toilettes off | poll [secondes]
"""
import json, os, sys, time, urllib.request
from pathlib import Path
URL = os.environ["MAISONSCOPE_CLOUD_URL"].rstrip("/")
TOKEN = os.environ["MAISONSCOPE_API_TOKEN"]
OUT = Path(os.environ.get("MAISONSCOPE_CLOUD_STATE_FILE", "etat-cloud-google.json"))

def call(method, path, body=None):
    req = urllib.request.Request(URL + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r: return json.loads(r.read())

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "etat"
    if cmd == "etat": print(json.dumps(call("GET", "/api/etat"), ensure_ascii=False, indent=2))
    elif cmd == "set": print(json.dumps(call("POST", "/api/etat", {"id": sys.argv[2], "on": sys.argv[3].lower() in ("on", "true", "1")}), ensure_ascii=False))
    elif cmd == "poll":
        delay = float(sys.argv[2]) if len(sys.argv) > 2 else 5
        last = None
        while True:
            try:
                state = call("GET", "/api/etat")
                OUT.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
                sig = json.dumps(state.get("states"), sort_keys=True)
                if sig != last: print(time.strftime("%H:%M:%S"), sig, flush=True); last = sig
            except Exception as e: print("poll erreur", type(e).__name__, flush=True)
            time.sleep(delay)
    else: raise SystemExit("etat | set <id> on/off | poll [secondes]")
