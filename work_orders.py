"""Work-order recipes and table-component variants."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Dict, List


COMPONENT_NAMES = ("tabletop", "legs", "apron", "screws")

PART_CATALOG: Dict[str, Dict[str, float]] = {
    "tabletop": {
        "Pine tabletop": 1.0,
        "Oak tabletop": 0.7,
        "Walnut tabletop": 0.5,
    },
    "legs": {
        "Standard pine leg set": 1.0,
        "Reinforced oak leg set": 0.65,
        "Tapered hardwood leg set": 0.8,
    },
    "apron": {
        "Standard pine apron": 1.0,
        "Reinforced oak apron": 0.7,
        "Hardwood apron": 0.55,
    },
    "screws": {
        "Standard screw kit": 1.0,
        "Heavy-duty screw kit": 0.7,
        "Corrosion-resistant screw kit": 0.8,
    },
}

DEFAULT_PARTS = {
    "tabletop": "Pine tabletop",
    "legs": "Standard pine leg set",
    "apron": "Standard pine apron",
    "screws": "Standard screw kit",
}

PRESETS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "table_presets.json")
MAX_ORDERS = 6
LOGGER = logging.getLogger(__name__)

_BUILTIN_PRESETS: Dict[str, Dict[str, str]] = {
    "Standard Dining Table": dict(DEFAULT_PARTS),
    "Oak Workshop Table": {
        "tabletop": "Oak tabletop",
        "legs": "Reinforced oak leg set",
        "apron": "Reinforced oak apron",
        "screws": "Heavy-duty screw kit",
    },
    "Walnut Premium Table": {
        "tabletop": "Walnut tabletop",
        "legs": "Tapered hardwood leg set",
        "apron": "Hardwood apron",
        "screws": "Corrosion-resistant screw kit",
    },
}


@dataclass
class WorkOrder:
    order_number: int
    name: str
    quantity: int
    parts: Dict[str, str] = field(default_factory=lambda: dict(DEFAULT_PARTS))

    def part(self, component: str) -> str:
        return self.parts.get(component, DEFAULT_PARTS[component])

    def defect_multiplier(self, component: str) -> float:
        return PART_CATALOG[component].get(self.part(component), 1.0)

    def multipliers(self) -> Dict[str, float]:
        return {name: self.defect_multiplier(name) for name in COMPONENT_NAMES}

    def parts_summary(self) -> str:
        return "  |  ".join(
            f"{name.title()}: {self.part(name)}" for name in COMPONENT_NAMES
        )


def load_presets() -> Dict[str, Dict[str, str]]:
    presets = {name: dict(parts) for name, parts in _BUILTIN_PRESETS.items()}
    if not os.path.exists(PRESETS_FILE):
        return presets
    try:
        with open(PRESETS_FILE, "r", encoding="utf-8") as file:
            saved = json.load(file)
    except (OSError, json.JSONDecodeError) as exc:
        LOGGER.warning("Could not read saved table presets: %s", exc)
        return presets
    if not isinstance(saved, dict):
        LOGGER.warning("Ignoring table presets file with an invalid root value")
        return presets
    for name, parts in saved.items():
        if isinstance(name, str) and isinstance(parts, dict):
            if all(parts.get(comp) in PART_CATALOG[comp] for comp in COMPONENT_NAMES):
                presets[name] = {comp: parts[comp] for comp in COMPONENT_NAMES}
    return presets


def save_preset(name: str, parts: Dict[str, str]) -> None:
    name = name.strip()
    if not name:
        raise ValueError("Preset name cannot be empty")
    if not all(parts.get(comp) in PART_CATALOG[comp] for comp in COMPONENT_NAMES):
        raise ValueError("Preset contains an unknown table component variant")
    presets = load_presets()
    presets[name] = {comp: parts[comp] for comp in COMPONENT_NAMES}
    with open(PRESETS_FILE, "w", encoding="utf-8") as file:
        json.dump(presets, file, indent=2)


def default_work_orders() -> List[WorkOrder]:
    presets = load_presets()
    return [
        WorkOrder(1, "Standard Dining Table", 10,
                  dict(presets["Standard Dining Table"])),
        WorkOrder(2, "Oak Workshop Table", 10,
                  dict(presets["Oak Workshop Table"])),
    ]
