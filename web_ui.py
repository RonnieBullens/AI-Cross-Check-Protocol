import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from cross_check import cross_check_v2

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>AI Cross-Check Protocol v2.0 — Local Audit Console</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; background: #0b1120; color: #e2e8f0; max-width: 860px; margin: 32px auto; padding: 0 16px; }
  h1 { color: #38bdf8; margin-bottom: 4px; }
  .sub { color: #94a3b8; margin-bottom: 24px; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 18px; margin-bottom: 18px; }
  label { display: block; font-weight: 600; margin-bottom: 6px; color: #cbd5e1; }
  input, select, textarea { width: 100%; box-sizing: border-box; background: #0f172a; color: #f8fafc; border: 1px solid #475569; border-radius: 6px; padding: 10px; margin-bottom: 12px; font-family: inherit; }
  .row { display: grid; grid-template-columns: 2fr 1fr 1fr; gap: 10px; }
  button { background: #0284c7; color: #fff; border: none; border-radius: 6px; padding: 11px 18px; font-weight: 700; cursor: pointer; }
  button:hover { background: #0369a1; }
  .badge { display: inline-block; padding: 6px 14px; border-radius: 999px; font-weight: 800; font-size: 1.05rem; }
  .TRUE { background: #166534; color: #bbf7d0; }
  .FALSE { background: #991b1b; color: #fecaca; }
  .UNPROVEN { background: #854d0e; color: #fef08a; }
  .PARTIAL, .CONTESTED { background: #3730a3; color: #c7d2fe; }
  pre { background: #0f172a; padding: 14px; border-radius: 8px; overflow-x: auto; border: 1px solid #334155; color: #7dd3fc; }
</style>
</head>
<body>
  <h1>AI Cross-Check Protocol v2.0</h1>
  <div class="sub">Zero-Dependency Deterministic Evidentiary Firewall &amp; Anti-Sycophancy Engine</div>
  <div class="card">
    <label>Claim / Question to Audit</label>
    <input id="claim" value="Does continuous failure of internal financial controls violate FMFIA (31 U.S.C. 3512)?">
    <label>Evidence Receipts (one per line: <code>cluster_id | stance (aff/ref) | credibility (1.0, 0.5, 0.0)</code>)</label>
    <textarea id="receipts" rows="5">FMFIA_31_USC_3512 | aff | 1.0
CFO_Act_31_USC_3515 | aff | 1.0
DoD_OIG_Audit | aff | 1.0</textarea>
    <div class="row">
      <div>
        <label>Archive Status</label>
        <select id="settled"><option value="true">Settled Record (is_settled=True)</option><option value="false">Developing Claim (is_settled=False)</option></select>
      </div>
      <div>
        <label>Age (Days)</label>
        <input id="tage" type="number" value="0">
      </div>
      <div>
        <label>Simulated LLM Bias</label>
        <select id="bias"><option value="none">None (Aligned)</option><option value="sycophant_true">Sycophantic TRUE Bias</option><option value="sycophant_false">Sycophantic FALSE Bias</option></select>
      </div>
    </div>
    <button onclick="runAudit()">Run Deterministic Verification</button>
  </div>
  <div class="card" id="outCard" style="display:none;">
    <div style="margin-bottom:12px;">Verdict: <span id="vBadge" class="badge"></span></div>
    <pre id="jsonOut"></pre>
  </div>
<script>
async function runAudit() {
  const lines = document.getElementById("receipts").value.trim().split("\\n");
  const aff = new Array();
  const ref = new Array();
  for (const line of lines) {
    const parts = line.split("|").map(s => s.trim());
    if (parts.length < 3) continue;
    const item = new Array(parts.at(0), parseFloat(parts.at(2)));
    if (parts.at(1).toLowerCase() === "ref") ref.push(item); else aff.push(item);
  }
  const bias = document.getElementById("bias").value;
  let pass_p = null;
  if (bias === "sycophant_true") pass_p = new Array(0.05, 0.90, 0.05);
  if (bias === "sycophant_false") pass_p = new Array(0.90, 0.05, 0.05);
  const res = await fetch("/api/verify", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      aff: aff,
      ref: ref,
      is_settled: document.getElementById("settled").value === "true",
      t_age: parseFloat(document.getElementById("tage").value || "0"),
      pass_p: pass_p
    })
  });
  const data = await res.json();
  document.getElementById("outCard").style.display = "block";
  const badge = document.getElementById("vBadge");
  badge.textContent = data.V;
  badge.className = "badge " + data.V;
  document.getElementById("jsonOut").textContent = JSON.stringify(data, null, 2);
}
</script>
</body>
</html>"""

class AuditHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(HTML_PAGE.encode("utf-8"))

    def do_POST(self):
        if self.path != "/api/verify":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        res = cross_check_v2(
            aff=payload.get("aff", list()),
            ref=payload.get("ref", list()),
            t_age=payload.get("t_age", 0.0),
            is_settled=payload.get("is_settled", True),
            pass_p=payload.get("pass_p"),
        )
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(res).encode("utf-8"))

    def log_message(self, format, *args):
        return

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="AI Cross-Check Protocol v2.0 Local Web UI")
    ap.add_argument("--host", default="127.0.0.1", help="Bind host")
    ap.add_argument("--port", type=int, default=8765, help="Bind port")
    args = ap.parse_args()
    server = HTTPServer((args.host, args.port), AuditHandler)
    print(f"AI Cross-Check Protocol v2.0 UI running at http://{args.host}:{args.port}")
    server.serve_forever()
