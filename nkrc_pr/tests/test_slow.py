"""A model that never answers must not hang the app: the upload returns within the time limit, with a clear message."""
import os, sys, tempfile, time, threading, json, pathlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
tmp = tempfile.mkdtemp(); os.environ["NKRC_DATA_DIR"] = tmp + "/data"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from nkrc import db, extract

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({"models": [{"name": "qwen2.5vl:7b"}]}).encode())
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0))); time.sleep(30)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
db.init_db(); cfg = db.get_setting("ollama"); cfg["url"] = f"http://127.0.0.1:{srv.server_port}"; cfg["timeout_seconds"] = 900  # old stored value
db.set_setting("ollama", cfg)
extract.MAX_CALL_SECONDS = 9; extract.TOTAL_BUDGET_SECONDS = 12
UP = pathlib.Path("/mnt/user-data/uploads")
import shutil; ES = pathlib.Path(tmp) / "ES.pdf"; shutil.copy(UP / "NKRC_ES-14-_CSIR_2026_A-3_ASTM_SEDL_Approved.pdf", ES)
t0 = time.time(); r = extract.extract_documents(ES, UP / "ST13-01013.pdf"); dt = time.time() - t0
assert dt < 20, dt
assert r["record"]["invoice_number"] == "ST13-01013", r["record"]   # invoice read from its text layer without waiting for AI
assert any("timed out" in w.lower() or "time limit" in w.lower() for w in r["warnings"]), r["warnings"]
print("warnings:", r["warnings"]); print("slow-model test passed in %.1fs" % dt)
