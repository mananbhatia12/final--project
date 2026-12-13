"""MES state, work-order metrics, rejection records, and table genealogy."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Dict, List

from prod import WoodenTable
from work_orders import WorkOrder


class LineStatus(Enum):
    IDLE = "Idle"
    RUNNING = "Running"
    DONE = "Done"
    STOPPED = "Stopped"


@dataclass
class LineData:
    order_number: int
    name: str
    target: int
    produced: int = 0
    rejected: int = 0
    table_rejected: int = 0
    status: LineStatus = LineStatus.IDLE
    parts: Dict[str, str] = field(default_factory=dict)

    def yield_pct(self) -> float:
        inspected_tables = self.produced + self.table_rejected
        return round(self.produced / inspected_tables * 100, 1) if inspected_tables else 0.0

    def target_met(self) -> bool:
        return self.target > 0 and self.produced >= self.target


@dataclass(frozen=True)
class Rejection:
    order_number: int
    order_name: str
    item: str
    station: str
    reason: str
    timestamp: float
    is_table: bool


class MES:
    """Thread-safe in-memory production execution record for this HMI session."""

    def __init__(self) -> None:
        self.lines: Dict[int, LineData] = {}
        self.genealogy: List[WoodenTable] = []
        self.rejections: List[Rejection] = []
        self._lock = threading.RLock()

    def configure(self, work_orders: List[WorkOrder]) -> None:
        with self._lock:
            for order in work_orders:
                data = self.lines.get(order.order_number)
                if data is None:
                    self.lines[order.order_number] = LineData(
                        order_number=order.order_number,
                        name=order.name,
                        target=order.quantity,
                        parts=dict(order.parts),
                    )
                else:
                    data.name = order.name
                    data.target = order.quantity
                    data.parts = dict(order.parts)

    def set_target(self, order_number: int, target: int) -> None:
        with self._lock:
            self.lines[order_number].target = target

    def set_status(self, order_number: int, status: LineStatus) -> None:
        with self._lock:
            self.lines[order_number].status = status

    def record_produced(self, order_number: int) -> bool:
        with self._lock:
            data = self.lines[order_number]
            data.produced += 1
            if data.target_met():
                data.status = LineStatus.DONE
                return True
            return False

    def record_rejected(
        self,
        order_number: int,
        item: str,
        station: str,
        reason: str,
        is_table: bool = False,
    ) -> None:
        with self._lock:
            data = self.lines[order_number]
            data.rejected += 1
            if is_table:
                data.table_rejected += 1
            self.rejections.append(Rejection(
                order_number=order_number,
                order_name=data.name,
                item=item,
                station=station,
                reason=reason,
                timestamp=time.time(),
                is_table=is_table,
            ))

    def record_genealogy(self, table: WoodenTable) -> None:
        with self._lock:
            self.genealogy.append(table)

    def data(self, order_number: int) -> LineData:
        with self._lock:
            data = self.lines[order_number]
            return replace(data, parts=dict(data.parts))

    def orders_snapshot(self) -> List[LineData]:
        with self._lock:
            return [
                replace(data, parts=dict(data.parts))
                for data in sorted(self.lines.values(), key=lambda row: row.order_number)
            ]

    def genealogy_snapshot(self) -> List[WoodenTable]:
        with self._lock:
            return list(self.genealogy)

    def rejections_snapshot(self) -> List[Rejection]:
        with self._lock:
            return list(self.rejections)

    def totals(self) -> dict:
        with self._lock:
            return {
                "produced": sum(data.produced for data in self.lines.values()),
                "rejected": sum(data.rejected for data in self.lines.values()),
                "table_rejected": sum(
                    data.table_rejected for data in self.lines.values()
                ),
                "component_rejected": sum(
                    data.rejected - data.table_rejected
                    for data in self.lines.values()
                ),
                "target": sum(data.target for data in self.lines.values()),
                "yield_pct": self._yield_pct(),
            }

    def _yield_pct(self) -> float:
        produced = sum(data.produced for data in self.lines.values())
        table_rejected = sum(data.table_rejected for data in self.lines.values())
        total = produced + table_rejected
        return round(produced / total * 100, 1) if total else 0.0
