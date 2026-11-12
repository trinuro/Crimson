import json
import os
import queue
import threading
from datetime import datetime
from time import sleep
from flask import Flask, Response, jsonify, render_template_string, request, Blueprint
from dnslib import RR, QTYPE, RCODE, A, CNAME, TXT
from dnslib.server import BaseResolver, DNSServer

# dns_blueprint = Flask(__name__)
dns_blueprint = Blueprint("dns_server", __name__)

LOG_FILE = "dns_requests.log"
RECORDS_FILE = "dns_records.json"
FLUSH_INTERVAL = 1 # Flush every second

# --- State Management ---
dns_server = None
server_state = {
    "running": False,
    "port": 53
}
flush_thread = None

# --- Shared State ---
buffer_lock = threading.Lock()
packet_buffer = []  # Stores incoming UDP packets
message_buffer = []

stop_event = threading.Event() # Flag used to signal threads to stop

active_records = []  # Records currently loaded into the running DNS server
sse_listeners = []
listeners_lock = threading.Lock()


# --- Persistence Helpers ---
def load_saved_records():
    """Loads saved DNS records from file."""
    if os.path.exists(RECORDS_FILE):
        try:
            with open(RECORDS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def save_records(records):
    """Saves records list to file."""
    with open(RECORDS_FILE, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2)

# Not used anymore
# def append_log_entry(event: dict):
#     """Appends an event as a JSON line in the log file and broadcasts via SSE."""
#     with open(LOG_FILE, "a", encoding="utf-8") as f:
#         f.write(json.dumps(event) + "\n")

#     with listeners_lock:
#         for q in sse_listeners:
#             q.put(event)


def read_previous_logs(limit=100):
    """Reads the last N logged requests from dns_requests.log."""
    if not os.path.exists(LOG_FILE):
        return []

    logs = []
    with open(LOG_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    logs.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    # Return newest entries first
    return logs[-limit:][::-1]

# Helper function to broadcast events
def flush_buffer():
    with buffer_lock:
        if not message_buffer: # no message
            return
        # copy the buffer and empty it
        batch = message_buffer.copy()
        message_buffer.clear()

    # TODO: Sort the buffer
    all_messages = []
    for event in batch:
        all_messages.append(event["message"])
    msg = "".join(all_messages)
    client_ip_host = batch[0]["client"]

    event = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "client": f"{client_ip_host.split(":")[0]}",
        "message": msg,
    }

    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(event) + "\n")

    with listeners_lock:
        for q in sse_listeners:
            q.put(event) # Broadcast message to all listeners

# Message Broadcaster
def batch_flusher():
    """Wakes up every FLUSH_INTERVAL, sorts the buffer, and flushes to clients."""
    while not stop_event.wait(timeout=FLUSH_INTERVAL):
        flush_buffer()

    # Optional: Perform one final flush 
    flush_buffer()
    print("Batch flusher stopped.")


            
# --- Custom Resolver ---
class ConfigurableResolver(BaseResolver):
    def __init__(self, records, broadcast_fn, owned_domain:str = "badfrog.tech"):
        super().__init__()
        self.broadcast_fn = broadcast_fn
        # Map normalized domain names (lowercase, trailing dot) to their record list
        self.records_map = {}
        for rec in records:
            domain_key = rec["domain"].strip().lower().rstrip(".") + "."
            self.records_map.setdefault(domain_key, []).append(rec)
        self.owned_domain = owned_domain

        # self.queue = []
        # self.flag_time = int(datetime.now().timestamp())
        # self.interval = 1

    # https://github.com/paulc/dnslib/blob/e266b75fab4464350346200638dbd08c254b5b01/dnslib/server.py#L113
    @staticmethod
    def base32_decode(input: str, alphabet: str = "abcdefghijklmnopqrstuvwxyz234567"):
        try:
            decoded, buffer = "", ""
            alphabet = alphabet.lower()
            input = input.lower()

            if len(input)%8 != 0: # if not divisable by 8
                len_to_pad = 8 - len(input)%8
                input += "="*len_to_pad

            for character in input:
                if character == "=":
                    binary_clean = "0"*5 # Pad the zeroes in
                else:
                    binary_clean = f"{alphabet.find(character):05b}"
                buffer += binary_clean
            
            ascii_string = "".join([chr(int(buffer[i:i+8], 2)) for i in range(0, len(buffer), 8)]) # Convert string of bits into ascii
        except:
            ascii_string = ""
        
        return ascii_string

    def resolve(self, req, handler):
        global message_buffer
        reply = req.reply()
        qname_str = str(req.q.qname).strip(".")
        qname_lower = str(req.q.qname).lower()
        qtype_val = req.q.qtype
        qtype_name = QTYPE.get(qtype_val, str(qtype_val))

        if f".{self.owned_domain}" in qname_lower:
            subdomain = qname_lower.split(".")[0] # get the subdomain
            message = ConfigurableResolver.base32_decode(subdomain)
        else:
            message = "-"

        # --- Match custom records ---
        matched_records = self.records_map.get(qname_lower, [])
        answers_added = 0
        reply_descriptions = []

        for rec in matched_records:
            rtype = rec["type"].upper()
            rval = rec["value"]
            rttl = int(rec.get("ttl", 60))

            if qtype_name == rtype or qtype_name == "ANY":
                try:
                    if rtype == "A":
                        reply.add_answer(RR(req.q.qname, QTYPE.A, rdata=A(rval), ttl=rttl))
                        answers_added += 1
                        reply_descriptions.append(f"A: {rval}")
                    elif rtype == "CNAME":
                        cname_target = rval if rval.endswith(".") else rval + "."
                        reply.add_answer(RR(req.q.qname, QTYPE.CNAME, rdata=CNAME(cname_target), ttl=rttl))
                        answers_added += 1
                        reply_descriptions.append(f"CNAME: {rval}")
                    elif rtype == "TXT":
                        reply.add_answer(RR(req.q.qname, QTYPE.TXT, rdata=TXT(rval), ttl=rttl))
                        answers_added += 1
                        reply_descriptions.append(f"TXT: {rval}")
                except Exception as e:
                    reply_descriptions.append(f"Error parsing record: {e}")

        if answers_added == 0:
            reply.header.rcode = RCODE.NXDOMAIN
            reply_data = "NXDOMAIN (No record found)"
        else:
            reply_data = ", ".join(reply_descriptions)

        client_ip, client_port = handler.client_address

        event = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "client": f"{client_ip}:{client_port}",
            "qname": str(req.q.qname),
            "qtype": qtype_name,
            "message": message,
            "reply_data": reply_data
        }

        # self.broadcast_fn(event)

        message_buffer.append(event)

        # Process DNS packets in batch
        # Flush DNS packets in queue
        # current_time = int(datetime.now().timestamp())
        # if current_time - self.flag_time > self.interval:
        #     self.flag_time = current_time
        #     client_ip, client_port = handler.client_address

        #     event = {
        #         "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        #         "client": f"{client_ip}:{client_port}",
        #         "qname": str(req.q.qname),
        #         "qtype": qtype_name,
        #         # "message": message,
        #         "message" : "".join(self.queue),
        #         "reply_data": reply_data
        #     }
        #     self.queue.clear()
        #     self.broadcast_fn(event)

        return reply


# --- Server Start / Stop Helpers ---
def start_dns_server(port, owned_domain:str = "badfrog.tech"):
    global dns_server, server_state, active_records, flush_thread

    # Load custom records when server starts
    active_records = load_saved_records()
    # resolver = ConfigurableResolver(active_records, append_log_entry, owned_domain)
    resolver = ConfigurableResolver(active_records, None, owned_domain)
    dns_server = DNSServer(resolver, address="0.0.0.0", port=port, logger=None)
    dns_server.start_thread()

    # Start thread to process event in batches
    flush_thread = threading.Thread(target=batch_flusher, daemon=True)
    flush_thread.start()

    server_state["running"] = True
    server_state["port"] = port


def stop_dns_server():
    global dns_server, server_state, flush_thread
    if dns_server and server_state["running"]:
        dns_server.stop()
        dns_server = None
        server_state["running"] = False
    if flush_thread and flush_thread.is_alive():
        flush_thread.join() # Stop the thread


# --- Web Dashboard Template ---
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Crimson DNS Dashboard</title>
    <style>
        body { font-family: system-ui, -apple-system, sans-serif; margin: 2rem; background: #f8fafc; color: #1e293b; }
        .card { background: white; padding: 1.5rem; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); margin-bottom: 1.5rem; }
        h1, h2, h3 { margin-top: 0; }
        .controls, .form-row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
        input, select { padding: 8px 12px; border: 1px solid #cbd5e1; border-radius: 4px; font-size: 0.95rem; }
        button { padding: 8px 16px; border: none; border-radius: 4px; font-weight: bold; cursor: pointer; }
        .btn-start { background: #22c55e; color: white; }
        .btn-restart { background: #0284c7; color: white; }
        .btn-stop { background: #ef4444; color: white; }
        .btn-add { background: #4f46e5; color: white; }
        .btn-del { background: #fee2e2; color: #b91c1c; border: 1px solid #fca5a5; padding: 4px 8px; cursor: pointer; }
        .status-badge { padding: 4px 10px; border-radius: 999px; font-size: 0.85rem; font-weight: bold; }
        .badge-online { background: #dcfce7; color: #15803d; }
        .badge-offline { background: #fee2e2; color: #b91c1c; }
        .badge-restarting { background: #fef08a; color: #854d0e; animation: pulse 1s infinite; }
        @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }
        .badge-nxdomain { color: #b91c1c; font-weight: bold; }
        .badge-noerror { color: #15803d; font-weight: bold; }
        table { width: 100%; border-collapse: collapse; margin-top: 1rem; }
        th, td { text-align: left; padding: 10px; border-bottom: 1px solid #e2e8f0; font-family: monospace; font-size: 0.9rem; }
        th { background: #f1f5f9; font-family: system-ui; }
        .note { font-size: 0.85rem; color: #64748b; margin-top: 8px; }
        .instruction { background: #f1f5f9; padding: 10px; border-radius: 4px; font-family: monospace; }
        .pill { background: #e0e7ff; color: #3730a3; padding: 2px 6px; border-radius: 4px; font-size: 0.8rem; font-weight: bold; }
    </style>
</head>
<body>
    <div class="card">
        <h1>Crimson DNS Server</h1>
        <div class="controls">
            <label for="port"><strong>UDP Port:</strong></label>
            <input type="number" id="port" value="53" min="1" max="65535" style="width: 90px;">
            <label for="owned_domain"><strong>Selected Domain:</strong></label>
            <input type="text" id="owned_domain" value="badfrog.tech" style="width: 90px;"><br>
            <button class="btn-start" onclick="startServer()">Start</button>
            <button class="btn-restart" onclick="restartServer()">Restart</button>
            <button class="btn-stop" onclick="stopServer()">Stop</button>
            <span>Status: <span id="status-badge" class="status-badge badge-offline">Offline</span></span>
        </div>
        <p class="note">
            Note: Port 53 requires administrator/root privileges. If running without root, use a higher port like <code>5353</code> or <code>8053</code>.
        </p>
    </div>

    <!-- Custom Records Section -->
    <div class="card">
        <h3>Custom DNS Records (Default: Returns No Records / NXDOMAIN)</h3>
        <p class="note" style="margin-bottom: 12px;">
            <strong>Lifecycle Notice:</strong> Custom DNS records will be loaded into memory when the server <strong>starts or restarts</strong>.
        </p>
        <form class="form-row" onsubmit="addRecord(event)">
            <input type="text" id="rec-domain" placeholder="Domain (e.g. example.com)" required>
            <select id="rec-type">
                <option value="A">A (IPv4)</option>
                <option value="CNAME">CNAME (Alias)</option>
                <option value="TXT">TXT (Text)</option>
            </select>
            <input type="text" id="rec-value" placeholder="Value (e.g. 192.168.1.10)" required>
            <input type="number" id="rec-ttl" placeholder="TTL" value="60" style="width: 70px;">
            <button type="submit" class="btn-add">+ Add Record</button>
        </form>

        <table>
            <thead>
                <tr>
                    <th>Domain</th>
                    <th>Type</th>
                    <th>Value</th>
                    <th>TTL</th>
                    <th>Action</th>
                </tr>
            </thead>
            <tbody id="records-body"></tbody>
        </table>
    </div>

    <!-- Real-time and Historical Logs Section -->
    <div class="card">
        <h3>DNS Queries & Responses</h3>
        <small style="color: #64748b;">Previous history loaded from <code>dns_requests.log</code>; new requests appear live.</small>
        <table>
            <thead>
                <tr>
                    <th>Timestamp</th>
                    <th>Client (IP:Port)</th>
                    <th>Message</th>
                </tr>
            </thead>
            <tbody id="log-body"></tbody>
        </table>
    </div>

    <script>
        function updateStatusUI(running, port) {
            const badge = document.getElementById('status-badge');
            if (running) {
                badge.textContent = `Listening on UDP :${port}`;
                badge.className = 'status-badge badge-online';
                document.getElementById('cmd-preview').textContent = `dig @127.0.0.1 -p ${port} example.com`;
            } else {
                badge.textContent = 'Offline';
                badge.className = 'status-badge badge-offline';
            }
        }

        async function fetchStatus() {
            const res = await fetch('/dns/api/dns_status');
            const data = await res.json();
            updateStatusUI(data.running, data.port);
            if (data.port) document.getElementById('port').value = data.port;
        }

        async function startServer() {
            const port = document.getElementById('port').value;
            const owned_domain = document.getElementById('owned_domain').value;
            const res = await fetch('/dns/api/start', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ port: parseInt(port), owned_domain: owned_domain })
            });
            const data = await res.json();
            if (data.error) alert(data.error);
            fetchStatus();
        }

        async function restartServer() {
            const btn = document.querySelector('.btn-restart');
            const badge = document.getElementById('status-badge');
            const port = document.getElementById('port').value;
            const owned_domain = document.getElementById('owned_domain').value;

            // 1. Visual cue: Restart in progress
            btn.disabled = true;
            badge.textContent = 'Restarting...';
            badge.className = 'status-badge badge-restarting';

            try {
                const res = await fetch('/dns/api/restart', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ port: parseInt(port), owned_domain: owned_domain })
                });
                const data = await res.json();

                if (data.error) {
                    alert(data.error);
                    fetchStatus();
                } else {
                    // 2. Visual cue: Restarted successfully
                    badge.textContent = `✓ Restarted successfully (UDP :${data.port})`;
                    badge.className = 'status-badge badge-online';
                    document.getElementById('cmd-preview').textContent = `dig @127.0.0.1 -p ${data.port} example.com`;

                    // Return to the normal status label after 2.5 seconds
                    setTimeout(() => {
                        updateStatusUI(true, data.port);
                    }, 2500);
                }
            } catch (err) {
                alert('Restart failed: ' + err.message);
                fetchStatus();
            } finally {
                btn.disabled = false;
            }
        }

        async function stopServer() {
            await fetch('/dns/api/stop', { method: 'POST' });
            fetchStatus();
        }

        // --- Custom Records Operations ---
        async function fetchRecords() {
            const res = await fetch('/dns/api/records');
            const records = await res.json();
            const tbody = document.getElementById('records-body');
            tbody.innerHTML = '';
            records.forEach((rec, idx) => {
                const tr = document.createElement('tr');
                tr.innerHTML = `
                    <td><strong>${rec.domain}</strong></td>
                    <td><span class="pill">${rec.type}</span></td>
                    <td>${rec.value}</td>
                    <td>${rec.ttl}s</td>
                    <td><button class="btn-del" onclick="deleteRecord(${idx})">Delete</button></td>
                `;
                tbody.appendChild(tr);
            });
        }

        async function addRecord(e) {
            e.preventDefault();
            const domain = document.getElementById('rec-domain').value.trim();
            const type = document.getElementById('rec-type').value;
            const value = document.getElementById('rec-value').value.trim();
            const ttl = parseInt(document.getElementById('rec-ttl').value) || 60;

            await fetch('/dns/api/records', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ domain, type, value, ttl })
            });

            document.getElementById('rec-domain').value = '';
            document.getElementById('rec-value').value = '';
            fetchRecords();
        }

        async function deleteRecord(index) {
            await fetch(`/dns/api/records/${index}`, { method: 'DELETE' });
            fetchRecords();
        }

        // --- Log Presentation ---
        function renderLogRow(log, prepend = false) {
            const tbody = document.getElementById('log-body');
            const tr = document.createElement('tr');
            const message = log.message ? log.message : '-';

            tr.innerHTML = `
                <td>${log.timestamp}</td>
                <td>${log.client}</td>
                <td>${message}</td>
            `;

            if (prepend && tbody.firstChild) {
                tbody.insertBefore(tr, tbody.firstChild);
            } else {
                tbody.appendChild(tr);
            }
        }

        async function fetchPreviousLogs() {
            const res = await fetch('/dns/api/history');
            const logs = await res.json();
            const tbody = document.getElementById('log-body');
            tbody.innerHTML = '';
            logs.forEach(log => renderLogRow(log, false));
        }

        // --- Live SSE Stream ---
        const evtSource = new EventSource('/dns/stream');
        evtSource.onmessage = function(e) {
            const log = JSON.parse(e.data);
            renderLogRow(log, true);
        };

        // Initial Load
        fetchStatus();
        fetchRecords();
        fetchPreviousLogs();
    </script>
</body>
</html>
"""

# --- Flask Routes ---
@dns_blueprint.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)


@dns_blueprint.route("/api/dns_status")
def get_status():
    return jsonify(server_state)


@dns_blueprint.route("/api/history")
def get_history():
    """Returns previous DNS queries from dns_requests.log."""
    return jsonify(read_previous_logs())


@dns_blueprint.route("/api/records", methods=["GET", "POST"])
def handle_records():
    records = load_saved_records()
    if request.method == "POST":
        data = request.get_json() or {}
        new_record = {
            "domain": data.get("domain", "").strip(),
            "type": data.get("type", "A").upper(),
            "value": data.get("value", "").strip(),
            "ttl": int(data.get("ttl", 60))
        }
        records.append(new_record)
        save_records(records)
        return jsonify({"status": "saved", "records": records})
    return jsonify(records)


@dns_blueprint.route("/api/records/<int:index>", methods=["DELETE"])
def delete_record(index):
    records = load_saved_records()
    if 0 <= index < len(records):
        records.pop(index)
        save_records(records)
        return jsonify({"status": "deleted", "records": records})
    return jsonify({"error": "Index out of range"}), 404


@dns_blueprint.route("/api/start", methods=["POST"])
def start_dns():
    if server_state["running"]:
        return jsonify({"message": "Server already running"}), 400

    data = request.get_json() or {}
    port = int(data.get("port", 53))
    owned_domain = data.get("owned_domain", "badfrog.tech")

    try:
        start_dns_server(port, owned_domain)
        return jsonify({"status": "started", "port": port})
    except PermissionError:
        return jsonify({"error": f"Permission denied on port {port}. Run with sudo or use a port > 1024 (e.g. 5353)."}), 403
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@dns_blueprint.route("/api/stop", methods=["POST"])
def stop_dns():
    stop_dns_server()
    return jsonify({"status": "stopped"})


@dns_blueprint.route("/api/restart", methods=["POST"])
def restart_dns():
    data = request.get_json() or {}
    port = int(data.get("port", server_state["port"]))
    owned_domain = data.get("owned_domain", "badfrog.tech")

    stop_dns_server()
    try:
        start_dns_server(port, owned_domain)
        return jsonify({"status": "restarted", "port": port})
    except PermissionError:
        return jsonify({"error": f"Permission denied on port {port}. Run with sudo or use a port > 1024."}), 403
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@dns_blueprint.route("/stream")
def sse_stream():
    """Streams live requests in real-time to connected web clients."""
    def event_generator():
        q = queue.Queue()
        with listeners_lock:
            sse_listeners.append(q)
        try:
            while True:
                data = q.get()
                yield f"data: {json.dumps(data)}\n\n"
        except GeneratorExit:
            with listeners_lock:
                sse_listeners.remove(q)

    return Response(event_generator(), mimetype="text/event-stream")


if __name__ == "__main__":
    dns_blueprint.run(host="127.0.0.1", port=5000, threaded=True)