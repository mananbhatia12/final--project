"""Optional InfluxDB line-protocol writer."""

from __future__ import annotations

import os
from typing import Optional

import requests


class InfluxWriter:
    def __init__(self) -> None:
        self.url = os.getenv("INFLUX_URL", "http://localhost:8086")
        self.org = os.getenv("INFLUX_ORG", "srh")
        self.bucket = os.getenv("INFLUX_BUCKET", "wooden_tables")
        self.token = os.getenv("INFLUX_TOKEN", "srh-ap-token")

    def write(self, measurement: str, fields: dict, tags: Optional[dict] = None) -> bool:
        tag_text = ""
        if tags:
            tag_text = "," + ",".join(f"{k}={v}" for k, v in tags.items())
        field_text = ",".join(
            f"{key}={value}i" if isinstance(value, int) else f"{key}={value}"
            for key, value in fields.items()
        )
        response = requests.post(
            f"{self.url}/api/v2/write",
            params={"org": self.org, "bucket": self.bucket, "precision": "s"},
            headers={"Authorization": f"Token {self.token}", "Content-Type": "text/plain"},
            data=f"{measurement}{tag_text} {field_text}",
            timeout=1.0,
        )
        return response.ok
