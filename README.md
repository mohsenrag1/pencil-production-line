# Leadline - pencil production line

Simulated four-station pencil line (graphite core, body, eraser holder, eraser) with a Python backend,
web HMI, InfluxDB and Grafana, all started with Docker Compose.

    docker compose up --build -d

- HMI: http://localhost:5001
- Grafana: http://localhost:3002 (admin / leadline-grafana-2026)
- InfluxDB: http://localhost:8088 (admin / leadline-influx-2026)

Set `STAGE_SECONDS` (default 1.0) lower to run faster, and `WEAR_SCALE` higher (e.g. 5) to make tool-wear faults appear sooner.
Passwords are for local coursework only.
