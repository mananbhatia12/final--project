"""Simulate E10 telemetry for a wooden-table finishing and curing cell."""

from __future__ import annotations

import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Union


INFLUX_URL = os.getenv("INFLUX_URL", "http://localhost:8086").rstrip("/")
INFLUX_ORG = os.getenv("INFLUX_ORG", "table-e10")
INFLUX_BUCKET = os.getenv("INFLUX_BUCKET", "tables")
INFLUX_TOKEN = os.getenv("INFLUX_TOKEN", "table-e10-local-token")
LINE = "table-line-01"
SOURCE = "container-simulator"

TEMP_SETPOINT_C = 55.0
TEMP_MIN_FAULT_C = 48.0
COOLING_RATE_C = 0.30
HEATER_GAIN_C = 0.50
PID_KP, PID_KI, PID_KD = 10.0, 2.0, 0.5
HEATER_TRIP_PROBABILITY = 0.003
HEATER_TRIP_MIN_TICKS = 60
HEATER_TRIP_MAX_TICKS = 90
TICK_SECONDS = 1.0

FieldValue = Union[float, int, str]
STATES = ("Productive", "Standby", "Unscheduled Downtime")
STATE_WEIGHTS = (0.85, 0.10, 0.05)
STATE_CODES = {
    "Productive": 1,
    "Standby": 0,
    "Unscheduled Downtime": -1,
    "Fault": -2,
}


class PIDController:
    def __init__(
        self,
        kp: float,
        ki: float,
        kd: float,
        setpoint: float,
        initial_integral: float = 0.0,
    ) -> None:
        self.kp = kp
        self.ki = ki
        self.kd = kd
        self.setpoint = setpoint
        self.integral = initial_integral
        self.previous_error = 0.0

    def compute(self, measured: float, dt: float) -> float:
        error = self.setpoint - measured
        self.integral = max(-100.0, min(100.0, self.integral + error * dt))
        derivative = (error - self.previous_error) / dt if dt > 0 else 0.0
        self.previous_error = error
        output = self.kp * error + self.ki * self.integral + self.kd * derivative
        return max(0.0, min(100.0, output))


class TableE10Simulator:
    def __init__(self, seed: int | None = None) -> None:
        self.rng = random.Random(seed)
        steady_state_integral = (
            COOLING_RATE_C / HEATER_GAIN_C * 100.0 / PID_KI
        )
        self.pid = PIDController(
            PID_KP, PID_KI, PID_KD, TEMP_SETPOINT_C, steady_state_integral,
        )
        self.temperature_c = TEMP_SETPOINT_C
        self.humidity_pct = 48.0
        self.machine_state = "Productive"
        self.parts_produced = 0
        self.reject_count = 0
        self.heater_trip_remaining = 0

    def _next_state(self) -> str:
        if self.rng.random() < 0.92:
            return self.machine_state
        return self.rng.choices(STATES, weights=STATE_WEIGHTS)[0]

    def tick(self) -> Dict[str, FieldValue]:
        if self.heater_trip_remaining > 0:
            heater_ok = False
            self.heater_trip_remaining -= 1
        elif self.rng.random() < HEATER_TRIP_PROBABILITY:
            heater_ok = False
            self.heater_trip_remaining = (
                self.rng.randint(HEATER_TRIP_MIN_TICKS, HEATER_TRIP_MAX_TICKS) - 1
            )
        else:
            heater_ok = True

        heater_output_pct = self.pid.compute(self.temperature_c, TICK_SECONDS)
        effective_gain = HEATER_GAIN_C if heater_ok else 0.0
        temperature_delta = (
            -COOLING_RATE_C
            + effective_gain * heater_output_pct / 100.0
            + self.rng.uniform(-0.05, 0.05)
        )
        self.temperature_c = max(-10.0, self.temperature_c + temperature_delta)
        self.humidity_pct += (
            (48.0 - self.humidity_pct) * 0.08 + self.rng.uniform(-0.25, 0.25)
        )
        self.humidity_pct = max(25.0, min(70.0, self.humidity_pct))

        fault = self.temperature_c < TEMP_MIN_FAULT_C
        self.machine_state = self._next_state()
        if self.machine_state == "Productive" and not fault:
            if self.rng.random() < 0.6:
                if self.rng.random() < 0.03:
                    self.reject_count += 1
                else:
                    self.parts_produced += 1

        state_name = "Fault" if fault else self.machine_state
        return {
            "parts_produced": self.parts_produced,
            "reject_count": self.reject_count,
            "machine_state": STATE_CODES[state_name],
            "finish_temp_c": round(self.temperature_c, 2),
            "temp_setpoint_c": TEMP_SETPOINT_C,
            "humidity_pct": round(self.humidity_pct, 2),
            "heater_output_pct": round(heater_output_pct, 2),
            "heater_ok": int(heater_ok),
            "fault": int(fault),
            "operating_state": state_name,
        }


def _escape_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def line_protocol(fields: Dict[str, FieldValue]) -> str:
    encoded_fields = []
    for key, value in fields.items():
        if isinstance(value, str):
            encoded = f'"{_escape_string(value)}"'
        elif isinstance(value, bool):
            encoded = f"{int(value)}i"
        elif isinstance(value, int):
            encoded = f"{value}i"
        else:
            encoded = f"{value:.3f}"
        encoded_fields.append(f"{key}={encoded}")
    return (
        f"table_e10,line={LINE},source={SOURCE} "
        + ",".join(encoded_fields)
    )


def write_point(fields: Dict[str, FieldValue]) -> None:
    query = urllib.parse.urlencode({
        "org": INFLUX_ORG,
        "bucket": INFLUX_BUCKET,
        "precision": "s",
    })
    request = urllib.request.Request(
        f"{INFLUX_URL}/api/v2/write?{query}",
        data=line_protocol(fields).encode("utf-8"),
        headers={
            "Authorization": f"Token {INFLUX_TOKEN}",
            "Content-Type": "text/plain; charset=utf-8",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5):
        pass


def main() -> None:
    simulator = TableE10Simulator()
    print(
        f"Table E10 telemetry -> {INFLUX_URL} "
        f"(org={INFLUX_ORG}, bucket={INFLUX_BUCKET})",
        flush=True,
    )
    try:
        while True:
            fields = simulator.tick()
            try:
                write_point(fields)
                print(
                    f"tables={fields['parts_produced']} "
                    f"rejects={fields['reject_count']} "
                    f"finish={fields['finish_temp_c']} C "
                    f"state={fields['operating_state']}",
                    flush=True,
                )
            except urllib.error.URLError as exc:
                print(f"InfluxDB write failed: {exc}", flush=True)
            time.sleep(TICK_SECONDS)
    except KeyboardInterrupt:
        print("Table E10 telemetry stopped.", flush=True)


if __name__ == "__main__":
    main()
