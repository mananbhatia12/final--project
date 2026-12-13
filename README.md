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

## Tests

```powershell
python -m unittest -v test_mes.py
```

## Optional InfluxDB telemetry

The HMI sends `parts_produced`, `reject_count`, and `machine_state` to an InfluxDB 2.x endpoint. Configure it with:

```powershell
$env:INFLUX_URL = "http://localhost:8086"
$env:INFLUX_ORG = "srh"
$env:INFLUX_BUCKET = "wooden_tables"
$env:INFLUX_TOKEN = "your-token"
python hmi.py
```

## Project structure

- `prod.py`: domain model and production backend
- `hmi.py`: Tkinter HMI, work-order queue, PDF report export, and optional InfluxDB client
- `mes.py`: per-order production metrics, rejection history, and product genealogy
- `work_orders.py`: table component variants, work orders, and saved recipes
- `anim.py`: renderer-independent simulation state (`tick()` / `snapshot()`) and GIF renderer
- `wooden_table_production_line.gif`: generated animation preview

The MES HMI provides serial-numbered work orders, table-component recipes, a production queue, rejection log, and assembly genealogy. Use **Download report PDF** in the HMI to export cumulative production records from the current application session.
