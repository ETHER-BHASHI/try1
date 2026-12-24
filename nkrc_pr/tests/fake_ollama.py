"""A stand-in Ollama server for tests: serves /api/tags and /api/chat with canned JSON (no model involved)."""
import json, threading
from http.server import BaseHTTPRequestHandler, HTTPServer

ES_ASTM = {"es_number": "NKRC/08(14)/CSIR/2026/ES", "es_date": "18.08.2026", "publisher_name": "M/s ASTM Standards + DL (SEDL)",
           "invoice_number": "9861566", "invoice_date": "30.06.2026", "currency": "USD", "exchange_rate": 99, "gst_rate_percent": 18,
           "agreement_period": "01 Jan 2026 to 31 Dec 2026",
           "lines": [{"part": "CSIR", "inst_label": "CSIR-19", "period": "01.01.2026 to 31.12.2026", "amount": 191991.01},
                     {"part": "DST", "inst_label": "DST-2 #", "period": "01.01.2026 to 31.12.2026", "amount": 20209.58},
                     {"part": "DST", "inst_label": "DST-1 #", "period": "17.06.2026 to 16.06.2027", "amount": 10104.79}],
           "payment_main": 191991.01, "payment_gst": 34558.38, "payment_total": 226549.39, "budget_head": "P-07108"}
ES_BSB = {"es_number": "NKRC/08(48)/CSIR-LL/2026/ES", "es_date": "03.09.2026", "publisher_name": "M/s BSB Edge Private Limited - BSI Custom Collection",
          "invoice_number": "ST13-01013", "invoice_date": "07.07.2026", "currency": "GBP", "exchange_rate": 129.17, "gst_rate_percent": 5,
          "lines": [{"part": "CSIR", "inst_label": "CSIR-NAL", "period": "28.11.2026 to 27.11.2027", "amount": 7627.60}],
          "payment_main": 7627.60, "payment_gst": 381.38, "payment_total": 8008.98, "budget_head": "P-07108"}
STATE = {"es": ES_ASTM, "inv": {}}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, obj):
        b = json.dumps(obj).encode(); self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        self._send({"models": [{"name": "qwen2.5vl:7b"}, {"name": "qwen2.5:7b"}]})
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = req["messages"][-1]["content"]
        STATE.setdefault("calls", []).append({"model": req["model"], "has_images": bool(req["messages"][-1].get("images")), "format": req.get("format")})
        if "ES-TABLE-COPY" in prompt:
            out = STATE.get("tables", {})
        else:
            out = STATE["es"] if "Expenditure Sanction" in prompt else STATE["inv"]
        self._send({"message": {"role": "assistant", "content": json.dumps(out)}})

def start(port=0):
    srv = HTTPServer(("127.0.0.1", port), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"
