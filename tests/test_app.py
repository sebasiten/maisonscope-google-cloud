import json, os, sys, tempfile, threading, unittest, urllib.request, urllib.parse
from http.server import ThreadingHTTPServer
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.update(GOOGLE_OAUTH_CLIENT_ID="client-test", GOOGLE_OAUTH_CLIENT_SECRET="secret-test",
 MAISONSCOPE_LINK_PASSWORD="password-test", MAISONSCOPE_API_TOKEN="api-test",
 MAISONSCOPE_DATA_FILE=tempfile.mktemp(suffix=".json"))
import app

class TestCloud(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
    @classmethod
    def tearDownClass(cls): cls.srv.shutdown()
    def req(self, path, data=None, headers=None, form=False):
        body = urllib.parse.urlencode(data).encode() if form else (json.dumps(data).encode() if data is not None else None)
        r = urllib.request.Request(self.base + path, data=body, headers=headers or {})
        try:
            with urllib.request.urlopen(r) as resp: return resp.status, resp.read().decode(), resp.headers
        except urllib.error.HTTPError as e: return e.code, e.read().decode(), e.headers
    def test_full_flow(self):
        redirect = "https://oauth-redirect.googleusercontent.com/r/test"
        status, _, headers = self.req("/oauth/authorize", {"client_id":"client-test","redirect_uri":redirect,
            "state":"xyz","password":"password-test"}, form=True)
        # urllib follows redirect to Google (404/400 externally) or returns it; accept either and extract via handler data instead
        self.assertIn(status, (200, 302, 400, 404))
        data = app.load(); self.assertEqual(len(data["codes"]), 1)
        # recreate known code directly for deterministic token test
        code = "known-code"; data["codes"][app.digest(code)] = {"expiresAt": app.now()+600, "redirectUri": redirect}; app.save(data)
        status, body, _ = self.req("/oauth/token", {"grant_type":"authorization_code","code":code,
            "client_id":"client-test","client_secret":"secret-test","redirect_uri":redirect}, form=True)
        self.assertEqual(status, 200); tokens = json.loads(body); auth = {"Authorization": "Bearer " + tokens["access_token"], "Content-Type":"application/json"}
        status, body, _ = self.req("/fulfillment", {"requestId":"1","inputs":[{"intent":"action.devices.SYNC"}]}, auth)
        devices = json.loads(body)["payload"]["devices"]; self.assertEqual(len(devices), 14)
        self.assertNotIn("Viktor", json.dumps(devices))
        status, body, _ = self.req("/fulfillment", {"requestId":"2","inputs":[{"intent":"action.devices.EXECUTE","payload":{"commands":[
            {"devices":[{"id":"ms-toilettes"}],"execution":[{"command":"action.devices.commands.OnOff","params":{"on":True}}]}]}}]}, auth)
        self.assertEqual(json.loads(body)["payload"]["commands"][0]["status"], "SUCCESS")
        status, body, _ = self.req("/api/etat", headers={"Authorization":"Bearer api-test"})
        self.assertTrue(json.loads(body)["states"]["ms-toilettes"]["on"])
        status, body, _ = self.req("/api/etat", {"id":"ms-toilettes","on":False}, {"Authorization":"Bearer api-test","Content-Type":"application/json"})
        self.assertEqual(json.loads(body)["changed"], ["ms-toilettes"])
        status, body, _ = self.req("/oauth/token", {"grant_type":"refresh_token","refresh_token":tokens["refresh_token"],
            "client_id":"client-test","client_secret":"secret-test"}, form=True)
        self.assertEqual(status, 200)
if __name__ == "__main__": unittest.main()
