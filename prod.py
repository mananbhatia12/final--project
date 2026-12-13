"""Wooden table production-line backend."""

from __future__ import annotations

import random
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Deque, Dict, List, Optional


class Quality(Enum):
    OK = auto()
    DEFECTIVE = auto()


@dataclass
class Component:
    name: str
    serial: int
    quality: Quality = Quality.OK
    variant: str = ""
    machine: str = ""
    timestamp: float = field(default_factory=time.time)


@dataclass
class WoodenTable:
    serial: int
    tabletop: Optional[Component] = None
    legs: Optional[Component] = None
    apron: Optional[Component] = None
    screws: Optional[Component] = None
    quality: Quality = Quality.OK
    finish_ok: bool = False
    packaged: bool = False
    defect_reasons: List[str] = field(default_factory=list)
    order_number: int = 0
    order_name: str = ""
    timestamp: float = field(default_factory=time.time)

    def is_complete(self) -> bool:
        return all((self.tabletop, self.legs, self.apron, self.screws))


class Station(ABC):
    def __init__(self, name: str, defect_rate: float = 0.0):
        self.name = name
        self.defect_rate = defect_rate
        self.processed = 0
        self.rejected = 0

    @abstractmethod
    def process(self, item):
        raise NotImplementedError

    def _maybe_defect(self) -> Quality:
        return Quality.DEFECTIVE if random.random() < self.defect_rate else Quality.OK

    def log(self, message: str) -> None:
        print(f"[{self.name:<20}] {message}")


class ComponentMaker(Station):
    def __init__(
        self,
        component_name: str,
        defect_rate: float = 0.05,
        variant: str = "",
        machine_id: str = "",
    ):
        super().__init__(f"Make {component_name}", defect_rate)
        self.component_name = component_name
        self.variant = variant
        self.machine_id = machine_id or f"MKR-{component_name.upper()}-1"
        self._counter = 0

    def process(self, _ignored=None) -> Component:
        self._counter += 1
        self.processed += 1
        part = Component(
            name=self.component_name,
            serial=self._counter,
            quality=self._maybe_defect(),
            variant=self.variant,
            machine=self.machine_id,
            timestamp=time.time(),
        )
        self.log(f"produced {part.name}#{part.serial} -> {part.quality.name}")
        return part


class QualityControl(Station):
    def process(self, item: Component) -> Optional[Component]:
        self.processed += 1
        if item.quality is Quality.DEFECTIVE:
            self.rejected += 1
            self.log(f"REJECT {item.name}#{item.serial}: defective component")
            return None
        self.log(f"pass {item.name}#{item.serial}")
        return item


class AssemblyStation(Station):
    def __init__(self, defect_rate: float = 0.03):
        super().__init__("Table Assembly", defect_rate)
        self._counter = 0

    def process(
        self,
        parts: Dict[str, Component],
        order_number: int = 0,
        order_name: str = "",
    ) -> WoodenTable:
        self._counter += 1
        self.processed += 1
        table = WoodenTable(
            serial=self._counter,
            tabletop=parts["tabletop"],
            legs=parts["legs"],
            apron=parts["apron"],
            screws=parts["screws"],
            quality=self._maybe_defect(),
            order_number=order_number,
            order_name=order_name,
            timestamp=time.time(),
        )
        if table.quality is Quality.DEFECTIVE:
            table.defect_reasons.append("Assembly joint failure")
        self.log(f"assembled Table#{table.serial} -> {table.quality.name}")
        return table


class FinishingStation(Station):
    def __init__(self, defect_rate: float = 0.04):
        super().__init__("Wood Finishing", defect_rate)

    def process(self, table: WoodenTable) -> WoodenTable:
        self.processed += 1
        table.finish_ok = random.random() >= self.defect_rate
        if not table.finish_ok:
            table.quality = Quality.DEFECTIVE
            table.defect_reasons.append("Surface finish defect")
        self.log(f"finished Table#{table.serial}")
        return table


class FinalInspection(Station):
    def process(self, table: WoodenTable) -> Optional[WoodenTable]:
        self.processed += 1
        reasons: List[str] = list(table.defect_reasons)
        if not table.is_complete():
            reasons.append("Missing component")
        if table.quality is Quality.DEFECTIVE:
            table.defect_reasons = reasons or ["Final inspection failure"]
            self.rejected += 1
            self.log(f"REJECT Table#{table.serial}: {'; '.join(table.defect_reasons)}")
            return None
        if not table.finish_ok:
            reasons.append("Finish not approved")
            table.defect_reasons = reasons
            self.rejected += 1
            self.log(f"REJECT Table#{table.serial}: Finish not approved")
            return None
        self.log(f"pass Table#{table.serial}")
        return table


class Packaging(Station):
    def process(self, table: WoodenTable) -> WoodenTable:
        self.processed += 1
        table.packaged = True
        self.log(f"packaged Table#{table.serial}")
        return table


class ProductionLine:
    COMPONENT_NAMES = ("tabletop", "legs", "apron", "screws")

    def __init__(
        self,
        order_number: int = 0,
        order_name: str = "",
        part_variants: Optional[Dict[str, str]] = None,
        defect_multipliers: Optional[Dict[str, float]] = None,
    ):
        self.order_number = order_number
        self.order_name = order_name or "Standard Table"
        part_variants = part_variants or {}
        defect_multipliers = defect_multipliers or {}
        self.makers = {
            name: ComponentMaker(
                name,
                defect_rate=0.05 * defect_multipliers.get(name, 1.0),
                variant=part_variants.get(name, ""),
                machine_id=f"MKR-{name.upper()}-{order_number or 1}",
            )
            for name in self.COMPONENT_NAMES
        }
        self.qcs = {name: QualityControl(f"QC {name}") for name in self.COMPONENT_NAMES}
        self.bins: Dict[str, Deque[Component]] = {
            name: deque() for name in self.COMPONENT_NAMES
        }
        self.assembly = AssemblyStation()
        self.finishing = FinishingStation()
        self.final_qc = FinalInspection("Final QC")
        self.packaging = Packaging("Packaging")
        self.shipped: List[WoodenTable] = []

    def _refill_bins(self) -> None:
        for name in self.COMPONENT_NAMES:
            while not self.bins[name]:
                raw = self.makers[name].process()
                inspected = self.qcs[name].process(raw)
                if inspected is not None:
                    self.bins[name].append(inspected)

    def _assemble_one(self) -> Optional[WoodenTable]:
        parts = {name: self.bins[name].popleft() for name in self.COMPONENT_NAMES}
        table = self.assembly.process(parts, self.order_number, self.order_name)
        table = self.finishing.process(table)
        table = self.final_qc.process(table)
        if table is None:
            return None
        return self.packaging.process(table)

    def run(self, target: int) -> None:
        print(f"\n=== Starting wooden-table production: target = {target} ===\n")
        while len(self.shipped) < target:
            self._refill_bins()
            table = self._assemble_one()
            if table is not None:
                self.shipped.append(table)
        self._report()

    def _report(self) -> None:
        print("\n=== Production report ===")
        stations: List[Station] = [
            *self.makers.values(),
            *self.qcs.values(),
            self.assembly,
            self.finishing,
            self.final_qc,
            self.packaging,
        ]
        for station in stations:
            print(f"{station.name:<20} processed={station.processed:<4} rejected={station.rejected}")
        print(f"\nShipped tables: {len(self.shipped)}")


if __name__ == "__main__":
    random.seed(42)
    ProductionLine().run(target=5)
