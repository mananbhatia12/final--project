# AI Tool Disclosure

AI tool: GitHub Copilot / Copilot SDK

## Relevant prompts

1. "Create an object-oriented Python wooden-table production line based on the ball-pen reference, with at least four components and explicit defect reasons."
2. "Add a Tkinter HMI with start, stop, reset, counters, pipeline stage visualization, and rejection log."
3. "Integrate optional InfluxDB telemetry and provision a Grafana dashboard using Docker Compose."
4. "Generate a short unit test suite and an 7-10 page PDF report."

## Corrections made

- Changed the reference ball-pen domain model to tables and corrected component names.
- Added finishing as a separate production stage.
- Added an explicit reset control.
- Added a safe failure mode so the HMI continues working when InfluxDB is unavailable.
- Added unit tests for component rejection, table completeness, assembly failure, and target production.
- Checked JSON/YAML syntax and Python imports after generation.

## Benefits

The AI tool accelerated boilerplate generation, reduced repetitive HMI code, and suggested project structure. All generated logic was reviewed and adapted to the wooden-table scenario. Local tests and commands remain the source of verification.
