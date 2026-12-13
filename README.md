# Wooden Table Production Line

Advanced Programming Project implementation for the SRH Applied Mechatronics assignment.

## Product

The system simulates assembly of a wooden table with four components:

1. tabletop
2. legs
3. apron
4. screws

The stations are component making and inspection, table assembly, wood finishing, final inspection, and packaging.

## Run

```powershell
python -m pip install -r requirements.txt
python hmi.py
python prod.py
python anim.py
```

`python anim.py` creates `wooden_table_production_line.gif` in this folder.

## E10 Docker and Grafana

The E10 stack contains an InfluxDB historian, a table-finishing-cell telemetry simulator, and Grafana. The producer models a curing-cell heater with PID control and writes table counts, rejects, machine state, temperature, humidity, and heater status.

```powershell
docker compose -f e10/docker-compose.yml up --build -d
```

The app's Docker container is named `table-e10` (Docker container names cannot contain spaces). Grafana is available at [http://localhost:3000](http://localhost:3000) with local demo credentials `admin` / `table-grafana-local`. Its datasource and dashboard are provisioned automatically. The dashboard graphs table output, rejects, curing temperature/setpoint, humidity, heater output, and machine/fault state.

The producer starts sending demo telemetry as soon as the stack is up. To include HMI production counts in the same dashboard, run the HMI on the host while the stack is running:

```powershell
python hmi.py
```

The HMI defaults match the stack (`http://localhost:8086`, org `table-e10`, bucket `tables`, local token `table-e10-local-token`). If you change the InfluxDB organization, bucket, or token, keep the Grafana datasource and dashboard queries in sync.

Stop the stack with:

```powershell
docker compose -f e10/docker-compose.yml down
```

Credentials are for local development only. Change them before exposing services beyond localhost.

## Project structure

- `prod.py`: wooden-table domain model and production backend
- `hmi.py`: Tkinter HMI and InfluxDB telemetry client
- `anim.py`: renderer-independent simulation state (`tick()` / `snapshot()`) and GIF renderer
- `e10/producer.py`: PID-controlled finishing-cell and table production telemetry simulator
- `e10/docker-compose.yml`: InfluxDB, `table-e10`, and Grafana services
- `e10/grafana/dashboards/wooden-table-e10.json`: provisioned Grafana graphs
- `requirements.txt`: Python dependencies for the HMI and animation
- `wooden_table_production_line.gif`: generated animation preview

## Optional host telemetry settings

The HMI can write telemetry without Docker if an InfluxDB 2.x endpoint is configured:

```powershell
$env:INFLUX_URL = "http://localhost:8086"
$env:INFLUX_ORG = "table-e10"
$env:INFLUX_BUCKET = "tables"
$env:INFLUX_TOKEN = "your-token"
python hmi.py
```
