"""Generate grafana/dashboards/leadline.json for the Leadline pencil production line.

Usage:  python gen_dashboard.py            -> writes leadline.json next to this script
Change TEMP_FIELD if the backend writes the temperature under another field name.
"""
import json
import os

DS = {"type": "influxdb", "uid": "influxdb-leadline"}
MEASUREMENT = "pencil_line"
TEMP_FIELD = "temperature_c"   # <- assumption: check the field name your backend writes
panels = []


def flux(fields, last=True, rename=None, rng=None):
    """Build a Flux query for one or more fields of the measurement."""
    cond = " or ".join(f'r._field == "{f}"' for f in fields)
    rng = rng or ("-7d" if last else "v.timeRangeStart, stop: v.timeRangeStop")
    q = ('from(bucket: v.defaultBucket)\n'
         f'  |> range(start: {rng})\n'
         f'  |> filter(fn: (r) => r._measurement == "{MEASUREMENT}" and ({cond}))')
    if last:
        q += "\n  |> last()"
    if rename:
        expr = ""
        for k, v in rename.items():
            expr += f'if r._field == "{k}" then "{v}" else '
        expr += "r._field"
        q += f"\n  |> map(fn: (r) => ({{r with _field: {expr}}}))"
    q += '\n  |> keep(columns: ["_time", "_value", "_field"])'
    return q


def panel(ptype, title, x, y, w, h, query, options=None, defaults=None, overrides=None):
    p = {
        "id": len(panels) + 1, "type": ptype, "title": title,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "datasource": DS,
        "targets": [{"refId": "A", "query": query}],
        "fieldConfig": {"defaults": defaults or {}, "overrides": overrides or []},
    }
    if options:
        p["options"] = options
    panels.append(p)


def thresholds(*steps):
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for c, v in steps]}


def reduce_last():
    return {"calcs": ["lastNotNull"], "fields": "", "values": False}


def fixed(color):
    return {"mode": "fixed", "fixedColor": color}


def color_override(name, color):
    return {"matcher": {"id": "byName", "options": name},
            "properties": [{"id": "color", "value": fixed(color)}]}


STATE_MAP = [{"type": "value", "options": {
    "0": {"text": "STOPPED", "color": "orange", "index": 0},
    "1": {"text": "RUNNING", "color": "green", "index": 1},
    "2": {"text": "FAULT", "color": "red", "index": 2}}}]

# ---- row 0: key numbers -----------------------------------------------
panel("stat", "Machine state", 0, 0, 5, 5, flux(["state_code"]),
      options={"colorMode": "background", "graphMode": "none", "textMode": "value",
               "reduceOptions": reduce_last()},
      defaults={"mappings": STATE_MAP, "thresholds": thresholds(("orange", None))})
panel("stat", "Total pencils", 5, 0, 4, 5, flux(["total_products"]),
      options={"colorMode": "value", "graphMode": "none", "reduceOptions": reduce_last()},
      defaults={"color": fixed("blue")})
panel("stat", "Good", 9, 0, 4, 5, flux(["good_products"]),
      options={"colorMode": "value", "graphMode": "none", "reduceOptions": reduce_last()},
      defaults={"color": fixed("green")})
panel("stat", "Defective", 13, 0, 4, 5, flux(["defective_products"]),
      options={"colorMode": "value", "graphMode": "none", "reduceOptions": reduce_last()},
      defaults={"color": fixed("red")})
panel("gauge", "Yield (%)", 17, 0, 4, 5, flux(["yield_pct"]),
      options={"reduceOptions": reduce_last(), "showThresholdMarkers": True},
      defaults={"unit": "percent", "min": 0, "max": 100,
                "thresholds": thresholds(("red", None), ("orange", 80), ("green", 95))})
panel("stat", "Machine faults", 21, 0, 3, 5, flux(["faults_total"]),
      options={"colorMode": "background", "graphMode": "none", "reduceOptions": reduce_last()},
      defaults={"thresholds": thresholds(("green", None), ("red", 1))})

# ---- row 1: trends ------------------------------------------------------
panel("timeseries", "Temperature (°C)", 0, 5, 12, 8,
      flux([TEMP_FIELD], last=False),
      defaults={"unit": "celsius", "color": fixed("orange"),
                "custom": {"lineWidth": 2, "fillOpacity": 10, "spanNulls": True}})
panel("timeseries", "Production counts", 12, 5, 12, 8,
      flux(["total_products", "good_products", "defective_products"], last=False,
           rename={"total_products": "Total", "good_products": "Good",
                   "defective_products": "Defective"}),
      defaults={"custom": {"lineWidth": 2, "fillOpacity": 5, "spanNulls": True}},
      overrides=[color_override("Total", "blue"), color_override("Good", "green"),
                 color_override("Defective", "red")])

# ---- row 2: state history ----------------------------------------------
panel("state-timeline", "Machine state history", 0, 13, 24, 5,
      flux(["state_code"], last=False),
      options={"showValue": "auto", "rowHeight": 0.8, "mergeValues": True},
      defaults={"mappings": STATE_MAP, "custom": {"fillOpacity": 70}})

# ---- row 3: quality -------------------------------------------------------
panel("timeseries", "Yield (%)", 0, 18, 12, 7,
      flux(["yield_pct"], last=False),
      defaults={"unit": "percent", "min": 0, "max": 100, "color": fixed("green"),
                "custom": {"lineWidth": 2, "fillOpacity": 10, "spanNulls": True}})
panel("timeseries", "Faults over time", 12, 18, 12, 7,
      flux(["faults_total"], last=False),
      defaults={"color": fixed("red"), "min": 0, "decimals": 0,
                "custom": {"lineWidth": 2, "drawStyle": "line", "lineInterpolation": "stepAfter",
                           "fillOpacity": 10, "spanNulls": True}})

dashboard = {
    "id": None, "uid": "leadline", "title": "Leadline Pencil Production Line",
    "tags": ["SRH", "production", "pencil"], "timezone": "browser",
    "schemaVersion": 39, "version": 1, "refresh": "5s",
    "time": {"from": "now-15m", "to": "now"},
    "panels": panels,
    "templating": {"list": []}, "annotations": {"list": []},
}

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "leadline.json")
with open(out, "w", encoding="utf-8") as fh:
    json.dump(dashboard, fh, indent=2)
print(f"wrote {out} with {len(panels)} panels")
