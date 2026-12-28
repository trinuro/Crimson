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

# Lambda function to tell server how to sort DNS messages
# Dumb sort
def by_first_char(item):
    current_index = item["message"][0]
    current_time = item["timestamp"]
    return (current_index, current_time)


# Helper function to broadcast events
def flush_buffer():
    with buffer_lock:
        if not message_buffer: # no message
            return
        # copy the buffer and empty it
        batch = message_buffer.copy()
        message_buffer.clear()
    
    batch.sort(key=by_first_char)
    # lookup_table = "0123456789abcdef"
    # epoch = 0
    # batch_copy = batch.copy()
    for position, event in enumerate(batch):
        current_index = event["message"][0]
        if position < len(batch) - 1: 
            # next_event = batch[position+1]
            # next_index = next_event["message"][0]
            # if(current_index == next_index):
            #     batch.remove(next_event)
            #     batch.append(next_event)
            while True:
                next_event = batch[position+1]
                next_index = next_event["message"][0]
                if(current_index == next_index):
                    batch.remove(next_event)
                    batch.append(next_event)
                else:
                    break


    all_messages = []
    for event in batch:
        all_messages.append(event["message"][1:]) # ignore the first character bcs it is index
        # all_messages.append(event["message"])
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
            #message = "-"
            message = None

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

        if message:
            event = {
                "timestamp": datetime.now(),
                "client": f"{client_ip}:{client_port}",
                "qname": str(req.q.qname),
                "qtype": qtype_name,
                "message": message,
                "reply_data": reply_data
            }

            message_buffer.append(event)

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
    stop_event.clear()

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

    stop_event.set()

    if flush_thread and flush_thread.is_alive():
        flush_thread.join(timeout = 3) # Stop the thread
        if flush_thread.is_alive():
            print("Error: Flush thread did not exit correctly")
        else:
            flush_thread = None


# --- Web Dashboard Template ---
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Crimson DNS Dashboard</title>
    <style>
        /* ============================================================
           GLOBAL DARK THEME — security-ops palette
           ============================================================ */
        *, *::before, *::after { box-sizing: border-box; }

        :root {
            color-scheme: dark;

            --bg-page:    #050505;
            --bg-card:    #161a25;
            --bg-panel:   #1a1f2e;
            --bg-input:   #12161f;

            --bd-1:       #2a2e3b;
            --bd-2:       #252b3b;
            --bd-3:       #2a3040;
            --bd-hover:   #3a4155;

            --tx-head:    #e8ecf4;
            --tx-body:    #a0aec8;
            --tx-muted:   #6b7a99;
            --tx-muted-2: #8a9ab5;

            --blue:       #3b82f6;
            --blue-soft:  #6b8cff;
            --purple:     #8b5cf6;
            --purple-soft:#a78bfa;
            --green:      #10b981;
            --red:        #dc2626;
            --amber:      #f59e0b;

            --mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas,
                    "Liberation Mono", "Courier New", monospace;
        }

        html, body { background-color: #050505 !important; }

        html { min-height: 100%; }

        body {
            font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
            margin: 0;
            padding: 2rem 1.5rem 3rem;
            min-height: 100vh;
            color: var(--tx-body);
            -webkit-font-smoothing: antialiased;
            position: relative;
        }

        /* Subtle fixed radial glow for depth */
        body::before {
            content: "";
            position: fixed;
            inset: 0;
            pointer-events: none;
            z-index: 0;
            background:
                radial-gradient(circle at 50% -15%, rgba(59, 130, 246, .09) 0%, transparent 55%),
                radial-gradient(circle at 88% 112%, rgba(139, 92, 246, .07) 0%, transparent 50%);
        }

        .dashboard-container {
            position: relative;
            z-index: 1;
            max-width: 1120px;
            margin: 0 auto;
            display: flex;
            flex-direction: column;
            gap: 1.5rem;
        }

        /* ============================================================
           CARD SYSTEM
           ============================================================ */
        .card {
            position: relative;
            background: var(--bg-card);
            border: 1px solid var(--bd-3);
            border-radius: 12px;
            padding: 1.5rem;
            overflow: hidden;
            box-shadow: 0 4px 20px rgba(0, 0, 0, .25);
            transition: border-color .2s ease, box-shadow .2s ease;
        }

        .card:hover {
            border-color: var(--bd-hover);
            box-shadow: 0 8px 28px rgba(0, 0, 0, .45);
        }

        /* 2px gradient top strip, colour-coded per card */
        .card::before {
            content: "";
            position: absolute;
            top: 0; left: 0; right: 0;
            height: 2px;
            background: linear-gradient(90deg,
                        transparent 0%,
                        var(--card-accent, var(--blue)) 30%,
                        var(--card-accent, var(--blue)) 70%,
                        transparent 100%);
            opacity: .9;
        }

        .card-blue   { --card-accent: var(--blue); }
        .card-purple { --card-accent: var(--purple); }
        .card-green  { --card-accent: var(--green); }

        /* Card header: icon + title + subtitle */
        .card-header {
            display: flex;
            align-items: flex-start;
            gap: 12px;
            margin-bottom: 1.35rem;
        }

        .card-icon {
            flex: 0 0 auto;
            width: 38px;
            height: 38px;
            display: grid;
            place-items: center;
            border-radius: 9px;
            color: var(--card-accent, var(--blue));
            background: rgba(59, 130, 246, .10);
            border: 1px solid rgba(59, 130, 246, .25);
        }

        .card-purple .card-icon {
            background: rgba(139, 92, 246, .10);
            border-color: rgba(139, 92, 246, .28);
        }

        .card-green .card-icon {
            background: rgba(16, 185, 129, .10);
            border-color: rgba(16, 185, 129, .28);
        }

        .card-icon svg { display: block; }

        .card-title-group {
            display: flex;
            flex-direction: column;
            gap: 3px;
            min-width: 0;
        }

        .card-title {
            margin: 0;
            font-size: 1.05rem;
            font-weight: 650;
            letter-spacing: .2px;
            color: var(--tx-head);
        }

        .card-subtitle {
            margin: 0;
            font-size: .78rem;
            color: var(--tx-muted);
            letter-spacing: .2px;
        }

        h1, h2, h3 { margin-top: 0; }

        /* ============================================================
           CONTROLS / FORM ROWS
           ============================================================ */
        .controls,
        .form-row {
            display: flex;
            gap: 10px;
            align-items: center;
            flex-wrap: wrap;
        }

        /* the <br> inside .controls forces a line break in flex layout */
        .controls br {
            flex-basis: 100%;
            height: 0;
            margin: 0;
        }

        label {
            font-size: 12px;
            text-transform: uppercase;
            letter-spacing: .5px;
            color: var(--tx-muted-2);
            white-space: nowrap;
        }

        label strong {
            font-weight: 600;
            color: var(--tx-muted-2);
        }

        input,
        select {
            padding: 9px 12px;
            background: var(--bg-input);
            border: 1px solid var(--bd-3);
            border-radius: 7px;
            color: var(--tx-head);
            font-size: .9rem;
            font-family: inherit;
            outline: none;
            transition: border-color .15s ease, box-shadow .15s ease, background .15s ease;
        }

        input::placeholder { color: #4a5570; }

        input:hover,
        select:hover { border-color: var(--bd-hover); }

        input:focus,
        select:focus {
            border-color: var(--blue);
            background: #161b28;
            box-shadow: 0 0 0 3px rgba(59, 130, 246, .16);
        }

        select {
            appearance: none;
            -webkit-appearance: none;
            padding-right: 32px;
            background-image: url("data:image/svg+xml;charset=utf-8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='14' height='14' viewBox='0 0 24 24' fill='none' stroke='%238a9ab5' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpolyline points='6 9 12 15 18 9'/%3E%3C/svg%3E");
            background-repeat: no-repeat;
            background-position: right 10px center;
            cursor: pointer;
        }

        /* width fixes (originals carried tiny inline widths) */
        #port         { width: 100px !important; }
        #owned_domain { width: 200px !important; }

        /* record form: let the text fields breathe */
        .form-row input[type="text"] {
            flex: 1 1 180px;
            min-width: 140px;
        }

        #rec-ttl { flex: 0 0 auto; }

        /* Status line inside .controls */
        .controls > span {
            display: inline-flex;
            align-items: center;
            gap: 8px;
            font-size: 12px;
            text-transform: uppercase;
            letter-spacing: .5px;
            color: var(--tx-muted-2);
        }

        /* ============================================================
           BUTTONS
           ============================================================ */
        button {
            font-family: inherit;
            padding: 9px 18px;
            border: 1px solid transparent;
            border-radius: 7px;
            font-size: .875rem;
            font-weight: 600;
            letter-spacing: .2px;
            cursor: pointer;
            transition: filter .15s ease, transform .15s ease, box-shadow .15s ease;
        }

        button:hover:not(:disabled) {
            filter: brightness(1.15);
            transform: translateY(-1px);
        }

        button:active:not(:disabled) {
            filter: brightness(.92);
            transform: translateY(0);
        }

        button:disabled {
            opacity: .55;
            cursor: not-allowed;
        }

        button:focus-visible {
            outline: 2px solid var(--blue-soft);
            outline-offset: 2px;
        }

        .btn-start {
            background: linear-gradient(180deg, #10b981 0%, #0d9668 100%);
            border-color: rgba(16, 185, 129, .55);
            color: #04140d;
            box-shadow: 0 2px 10px rgba(16, 185, 129, .18);
        }

        .btn-restart {
            background: linear-gradient(180deg, #3b82f6 0%, #2563eb 100%);
            border-color: rgba(59, 130, 246, .55);
            color: #ffffff;
            box-shadow: 0 2px 10px rgba(59, 130, 246, .18);
        }

        .btn-stop {
            background: linear-gradient(180deg, #dc2626 0%, #8b0000 100%);
            border-color: rgba(220, 38, 38, .55);
            color: #ffffff;
            box-shadow: 0 2px 10px rgba(220, 38, 38, .18);
        }

        .btn-add {
            background: linear-gradient(180deg, #8b5cf6 0%, #6d28d9 100%);
            border-color: rgba(139, 92, 246, .55);
            color: #ffffff;
            box-shadow: 0 2px 10px rgba(139, 92, 246, .18);
        }

        .btn-del {
            background: rgba(220, 38, 38, .12);
            border: 1px solid rgba(220, 38, 38, .35);
            color: #f87171;
            padding: 5px 12px;
            font-size: .78rem;
            font-weight: 600;
        }

        .btn-del:hover:not(:disabled) {
            background: rgba(220, 38, 38, .20);
            border-color: rgba(220, 38, 38, .6);
        }

        /* ============================================================
           STATUS BADGES  (classNames set directly by JS — must match)
           ============================================================ */
        .status-badge {
            display: inline-flex;
            align-items: center;
            gap: 7px;
            padding: 5px 12px;
            border-radius: 999px;
            font-size: .78rem;
            font-weight: 600;
            letter-spacing: .3px;
            text-transform: none;
            white-space: nowrap;
            border: 1px solid transparent;
            transition: background .2s ease, color .2s ease, border-color .2s ease;
        }

        .status-badge::before {
            content: "";
            width: 7px;
            height: 7px;
            border-radius: 50%;
            background: currentColor;
            box-shadow: 0 0 8px currentColor;
            flex: 0 0 auto;
        }

        .badge-online {
            background: rgba(16, 185, 129, .12);
            border-color: rgba(16, 185, 129, .35);
            color: #34d399;
        }

        .badge-offline {
            background: rgba(220, 38, 38, .12);
            border-color: rgba(220, 38, 38, .32);
            color: #f87171;
        }

        .badge-restarting {
            background: rgba(245, 158, 11, .12);
            border-color: rgba(245, 158, 11, .35);
            color: #fbbf24;
            animation: pulse 1s infinite;
        }

        @keyframes pulse {
            0%, 100% { opacity: 1; }
            50%      { opacity: .45; }
        }

        /* ============================================================
           NOTES / CODE / PILLS
           ============================================================ */
        .note {
            font-size: .8rem;
            line-height: 1.6;
            color: var(--tx-muted);
            margin-top: 12px;
        }

        .note strong { color: var(--tx-muted-2); font-weight: 600; }

        code {
            font-family: var(--mono);
            font-size: .85em;
            padding: 1px 6px;
            border-radius: 4px;
            background: var(--bg-input);
            border: 1px solid var(--bd-3);
            color: var(--blue-soft);
        }

        .instruction {
            background: var(--bg-panel);
            border: 1px solid var(--bd-3);
            padding: 10px 12px;
            border-radius: 8px;
            font-family: var(--mono);
            font-size: .82rem;
            color: var(--tx-body);
        }

        .pill {
            display: inline-block;
            padding: 2px 8px;
            border-radius: 5px;
            font-size: .72rem;
            font-weight: 700;
            letter-spacing: .5px;
            background: rgba(139, 92, 246, .14);
            border: 1px solid rgba(139, 92, 246, .30);
            color: var(--purple-soft);
        }

        /* ============================================================
           TABLES
           ============================================================ */
        .table-wrap {
            margin-top: 1rem;
            overflow-x: auto;
            border: 1px solid var(--bd-2);
            border-radius: 8px;
            background: var(--bg-input);
        }

        .table-wrap--scroll {
            max-height: 460px;
            overflow-y: auto;
        }

        table {
            width: 100%;
            border-collapse: collapse;
            margin-top: 0;
        }

        th, td {
            text-align: left;
            padding: 11px 14px;
            border-bottom: 1px solid var(--bd-2);
            font-family: var(--mono);
            font-size: .84rem;
            color: var(--tx-body);
            vertical-align: middle;
        }

        th {
            position: sticky;
            top: 0;
            z-index: 2;
            background: #12161f;
            font-family: system-ui, -apple-system, sans-serif;
            font-size: .72rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: .6px;
            color: var(--tx-muted-2);
            border-bottom: 1px solid var(--bd-3);
            white-space: nowrap;
        }

        tbody tr { transition: background .15s ease; }
        tbody tr:hover { background: rgba(59, 130, 246, .05); }
        tbody tr:last-child td { border-bottom: none; }

        td strong {
            color: var(--tx-head);
            font-weight: 600;
        }

        /* Log table accents */
        #log-body td:first-child { color: var(--tx-muted); white-space: nowrap; }
        #log-body td:nth-child(2) { color: var(--blue-soft); }
        #log-body td:last-child { color: var(--tx-body); word-break: break-word; }

        /* ============================================================
           SCROLLBARS (GitHub dark)
           ============================================================ */
        ::-webkit-scrollbar { width: 10px; height: 10px; }
        ::-webkit-scrollbar-track { background: #0d1117; }
        ::-webkit-scrollbar-thumb {
            background: #30363d;
            border-radius: 6px;
            border: 2px solid #0d1117;
        }
        ::-webkit-scrollbar-thumb:hover { background: #3f4650; }

        /* ============================================================
           RESPONSIVE
           ============================================================ */
        @media (max-width: 768px) {
            body { padding: 1rem .75rem 2rem; }

            .dashboard-container { gap: 1rem; }

            .card { padding: 1.15rem; }

            .controls,
            .form-row {
                flex-direction: column;
                align-items: stretch;
            }

            .controls br { display: none; }

            .controls > span { justify-content: flex-start; }

            input,
            select,
            .form-row input[type="text"],
            #port,
            #owned_domain {
                width: 100% !important;
                flex: 1 1 auto;
            }

            button { width: 100%; }

            .btn-del { width: auto; }

            .card-header { gap: 10px; }
        }
    </style>
</head>
<body>
    <div class="dashboard-container">

        <!-- ============ SERVER CONTROL ============ -->
        <div class="card card-blue">
            <div class="card-header">
                <div class="card-icon" aria-hidden="true">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none"
                         stroke="currentColor" stroke-width="2"
                         stroke-linecap="round" stroke-linejoin="round">
                        <rect x="2" y="2" width="20" height="8" rx="2"/>
                        <rect x="2" y="14" width="20" height="8" rx="2"/>
                        <line x1="6" y1="6" x2="6.01" y2="6"/>
                        <line x1="6" y1="18" x2="6.01" y2="18"/>
                    </svg>
                </div>
                <div class="card-title-group">
                    <h1 class="card-title">Crimson DNS Server</h1>
                    <p class="card-subtitle">Authoritative resolver &middot; UDP listener control</p>
                </div>
            </div>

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

        <!-- ============ CUSTOM RECORDS ============ -->
        <div class="card card-purple">
            <div class="card-header">
                <div class="card-icon" aria-hidden="true">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none"
                         stroke="currentColor" stroke-width="2"
                         stroke-linecap="round" stroke-linejoin="round">
                        <ellipse cx="12" cy="5" rx="9" ry="3"/>
                        <path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/>
                        <path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/>
                    </svg>
                </div>
                <div class="card-title-group">
                    <h3 class="card-title">Custom DNS Records</h3>
                    <p class="card-subtitle">Default behaviour: no records &rarr; NXDOMAIN</p>
                </div>
            </div>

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

            <div class="table-wrap">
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
        </div>

        <!-- ============ LOGS ============ -->
        <div class="card card-green">
            <div class="card-header">
                <div class="card-icon" aria-hidden="true">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none"
                         stroke="currentColor" stroke-width="2"
                         stroke-linecap="round" stroke-linejoin="round">
                        <polyline points="4 17 10 11 4 5"/>
                        <line x1="12" y1="19" x2="20" y2="19"/>
                    </svg>
                </div>
                <div class="card-title-group">
                    <h3 class="card-title">DNS Queries &amp; Responses</h3>
                    <p class="card-subtitle">Previous history loaded from <code>dns_requests.log</code>; new requests appear live.</p>
                </div>
            </div>

            <div class="table-wrap table-wrap--scroll">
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
        </div>

    </div>

    <script>
        function updateStatusUI(running, port) {
            const badge = document.getElementById('status-badge');
            if (running) {
                badge.textContent = `Listening on UDP :${port}`;
                badge.className = 'status-badge badge-online';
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
                    // document.getElementById('cmd-preview').textContent = `dig @127.0.0.1 -p ${data.port} example.com`;

                    // Return to the normal status label after 2.5 seconds
                    setTimeout(() => {
                        updateStatusUI(true, data.port);
                        //fetchStatus();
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
    try:
        port = int(data.get("port", 53))
        if not (port > 0 and port < 65536):
            raise Exception("Invalid port range")
    except TypeError:
        return jsonify({"error": "Provide a valid number"}), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500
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
    try:
        port = int(data.get("port", server_state["port"]))
        if not (port > 0 and port < 65536):
            raise Exception("Invalid port range")
    except TypeError:
        return jsonify({"error": "Provide a valid number"}), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500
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