"""Leadline - pencil production line: backend (state machine, quality control) and HMI."""
import os, random, threading, time
from datetime import datetime, timezone
from flask import Flask, jsonify, render_template
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

app = Flask(__name__)
URL = os.getenv("INFLUX_URL", "http://influxdb:8086")
TOKEN = os.getenv("INFLUX_TOKEN", "leadline-dev-token")
ORG = os.getenv("INFLUX_ORG", "srh")
BUCKET = os.getenv("INFLUX_BUCKET", "pencil")
STAGE_SECONDS = float(os.getenv("STAGE_SECONDS", "1.0"))
WEAR_SCALE = float(os.getenv("WEAR_SCALE", "1.0"))

AMBIENT, TEMP_WARN, TEMP_LIMIT = 22.0, 38.0, 45.0
HEAT = (0.0, 0.6)            # heating per station while running (°C)
COOLING = 0.3                # °C per second while not running
WEAR_PER_PENCIL = 2.0        # % tool wear per pencil (x WEAR_SCALE)
JAM_P = 0.004                # chance of a jam per station
STATIONS = ["Graphite core feed", "Body assembly", "Eraser holder fitting", "Eraser insertion"]
REASONS = ["Graphite core off-centre or broken", "Body halves misaligned",
           "Eraser holder loose or crooked", "Eraser not seated in the holder"]
CODE = {"STOPPED": 0, "RUNNING": 1, "FAULT": 2}

lock = threading.Lock()
stop_ev = threading.Event()
last_stop = time.time()
_client = None


def fresh():
    return {"machine_state": "STOPPED", "total_products": 0, "good_products": 0,
            "defective_products": 0, "faults_total": 0, "temperature": AMBIENT,
            "wear": [0.0] * 4, "current_station": "Idle", "fault_reason": "", "fault_time": "",
            "last_defect_reason": "", "last_defect_station": 0,
            "defects_by_station": {"1": 0, "2": 0, "3": 0, "4": 0}}


state = fresh()


def snapshot():
    with lock:
        s = dict(state); s["wear"] = list(state["wear"])
        s["defects_by_station"] = dict(state["defects_by_station"])
    s["limits"] = {"temp_warn": TEMP_WARN, "temp_limit": TEMP_LIMIT}
    s["stations"] = STATIONS
    return s


def write(s):
    global _client
    try:
        if _client is None:
            _client = InfluxDBClient(url=URL, token=TOKEN, org=ORG, timeout=3000)
        t = s["total_products"]
        p = (Point("pencil_line").tag("line", "pencil-line-01")
             .field("state_code", CODE[s["machine_state"]])
             .field("total_products", t).field("good_products", s["good_products"])
             .field("defective_products", s["defective_products"])
             .field("yield_pct", round(100.0 * s["good_products"] / t, 1) if t else 100.0)
             .field("faults_total", s["faults_total"])
             .field("temperature_c", float(s["temperature"]))
             .time(datetime.now(timezone.utc), WritePrecision.S))
        for i, w in enumerate(s["wear"], 1):
            p.field(f"wear_s{i}", round(w, 1))
        _client.write_api(write_options=SYNCHRONOUS).write(bucket=BUCKET, org=ORG, record=p)
    except Exception as exc:  # the line keeps running if the database is down
        app.logger.warning("InfluxDB write skipped: %s", exc)


def fault(reason):  # caller holds the lock
    state.update(machine_state="FAULT", fault_reason=reason, current_station="FAULT",
                 fault_time=datetime.now().strftime("%H:%M:%S"))
    state["faults_total"] += 1


def loop(ev):
    global last_stop
    while not ev.is_set():
        for i, name in enumerate(STATIONS):
            if ev.is_set():
                return
            with lock:
                if state["machine_state"] != "RUNNING":
                    return
                state["current_station"] = f"{i + 1}. {name}"
                state["temperature"] = round(state["temperature"] + random.uniform(*HEAT), 1)
                if state["wear"][i] >= 100:
                    fault(f"Tool worn out at station {i + 1} ({name}) - maintenance required")
                elif state["temperature"] >= TEMP_LIMIT:
                    fault(f"Over-temperature {state['temperature']:.1f} °C (limit {TEMP_LIMIT:.0f} °C)")
                elif random.random() < JAM_P:
                    fault(f"Mechanical jam at station {i + 1} ({name})")
                faulted = state["machine_state"] == "FAULT"
            write(snapshot())
            if faulted:
                last_stop = time.time(); ev.set(); return
            for _ in range(8):
                if ev.is_set():
                    break
                time.sleep(STAGE_SECONDS / 8)
        if ev.is_set():
            return
        with lock:  # quality inspection of the finished pencil
            state["total_products"] += 1
            for i in range(4):
                state["wear"][i] = min(100.0, state["wear"][i] +
                                       WEAR_PER_PENCIL * WEAR_SCALE * random.uniform(0.8, 1.2))
            p = (0.03 + 0.002 * max(0.0, max(state["wear"]) - 60)
                 + 0.01 * max(0.0, state["temperature"] - TEMP_WARN))
            if random.random() < min(p, 0.5):
                st = random.choices(range(4), weights=[w + 10 for w in state["wear"]])[0]
                state["defective_products"] += 1
                state["defects_by_station"][str(st + 1)] += 1
                state["last_defect_station"] = st + 1
                state["last_defect_reason"] = REASONS[st]
            else:
                state["good_products"] += 1
                state["last_defect_station"], state["last_defect_reason"] = 0, ""
        write(snapshot())


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/status")
def status():
    return jsonify(snapshot())


@app.post("/api/start")
def start():
    global stop_ev
    with lock:
        if state["machine_state"] == "FAULT":
            return jsonify(ok=False, message="FAULT: " + state["fault_reason"] + ". Fix it, then press RESET."), 409
        if state["machine_state"] == "RUNNING":
            return jsonify(ok=True, message="Already running.")
        cooled = state["temperature"] - COOLING * (time.time() - last_stop)
        state["temperature"] = round(max(AMBIENT, cooled), 1)
        state["machine_state"] = "RUNNING"
        stop_ev = threading.Event(); ev = stop_ev
    threading.Thread(target=loop, args=(ev,), daemon=True).start()
    write(snapshot())
    return jsonify(ok=True, message="Production started.")


@app.post("/api/stop")
def stop():
    global last_stop
    stop_ev.set()
    with lock:
        if state["machine_state"] == "RUNNING":
            state.update(machine_state="STOPPED", current_station="Stopped by operator")
            last_stop = time.time()
    write(snapshot())
    return jsonify(ok=True, message="Production stopped.")


@app.post("/api/maintenance")
def maintenance():
    """Replace worn tools (small CMMS function): resets wear and clears a wear fault."""
    with lock:
        if state["machine_state"] == "RUNNING":
            return jsonify(ok=False, message="Stop the machine before maintenance."), 409
        state["wear"] = [0.0] * 4
        if state["machine_state"] == "FAULT" and "worn out" in state["fault_reason"]:
            state.update(machine_state="STOPPED", fault_reason="", current_station="Idle")
    write(snapshot())
    return jsonify(ok=True, message="Tools replaced, wear reset to 0 %.")


@app.post("/api/reset")
def reset():
    global last_stop
    stop_ev.set()
    with lock:
        state.clear(); state.update(fresh()); last_stop = time.time()
    write(snapshot())
    return jsonify(ok=True, message="Machine reset.")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, threaded=True)
