"""Tkinter HMI for the wooden-table production line."""

from __future__ import annotations

import os
import queue
import random
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

sys.path.insert(0, os.path.dirname(__file__))
from prod import ProductionLine
from telemetry import InfluxWriter

BG, PANEL, HEADER = "#1a2332", "#243044", "#0d1b2a"
ACCENT, GREEN, RED, AMBER = "#00b4d8", "#2dc653", "#e63946", "#f4a261"
FG, FG_DIM = "#e0e8f0", "#7a8fa8"
COMP_COLORS = {
    "tabletop": "#d35400", "legs": "#27ae60",
    "apron": "#8e44ad", "screws": "#7f8c8d", "table": "#f1c40f",
}
STEP_DELAY = 0.35


class InstrumentedLine(ProductionLine):
    def __init__(self, event_queue: queue.Queue, stop_event: threading.Event):
        super().__init__()
        self.q = event_queue
        self.stop = stop_event
        self.influx = InfluxWriter()

    def stage(self, key: str, component: str) -> None:
        if not self.stop.is_set():
            self.q.put({"type": "stage", "stage": key, "component": component})
            time.sleep(STEP_DELAY)

    def write_telemetry(self) -> None:
        try:
            assembled = len(self.shipped)
            rejected = sum(
                station.rejected for station in (
                    *self.qcs.values(), self.assembly, self.finishing, self.final_qc
                )
            )
            state = 0 if self.stop.is_set() else 1
            self.influx.write(
                "production",
                {"parts_produced": assembled, "reject_count": rejected, "machine_state": state},
            )
        except Exception:
            pass

    def _refill_bins(self) -> None:
        for name in self.COMPONENT_NAMES:
            while not self.bins[name] and not self.stop.is_set():
                self.stage(f"make_{name}", name)
                raw = self.makers[name].process()
                self.stage(f"qc_{name}", name)
                inspected = self.qcs[name].process(raw)
                if inspected is None:
                    self.q.put({
                        "type": "rejected", "item": f"{name.title()} #{raw.serial}",
                        "station": f"QC - {name}", "reason": "Defective component",
                    })
                else:
                    self.stage(f"bin_{name}", name)
                    self.bins[name].append(inspected)
        self.write_telemetry()

    def _assemble_one(self):
        if self.stop.is_set():
            return None
        self.stage("assembly", "table")
        parts = {name: self.bins[name].popleft() for name in self.COMPONENT_NAMES}
        table = self.assembly.process(parts)
        self.stage("finishing", "table")
        table = self.finishing.process(table)
        self.stage("final_qc", "table")
        result = self.final_qc.process(table)
        if result is None:
            reasons = "; ".join(table.defect_reasons) or "Failed final inspection"
            self.q.put({
                "type": "rejected", "item": f"Table #{table.serial}",
                "station": "Final QC", "reason": reasons,
            })
            return None
        self.stage("packaging", "table")
        result = self.packaging.process(result)
        self.q.put({"type": "assembled", "serial": result.serial})
        self.stage("shipped", "table")
        self.write_telemetry()
        return result

    def run_until_stopped(self) -> None:
        self.q.put({"type": "status", "msg": "● Running"})
        while not self.stop.is_set():
            self._refill_bins()
            if self.stop.is_set():
                break
            table = self._assemble_one()
            if table is not None:
                self.shipped.append(table)
        self.q.put({"type": "status", "msg": f"■ Stopped - {len(self.shipped)} tables shipped"})
        self.q.put({"type": "stopped"})


class HMI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Wooden Table Production Line - HMI")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.event_queue: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.assembled = 0
        self.rejected = 0
        self.active_stage = None
        self.stage_items = {}
        self.build_ui()
        self.poll()

    def build_ui(self) -> None:
        header = tk.Frame(self, bg=HEADER, pady=10)
        header.pack(fill="x")
        tk.Label(header, text="WOODEN TABLE PRODUCTION LINE - HMI",
                 bg=HEADER, fg=ACCENT, font=("Courier New", 15, "bold")).pack()

        mid = tk.Frame(self, bg=BG, padx=20, pady=14)
        mid.pack(fill="x")
        self.assembled_var = tk.StringVar(value="0")
        self.rejected_var = tk.StringVar(value="0")
        self.counter_tile("Assembled Tables", self.assembled_var, GREEN, mid, 0)
        self.counter_tile("Total Rejects", self.rejected_var, RED, mid, 1)

        buttons = tk.Frame(mid, bg=BG)
        buttons.grid(row=0, column=2, padx=20)
        self.start_button = tk.Button(buttons, text="▶ START", bg=GREEN, fg="#000",
            font=("Courier New", 11, "bold"), width=12, command=self.start)
        self.start_button.pack(pady=3)
        self.stop_button = tk.Button(buttons, text="■ STOP", bg=RED, fg="#fff",
            font=("Courier New", 11, "bold"), width=12, state="disabled", command=self.stop)
        self.stop_button.pack(pady=3)
        self.reset_button = tk.Button(buttons, text="↺ RESET", bg=AMBER, fg="#000",
            font=("Courier New", 11, "bold"), width=12, command=self.reset)
        self.reset_button.pack(pady=3)

        self.status_var = tk.StringVar(value="■ Idle")
        tk.Label(self, textvariable=self.status_var, bg=BG, fg=AMBER,
                 font=("Courier New", 10)).pack(anchor="w", padx=22, pady=(0, 6))

        pipe = tk.Frame(self, bg=BG)
        pipe.pack(fill="x", padx=10)
        tk.Label(pipe, text="PRODUCTION PIPELINE", bg=BG, fg=FG_DIM,
                 font=("Courier New", 9, "bold")).pack(anchor="w", padx=10)
        self.build_pipeline(pipe)

        tk.Frame(self, bg=ACCENT, height=2).pack(fill="x")
        log = tk.Frame(self, bg=BG, padx=20, pady=10)
        log.pack(fill="both", expand=True)
        tk.Label(log, text="REJECTION LOG", bg=BG, fg=FG_DIM,
                 font=("Courier New", 9, "bold")).pack(anchor="w", pady=(0, 4))
        style = ttk.Style(self)
        style.theme_use("default")
        style.configure("HMI.Treeview", background=PANEL, foreground=FG,
                        fieldbackground=PANEL, rowheight=22, font=("Courier New", 9))
        style.configure("HMI.Treeview.Heading", background=HEADER, foreground=ACCENT,
                        font=("Courier New", 9, "bold"))
        cols = ("Item", "Station", "Reason")
        wrap = tk.Frame(log, bg=BG)
        wrap.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings",
                                 style="HMI.Treeview", height=8)
        for col, width in zip(cols, (170, 180, 280)):
            self.tree.heading(col, text=col)
            self.tree.column(col, width=width)
        scrollbar = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def counter_tile(self, label, var, color, parent, col):
        tile = tk.Frame(parent, bg=PANEL, padx=18, pady=10)
        tile.grid(row=0, column=col, padx=8)
        tk.Label(tile, text=label, bg=PANEL, fg=FG_DIM, font=("Courier New", 9)).pack()
        tk.Label(tile, textvariable=var, bg=PANEL, fg=color,
                 font=("Courier New", 28, "bold")).pack()

    def build_pipeline(self, parent) -> None:
        canvas = tk.Canvas(parent, bg=PANEL, width=680, height=190,
                           highlightthickness=0)
        canvas.pack(padx=10, pady=8)
        self.canvas = canvas
        lane_y = {"tabletop": 30, "legs": 72, "apron": 114, "screws": 156}
        x_make, x_qc, x_bin = 55, 145, 235
        shared = {"assembly": 345, "finishing": 435, "final_qc": 525, "packaging": 615}

        def box(x, y, label, key):
            rect = canvas.create_rectangle(x-28, y-13, x+28, y+13,
                                           fill=PANEL, outline=FG_DIM)
            text = canvas.create_text(x, y, text=label, fill=FG_DIM,
                                      font=("Courier New", 7, "bold"))
            self.stage_items[key] = (rect, text)

        def arrow(x1, y1, x2, y2):
            canvas.create_line(x1, y1, x2, y2, fill=FG_DIM, width=1,
                               arrow=tk.LAST, arrowshape=(5, 7, 3))

        abbreviations = {"tabletop": "TOP", "legs": "LEG", "apron": "APR", "screws": "SCR"}
        for name, y in lane_y.items():
            abbr = abbreviations[name]
            box(x_make, y, f"MAKE\n{abbr}", f"make_{name}")
            box(x_qc, y, f"QC\n{abbr}", f"qc_{name}")
            box(x_bin, y, f"BIN\n{abbr}", f"bin_{name}")
            arrow(x_make+28, y, x_qc-28, y)
            arrow(x_qc+28, y, x_bin-28, y)
            arrow(x_bin+28, y, shared["assembly"]-28, 93)

        box(shared["assembly"], 93, "ASSM", "assembly")
        box(shared["finishing"], 93, "FINISH", "finishing")
        box(shared["final_qc"], 93, "FINAL\nQC", "final_qc")
        box(shared["packaging"], 93, "PACK", "packaging")
        box(665, 93, "SHIP", "shipped")
        arrow(373, 93, 407, 93)
        arrow(463, 93, 497, 93)
        arrow(553, 93, 587, 93)
        arrow(643, 93, 637, 93)

    def highlight(self, stage, component):
        if self.active_stage in self.stage_items:
            rect, text = self.stage_items[self.active_stage]
            self.canvas.itemconfig(rect, fill=PANEL, outline=FG_DIM)
            self.canvas.itemconfig(text, fill=FG_DIM)
        self.active_stage = stage
        if stage in self.stage_items:
            rect, text = self.stage_items[stage]
            color = COMP_COLORS.get(component, ACCENT)
            self.canvas.itemconfig(rect, fill=color, outline=color)
            self.canvas.itemconfig(text, fill="#111")

    def reset_pipeline(self):
        for rect, text in self.stage_items.values():
            self.canvas.itemconfig(rect, fill=PANEL, outline=FG_DIM)
            self.canvas.itemconfig(text, fill=FG_DIM)
        self.active_stage = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.assembled = self.rejected = 0
        self.assembled_var.set("0")
        self.rejected_var.set("0")
        self.tree.delete(*self.tree.get_children())
        self.status_var.set("● Running")
        self.reset_pipeline()
        self.stop_event.clear()
        random.seed(42)
        line = InstrumentedLine(self.event_queue, self.stop_event)
        self.thread = threading.Thread(target=line.run_until_stopped, daemon=True)
        self.thread.start()
        self.start_button.config(state="disabled")
        self.stop_button.config(state="normal")

    def stop(self):
        self.stop_event.set()
        self.stop_button.config(state="disabled")

    def reset(self):
        self.stop_event.set()
        self.assembled = self.rejected = 0
        self.assembled_var.set("0")
        self.rejected_var.set("0")
        self.tree.delete(*self.tree.get_children())
        self.status_var.set("■ Idle")
        self.reset_pipeline()
        self.start_button.config(state="normal")
        self.stop_button.config(state="disabled")

    def poll(self):
        try:
            while True:
                event = self.event_queue.get_nowait()
                kind = event["type"]
                if kind == "assembled":
                    self.assembled += 1
                    self.assembled_var.set(str(self.assembled))
                elif kind == "rejected":
                    self.rejected += 1
                    self.rejected_var.set(str(self.rejected))
                    self.tree.insert("", "end", values=(event["item"], event["station"], event["reason"]))
                    self.tree.yview_moveto(1)
                elif kind == "stage":
                    self.highlight(event["stage"], event["component"])
                elif kind == "status":
                    self.status_var.set(event["msg"])
                elif kind == "stopped":
                    self.reset_pipeline()
                    self.start_button.config(state="normal")
        except queue.Empty:
            pass
        self.after(50, self.poll)


if __name__ == "__main__":
    HMI().mainloop()
