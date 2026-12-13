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
python -m unittest -v
python anim.py
```

## Telemetry

```powershell
docker compose up -d
```

- Grafana: http://localhost:3000
- InfluxDB: http://localhost:8086
- Grafana credentials: `admin` / `admin`
- InfluxDB token: `srh-ap-token`

The HMI sends `parts_produced`, `reject_count`, and `machine_state` to InfluxDB. Telemetry failure does not stop production.

## Project structure

- `prod.py`: domain model and production backend
- `hmi.py`: Tkinter HMI and instrumented production thread
- `telemetry.py`: optional InfluxDB client
- `anim.py`: GIF animation generator
- `test_prod.py`: focused unit tests
- `docker-compose.yml`: InfluxDB and Grafana services
- `index.html`: project website
- `generate_report.py`: PDF report generator

## AI tool disclosure

This project was assisted by an AI coding tool. Relevant prompts and correction steps are included in `AI_DISCLOSURE.md` and in the generated PDF appendix.
