#!/usr/bin/env python3
"""MaisonScope Google Cloud-to-cloud fulfillment (no hub).

Google -> /fulfillment (OAuth bearer) -> virtual switches
MaisonScope PC -> /api/etat (separate bearer) -> state + HomeGraph Report State
Google routines mirror real devices <-> MS virtual switches.
Stdlib only for core; google-auth optional for Report State.
"""
import base64, hashlib, hmac, html, json, os, secrets, threading, time, urllib.request, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

BASE = Path(__file__).resolve().parent
DEVICES = json.loads((BASE / "devices.json").read_text(encoding="utf-8"))["appareils"]
DEVICE_BY_ID = {d["id"]: d for d in DEVICES}
DATA_FILE = Path(os.environ.get("MAISONSCOPE_DATA_FILE", BASE / "data.json"))
LOCK = threading.RLock()

def env(name, default=""):
    return os.environ.get(name, default).strip()

def now(): return int(time.time())
def digest(v): return hashlib.sha256(v.encode()).hexdigest()
def token(): return secrets.token_urlsafe(48)

def load():
    if DATA_FILE.exists():
        try: return json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except Exception: pass
    return {"states": {d["id"]: {"on": False, "source": "init", "version": 0, "updatedAt": now()} for d in DEVICES},
            "codes": {}, "access": {}, "refresh": {}, "linked": False, "events": []}

def save(data):
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, DATA_FILE)

def prune(data):
    t = now()
    for section in ("codes", "access", "refresh"):
        data[section] = {k: v for k, v in data.get(section, {}).items() if v.get("expiresAt", 0) > t}
    data["events"] = data.get("events", [])[-500:]

def set_state(data, device_id, on, source):
    cur = data["states"].setdefault(device_id, {"on": False, "version": 0})
    changed = cur.get("on") is not bool(on)
    if changed:
        cur.update(on=bool(on), source=source, version=int(cur.get("version", 0)) + 1, updatedAt=now())
        data["events"].append({"at": now(), "id": device_id, "on": bool(on), "source": source, "version": cur["version"]})
    return changed, cur

def report_state(device_ids):
    """Best-effort HomeGraph Report State. Returns status dict, never raises."""
    raw = env("GOOGLE_SERVICE_ACCOUNT_JSON")
    path = env("GOOGLE_SERVICE_ACCOUNT_FILE")
    if not raw and not path:
        return {"ok": False, "pending": True, "reason": "service-account-not-configured"}
    try:
        from google.oauth2 import service_account
        from google.auth.transport.requests import Request
        info = json.loads(raw) if raw else json.loads(Path(path).read_text(encoding="utf-8"))
        creds = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/homegraph"])
        creds.refresh(Request())
        with LOCK:
            data = load(); states = data["states"]
        body = {"requestId": str(uuid.uuid4()), "agentUserId": env("MAISONSCOPE_AGENT_USER_ID", "maisonscope-maison"),
                "payload": {"devices": {"states": {i: {"online": True, "on": bool(states[i]["on"])} for i in device_ids}}}}
        req = urllib.request.Request("https://homegraph.googleapis.com/v1/devices:reportStateAndNotification",
            data=json.dumps(body).encode(), method="POST",
            headers={"Authorization": f"Bearer {creds.token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return {"ok": 200 <= r.status < 300, "status": r.status}
    except Exception as e:
        return {"ok": False, "pending": True, "reason": type(e).__name__}

def request_sync():
    raw = env("GOOGLE_SERVICE_ACCOUNT_JSON"); path = env("GOOGLE_SERVICE_ACCOUNT_FILE")
    if not raw and not path: return {"ok": False, "reason": "service-account-not-configured"}
    try:
        from google.oauth2 import service_account
        from google.auth.transport.requests import Request
        info = json.loads(raw) if raw else json.loads(Path(path).read_text(encoding="utf-8"))
        creds = service_account.Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/homegraph"])
        creds.refresh(Request())
        body = {"agentUserId": env("MAISONSCOPE_AGENT_USER_ID", "maisonscope-maison")}
        req = urllib.request.Request("https://homegraph.googleapis.com/v1/devices:requestSync",
            data=json.dumps(body).encode(), method="POST",
            headers={"Authorization": f"Bearer {creds.token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r: return {"ok": 200 <= r.status < 300, "status": r.status}
    except Exception as e: return {"ok": False, "reason": type(e).__name__}

class Handler(BaseHTTPRequestHandler):
    server_version = "MaisonScopeCloud/1.0"
    def log_message(self, fmt, *args): print(self.address_string(), fmt % args, flush=True)
    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers(); self.wfile.write(body)
    def read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000: raise ValueError("body-too-large")
        return self.rfile.read(n) if n else b""
    def bearer(self):
        h = self.headers.get("Authorization", "")
        return h[7:].strip() if h.lower().startswith("bearer ") else ""
    def google_ok(self):
        t = self.bearer()
        if not t: return False
        with LOCK:
            data = load(); prune(data); ok = digest(t) in data["access"]; save(data); return ok
    def maisonscope_ok(self):
        expected = env("MAISONSCOPE_API_TOKEN")
        return bool(expected) and hmac.compare_digest(self.bearer(), expected)
    def client_creds(self, form):
        cid = form.get("client_id", [""])[0]; secret = form.get("client_secret", [""])[0]
        auth = self.headers.get("Authorization", "")
        if auth.lower().startswith("basic "):
            try:
                cid, secret = base64.b64decode(auth[6:]).decode().split(":", 1)
            except Exception: pass
        return (hmac.compare_digest(cid, env("GOOGLE_OAUTH_CLIENT_ID")) and
                hmac.compare_digest(secret, env("GOOGLE_OAUTH_CLIENT_SECRET")) and bool(cid) and bool(secret))

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in ("/", "/health"):
            return self.send_json({"ok": True, "service": "maisonscope-cloud-to-cloud", "devices": len(DEVICES),
                                   "reportStateConfigured": bool(env("GOOGLE_SERVICE_ACCOUNT_JSON") or env("GOOGLE_SERVICE_ACCOUNT_FILE"))})
        if u.path == "/oauth/authorize":
            if q.get("response_type") != "code" or not hmac.compare_digest(q.get("client_id", ""), env("GOOGLE_OAUTH_CLIENT_ID")):
                return self.send_json({"error": "invalid_request"}, 400)
            redirect = q.get("redirect_uri", "")
            allowed = env("GOOGLE_OAUTH_REDIRECT_PREFIX", "https://oauth-redirect.googleusercontent.com/")
            if not redirect.startswith(allowed):
                return self.send_json({"error": "invalid_redirect_uri"}, 400)
            hidden = "".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(q.get(k,""), quote=True)}">'
                             for k in ("client_id", "redirect_uri", "state", "scope", "response_type"))
            page = f"""<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>
<title>MaisonScope</title><main style='font-family:system-ui;max-width:420px;margin:40px auto;padding:20px'>
<h1>Lier MaisonScope</h1><p>Mot de passe de liaison MaisonScope.</p>
<form method=post action=/oauth/authorize>{hidden}
<input name=password type=password autocomplete=current-password required style='width:100%;padding:12px'>
<button style='width:100%;padding:12px;margin-top:12px'>Autoriser Google Home</button></form></main>""".encode()
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(page); return
        if u.path == "/api/etat":
            if not self.maisonscope_ok(): return self.send_json({"error": "unauthorized"}, 401)
            with LOCK: data = load()
            return self.send_json({"ok": True, "linked": data.get("linked", False), "states": data["states"], "events": data.get("events", [])[-100:]})
        return self.send_json({"error": "not_found"}, 404)

    def do_POST(self):
        u = urlparse(self.path)
        try: raw = self.read_body()
        except Exception: return self.send_json({"error": "invalid_body"}, 400)
        if u.path == "/oauth/authorize":
            form = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
            if not hmac.compare_digest(form.get("client_id", ""), env("GOOGLE_OAUTH_CLIENT_ID")): return self.send_json({"error": "invalid_client"}, 401)
            if not form.get("redirect_uri", "").startswith(env("GOOGLE_OAUTH_REDIRECT_PREFIX", "https://oauth-redirect.googleusercontent.com/")):
                return self.send_json({"error": "invalid_redirect_uri"}, 400)
            if not env("MAISONSCOPE_LINK_PASSWORD") or not hmac.compare_digest(form.get("password", ""), env("MAISONSCOPE_LINK_PASSWORD")):
                return self.send_json({"error": "access_denied"}, 403)
            code = token()
            with LOCK:
                data = load(); prune(data)
                data["codes"][digest(code)] = {"expiresAt": now() + 600, "redirectUri": form["redirect_uri"]}
                save(data)
            params = {"code": code}
            if form.get("state"): params["state"] = form["state"]
            self.send_response(302); self.send_header("Location", form["redirect_uri"] + "?" + urlencode(params)); self.end_headers(); return
        if u.path == "/oauth/token":
            form = parse_qs(raw.decode())
            if not self.client_creds(form): return self.send_json({"error": "invalid_client"}, 401)
            grant = form.get("grant_type", [""])[0]
            with LOCK:
                data = load(); prune(data)
                if grant == "authorization_code":
                    code = form.get("code", [""])[0]; rec = data["codes"].pop(digest(code), None)
                    if not rec or rec.get("redirectUri") != form.get("redirect_uri", [""])[0]:
                        save(data); return self.send_json({"error": "invalid_grant"}, 400)
                elif grant == "refresh_token":
                    old = form.get("refresh_token", [""])[0]
                    if digest(old) not in data["refresh"]: save(data); return self.send_json({"error": "invalid_grant"}, 400)
                    del data["refresh"][digest(old)]  # rotation
                else:
                    return self.send_json({"error": "unsupported_grant_type"}, 400)
                access, refresh = token(), token()
                data["access"][digest(access)] = {"expiresAt": now() + 3600}
                data["refresh"][digest(refresh)] = {"expiresAt": now() + 90 * 86400}
                data["linked"] = True; save(data)
            return self.send_json({"token_type": "Bearer", "access_token": access, "refresh_token": refresh, "expires_in": 3600})
        if u.path == "/api/etat":
            if not self.maisonscope_ok(): return self.send_json({"error": "unauthorized"}, 401)
            try: payload = json.loads(raw or b"{}")
            except Exception: return self.send_json({"error": "invalid_json"}, 400)
            updates = payload.get("updates") or ([payload] if payload.get("id") else [])
            changed = []
            with LOCK:
                data = load(); prune(data)
                for up in updates:
                    if up.get("id") in DEVICE_BY_ID and isinstance(up.get("on"), bool):
                        did_change, _ = set_state(data, up["id"], up["on"], "maisonscope")
                        if did_change: changed.append(up["id"])
                save(data); states = data["states"]
            report = report_state(changed) if changed else {"ok": True, "skipped": "unchanged"}
            return self.send_json({"ok": True, "changed": changed, "states": states, "reportState": report})
        if u.path == "/api/request-sync":
            if not self.maisonscope_ok(): return self.send_json({"error": "unauthorized"}, 401)
            return self.send_json({"ok": True, "requestSync": request_sync()})
        if u.path == "/fulfillment":
            if not self.google_ok(): return self.send_json({"error": "unauthorized"}, 401)
            try: payload = json.loads(raw or b"{}")
            except Exception: return self.send_json({"error": "invalid_json"}, 400)
            return self.send_json(self.fulfill(payload))
        return self.send_json({"error": "not_found"}, 404)

    def fulfill(self, payload):
        request_id = payload.get("requestId", str(uuid.uuid4()))
        inputs = payload.get("inputs") or [{}]
        intent = inputs[0].get("intent", "")
        body = inputs[0].get("payload") or {}
        if intent == "action.devices.SYNC":
            will_report = bool(env("GOOGLE_SERVICE_ACCOUNT_JSON") or env("GOOGLE_SERVICE_ACCOUNT_FILE"))
            return {"requestId": request_id, "payload": {
                "agentUserId": env("MAISONSCOPE_AGENT_USER_ID", "maisonscope-maison"),
                "devices": [{"id": d["id"], "type": "action.devices.types.SWITCH",
                             "traits": ["action.devices.traits.OnOff"],
                             "name": {"name": d["nom"], "defaultNames": [d["nom"]], "nicknames": [d["nom"]]},
                             "willReportState": will_report, "roomHint": "MaisonScope",
                             "deviceInfo": {"manufacturer": "MaisonScope", "model": "virtual-switch-v1", "hwVersion": "1", "swVersion": "1"},
                             "customData": {"reel": d.get("reel")}} for d in DEVICES]}}
        if intent == "action.devices.QUERY":
            with LOCK: data = load()
            devices = {}
            for item in body.get("devices", []):
                did = item.get("id")
                devices[did] = ({"online": True, "on": bool(data["states"].get(did, {}).get("on", False)), "status": "SUCCESS"}
                                if did in DEVICE_BY_ID else {"online": False, "status": "ERROR", "errorCode": "deviceNotFound"})
            return {"requestId": request_id, "payload": {"devices": devices}}
        if intent == "action.devices.EXECUTE":
            results = []
            with LOCK:
                data = load(); prune(data)
                for command in body.get("commands", []):
                    for execution in command.get("execution", []):
                        if execution.get("command") != "action.devices.commands.OnOff": continue
                        on = bool((execution.get("params") or {}).get("on", False))
                        ok_ids, bad_ids = [], []
                        for item in command.get("devices", []):
                            did = item.get("id")
                            if did in DEVICE_BY_ID:
                                set_state(data, did, on, "google"); ok_ids.append(did)
                            else: bad_ids.append(did)
                        if ok_ids: results.append({"ids": ok_ids, "status": "SUCCESS", "states": {"online": True, "on": on}})
                        if bad_ids: results.append({"ids": bad_ids, "status": "ERROR", "errorCode": "deviceNotFound"})
                save(data)
            return {"requestId": request_id, "payload": {"commands": results}}
        if intent == "action.devices.DISCONNECT":
            with LOCK:
                data = load(); data["access"] = {}; data["refresh"] = {}; data["codes"] = {}; data["linked"] = False; save(data)
            return {"requestId": request_id, "payload": {}}
        return {"requestId": request_id, "payload": {"errorCode": "notSupported"}}

def main():
    port = int(os.environ.get("PORT", "8080"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()

if __name__ == "__main__": main()
