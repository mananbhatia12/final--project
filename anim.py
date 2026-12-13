"""Render the wooden-table simulation as a GIF."""

import random
from typing import Dict, List, Optional

import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation, PillowWriter
from matplotlib.patches import Circle, FancyBboxPatch

COLORS = {
    "tabletop": "#d35400", "legs": "#27ae60",
    "apron": "#8e44ad", "screws": "#7f8c8d", "table": "#f1c40f",
}
COMPONENTS = ("tabletop", "legs", "apron", "screws")
LANE_Y = {"tabletop": 8, "legs": 6, "apron": 4, "screws": 2}


class SimulationState:
    def __init__(self, seed: Optional[int] = None):
        self._random = random.Random(seed)
        self.items: List[dict] = []
        self.bins: Dict[str, int] = {name: 0 for name in COMPONENTS}
        self.counters = {"made": 0, "rejected": 0, "shipped": 0}
        self.frame = 0

    def tick(self) -> None:
        """Advance the manufacturing simulation by one animation frame."""
        frame = self.frame
        if frame % 20 == 0:
            name = COMPONENTS[(frame // 20) % len(COMPONENTS)]
            self.items.append({
                "name": name,
                "kind": "component",
                "x": 1.5,
                "y": LANE_Y[name],
                "stage": "qc",
                "defective": self._random.random() < 0.05,
            })
            self.counters["made"] += 1

        to_remove = []
        for item in self.items:
            if item["kind"] != "component":
                continue
            if item["stage"] == "qc":
                item["x"] += 0.13
                if item["x"] >= 3.5:
                    item["stage"] = "fall" if item["defective"] else "bin"
            elif item["stage"] == "bin":
                item["x"] += 0.13
                if item["x"] >= 5.5:
                    self.bins[item["name"]] += 1
                    to_remove.append(item)
            elif item["stage"] == "fall":
                item["y"] -= 0.18
                if item["y"] < -0.5:
                    self.counters["rejected"] += 1
                    to_remove.append(item)

        for item in to_remove:
            self.items.remove(item)

        if frame % 35 == 0 and all(self.bins[name] > 0 for name in COMPONENTS):
            for name in COMPONENTS:
                self.bins[name] -= 1
            self.items.append({
                "name": "table", "kind": "table", "x": 8.0, "y": 5,
                "stage": "run",
            })

        for item in self.items:
            if item["kind"] == "table" and item["stage"] == "run":
                item["x"] += 0.09
                if item["x"] >= 14:
                    if self._random.random() < 0.05:
                        self.counters["rejected"] += 1
                    else:
                        self.counters["shipped"] += 1
                    item["stage"] = "done"

        self.items[:] = [item for item in self.items if item["stage"] != "done"]
        self.frame += 1

    def snapshot(self) -> dict:
        """Return a detached view so the renderer cannot mutate simulation state."""
        return {
            "frame": self.frame,
            "items": [item.copy() for item in self.items],
            "bins": self.bins.copy(),
            "counters": self.counters.copy(),
        }

fig, ax = plt.subplots(figsize=(12, 5.5), dpi=80)
ax.set_xlim(0, 15.5)
ax.set_ylim(-1, 10)
ax.set_aspect("equal")
ax.axis("off")
fig.patch.set_facecolor("#f7f9fc")
ax.text(7.75, 9.5, "Wooden Table Production Line",
        ha="center", fontsize=18, weight="bold", color="#222")


def station(x, y, w, h, label, color):
    box = FancyBboxPatch((x-w/2, y-h/2), w, h,
                         boxstyle="round,pad=0.04",
                         facecolor=color, edgecolor="#333", linewidth=1.2)
    ax.add_patch(box)
    ax.text(x, y, label, ha="center", va="center",
            fontsize=8.5, weight="bold")


for name, y in LANE_Y.items():
    station(1.5, y, 1.4, 0.9, f"Make\n{name}", "#fff3cd")
    station(3.5, y, 1.0, 0.9, "QC", "#cce5ff")
    station(5.5, y, 1.0, 0.9, "Bin", "#fffacd")
    ax.plot([2.2, 3.0], [y, y], color="#bbb")
    ax.plot([4.0, 5.0], [y, y], color="#bbb")
    ax.plot([6.0, 8.0], [y, 5], color="#bbb")

for x, label, color in [
    (8.0, "Assembly", "#ffe4e1"), (10.0, "Finish", "#d4edda"),
    (12.0, "Final QC", "#cce5ff"), (14.0, "Shipped", "#e8f5e9"),
]:
    station(x, 5, 1.5 if x in (8, 14) else 1.2, 1.0, label, color)

for x1, x2 in [(8.75, 9.4), (10.6, 11.4), (12.6, 13.25)]:
    ax.plot([x1, x2], [5, 5], color="#bbb")

counter_text = ax.text(7.75, -0.55, "", ha="center", fontsize=11, weight="bold")
frame_artists = []
simulation = SimulationState(seed=42)


def update(frame):
    for artist in frame_artists:
        artist.remove()
    frame_artists.clear()
    simulation.tick()
    snapshot = simulation.snapshot()
    for item in snapshot["items"]:
        dot = Circle((item["x"], item["y"]), 0.18,
                     facecolor=COLORS[item["name"]], edgecolor="#222", zorder=5)
        ax.add_patch(dot)
        frame_artists.append(dot)

    counter_text.set_text(
        f"Made: {snapshot['counters']['made']}    "
        f"Rejected: {snapshot['counters']['rejected']}    "
        f"Shipped: {snapshot['counters']['shipped']}"
    )
    return [counter_text] + frame_artists


animation = FuncAnimation(fig, update, frames=260, interval=50, blit=False)

if __name__ == "__main__":
    animation.save("wooden_table_production_line.gif", writer=PillowWriter(fps=20))
    print("Saved wooden_table_production_line.gif")
