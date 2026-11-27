import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import numpy as np
import smbus

sys.path.insert(0, str(Path(__file__).parent))
from bme280_driver import BME280RegisterDriver
from telemetry_validator import compute_allan_deviation, read_linux_system_health

driver = BME280RegisterDriver(smbus.SMBus(1), 0x77)
driver.verify_hardware_identity()
driver.load_calibration_nvm()
driver.configure_forced_mode()
temp_history: list[float] = []

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"><title>RPi 3B+ & BME280 Live Telemetry</title>
<style>
  body { background:#0d1117; color:#c9d1d9; font-family:system-ui,sans-serif; margin:0; padding:24px; }
  h1 { color:#58a6ff; margin-bottom:4px; }
  .sub { color:#8b949e; margin-bottom:20px; font-size:14px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:16px; margin-bottom:24px; }
  .card { background:#161b22; border:1px solid #30363d; border-radius:10px; padding:16px; }
  .label { font-size:12px; color:#8b949e; text-transform:uppercase; }
  .val { font-size:28px; font-weight:700; color:#f0f6fc; margin-top:6px; }
  .ok { color:#3fb950; } .warn { color:#f85149; }
  canvas { background:#161b22; border:1px solid #30363d; border-radius:10px; width:100%; height:260px; }
</style>
</head>
<body>
<h1>Raspberry Pi 3B+ & Bosch BME280 — Live Lab Dashboard</h1>
<div class="sub">Hardware-in-the-Loop Register Telemetry (I2C 0x77 | Chip ID 0x60 | 1 Hz Stream)</div>
<div class="grid">
  <div class="card"><div class="label">Ambient Temp</div><div class="val" id="t">--</div></div>
  <div class="card"><div class="label">Barometric Pressure</div><div class="val" id="p">--</div></div>
  <div class="card"><div class="label">Relative Humidity</div><div class="val" id="h">--</div></div>
  <div class="card"><div class="label">SoC CPU Temp</div><div class="val" id="soc">--</div></div>
  <div class="card"><div class="label">Allan Dev (τ=1s)</div><div class="val" id="adev">--</div></div>
  <div class="card"><div class="label">Power Health</div><div class="val ok" id="pwr">--</div></div>
</div>
<canvas id="chart" width="900" height="260"></canvas>
<script>
const temps = [];
async function poll() {
  const r = await fetch('/api/telemetry');
  const d = await r.json();
  document.getElementById('t').textContent = d.temperature_c.toFixed(3) + ' °C';
  document.getElementById('p').textContent = d.pressure_hpa.toFixed(2) + ' hPa';
  document.getElementById('h').textContent = d.humidity_rh.toFixed(1) + ' %';
  document.getElementById('soc').textContent = d.soc_temp_c.toFixed(1) + ' °C';
  document.getElementById('adev').textContent = d.adev_tau1_c.toFixed(5) + ' °C';
  const pwr = document.getElementById('pwr');
  pwr.textContent = d.undervoltage ? 'UNDERVOLT!' : 'HEALTHY (' + d.throttled + ')';
  pwr.className = 'val ' + (d.undervoltage ? 'warn' : 'ok');
  temps.push(d.temperature_c); if (temps.length > 60) temps.shift();
  draw();
}
function draw() {
  const c = document.getElementById('chart'), ctx = c.getContext('2d');
  ctx.clearRect(0, 0, c.width, c.height);
  if (temps.length < 2) return;
  const min = Math.min(...temps) - 0.02, max = Math.max(...temps) + 0.02;
  ctx.strokeStyle = '#58a6ff'; ctx.lineWidth = 2.5; ctx.beginPath();
  temps.forEach((v, i) => {
    const x = 30 + (i / 59) * (c.width - 60);
    const y = c.height - 30 - ((v - min) / (max - min)) * (c.height - 60);
    i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.fillStyle = '#8b949e'; ctx.font = '12px sans-serif';
  ctx.fillText('Max: ' + max.toFixed(3) + ' °C', 35, 20);
  ctx.fillText('Min: ' + min.toFixed(3) + ' °C', 35, c.height - 10);
}
setInterval(poll, 1000); poll();
</script>
</body>
</html>"""

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/telemetry":
            env = driver.read_compensated()
            soc_t, flags, uv = read_linux_system_health()
            temp_history.append(env["temperature_c"])
            if len(temp_history) > 120:
                temp_history.pop(0)
            adev = compute_allan_deviation(np.array(temp_history), 1.0).get("adev_tau1_c", 0.0)
            payload = {**env, "soc_temp_c": soc_t, "throttled": flags, "undervoltage": uv, "adev_tau1_c": adev}
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML_PAGE.encode("utf-8"))
    def log_message(self, *args): pass

if __name__ == "__main__":
    print("[LIVE DASHBOARD] Running at http://raspberrypi.local:8080 (Press Ctrl+C to stop)")
    HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
