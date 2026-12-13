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
from typing import Optional

import requests

sys.path.insert(0, os.path.dirname(__file__))
from prod import ProductionLine

BG, PANEL, HEADER = "#f3f6fa", "#ffffff", "#142033"
ACCENT, GREEN, RED, AMBER = "#087f8c", "#17865b", "#c83e58", "#a96a12"
FG, FG_DIM = "#182538", "#69788b"
BORDER = "#e1e7ef"
COMP_COLORS = {
    "tabletop": "#d88450", "legs": "#55a77d",
    "apron": "#9a7abd", "screws": "#8a98a8", "table": "#ddb34a",
}
STEP_DELAY = 0.35


class InfluxWriter:
    def __init__(self) -> None:
        self.url = os.getenv("INFLUX_URL", "http://localhost:8086")
        self.org = os.getenv("INFLUX_ORG", "table-e10")
        self.bucket = os.getenv("INFLUX_BUCKET", "tables")
        self.token = os.getenv("INFLUX_TOKEN", "table-e10-local-token")

    def write(self, measurement: str, fields: dict,
              tags: Optional[dict] = None) -> bool:
        tag_text = ""
        if tags:
            tag_text = "," + ",".join(f"{key}={value}" for key, value in tags.items())
        field_text = ",".join(
            f"{key}={value}i" if isinstance(value, int) else f"{key}={value}"
            for key, value in fields.items()
        )
        response = requests.post(
            f"{self.url}/api/v2/write",
            params={"org": self.org, "bucket": self.bucket, "precision": "s"},
            headers={
                "Authorization": f"Token {self.token}",
                "Content-Type": "text/plain",
            },
            data=f"{measurement}{tag_text} {field_text}",
            timeout=1.0,
        )
        return response.ok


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
            connected = self.influx.write(
                "table_e10",
                {"parts_produced": assembled, "reject_count": rejected, "machine_state": state},
                tags={"line": "table-line-01", "source": "hmi"},
            )
            self.q.put({
                "type": "telemetry",
                "connected": connected,
                "message": "Connected" if connected else "Write rejected",
            })
        except requests.RequestException as exc:
            self.q.put({
                "type": "telemetry",
                "connected": False,
                "message": f"Offline: {exc.__class__.__name__}",
            })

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
            self.write_telemetry()
            return None
        self.stage("packaging", "table")
        result = self.packaging.process(result)
        self.shipped.append(result)
        self.q.put({"type": "assembled", "serial": result.serial})
        self.stage("shipped", "table")
        self.write_telemetry()
        return result

    def run_until_stopped(self) -> None:
        self.q.put({"type": "status", "msg": "RUNNING  ·  Production active"})
        while not self.stop.is_set():
            self._refill_bins()
            if self.stop.is_set():
                break
            self._assemble_one()
        self.write_telemetry()
        self.q.put({
            "type": "status",
            "msg": f"STOPPED  ·  {len(self.shipped)} tables shipped",
        })
        self.q.put({"type": "stopped"})


class HMI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Wooden Table Production Line - HMI")
        self.configure(bg=BG)
        self.geometry("1000x700")
        self.minsize(860, 560)
        self.resizable(True, True)
        self.event_queue: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.assembled = 0
        self.rejected = 0
        self.started_at = None
        self.active_stage = None
        self.stage_items = {}
        self.build_ui()
        self.poll()

    def build_ui(self) -> None:
        viewport_host = tk.Frame(self, bg=BG)
        viewport_host.pack(fill="both", expand=True)
        self.viewport = tk.Canvas(
            viewport_host, bg=BG, highlightthickness=0, borderwidth=0,
        )
        self.main_scrollbar = ttk.Scrollbar(
            viewport_host, orient="vertical", command=self.viewport.yview,
        )
        self.viewport.configure(yscrollcommand=self.main_scrollbar.set)
        self.main_scrollbar.pack(side="right", fill="y")
        self.viewport.pack(side="left", fill="both", expand=True)

        self.content = tk.Frame(self.viewport, bg=BG)
        self.content_window = self.viewport.create_window(
            (0, 0), window=self.content, anchor="nw",
        )
        self.content.bind("<Configure>", self._update_scroll_region)
        self.viewport.bind(
            "<Configure>",
            lambda event: self.viewport.itemconfigure(
                self.content_window, width=event.width,
            ),
        )
        self.bind_all("<MouseWheel>", self._on_mousewheel)

        header = tk.Frame(self.content, bg=HEADER, padx=28, pady=18)
        header.pack(fill="x")
        brand = tk.Frame(header, bg=HEADER)
        brand.pack(side="left", fill="x", expand=True)
        tk.Label(
            brand, text="WOODEN TABLE LINE", bg=HEADER, fg="#ffffff",
            font=("Segoe UI", 18, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand, text="MANUFACTURING EXECUTION  /  LINE 01", bg=HEADER,
            fg="#aab8ca", font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=(3, 0))
        tk.Label(
            header, text="SIMULATION", bg="#20334b", fg="#69d0c3",
            font=("Segoe UI", 9, "bold"), padx=12, pady=7,
        ).pack(side="right", anchor="center")

        self.build_mes_strip()

        mid = tk.Frame(self.content, bg=BG, padx=24, pady=12)
        mid.pack(fill="x")
        self.assembled_var = tk.StringVar(value="0")
        self.rejected_var = tk.StringVar(value="0")
        self.rate_var = tk.StringVar(value="0.0")
        self.counter_tile("GOOD TABLES", self.assembled_var, GREEN, mid, 0)
        self.counter_tile("REJECTED", self.rejected_var, RED, mid, 1)
        self.counter_tile("TABLES / MIN", self.rate_var, ACCENT, mid, 2)

        controls = tk.Frame(mid, bg=BG)
        controls.grid(row=0, column=3, padx=(14, 0), sticky="nsew")
        tk.Label(
            controls, text="MACHINE CONTROL", bg=BG, fg=FG_DIM,
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", pady=(0, 7))
        button_row = tk.Frame(controls, bg=BG)
        button_row.pack(anchor="w")
        button_style = {
            "font": ("Segoe UI", 9, "bold"),
            "relief": "flat",
            "bd": 0,
            "padx": 13,
            "pady": 10,
            "cursor": "hand2",
        }
        self.start_button = tk.Button(
            button_row, text="START", bg=GREEN, fg="#ffffff",
            activebackground="#116c48", activeforeground="#ffffff",
            command=self.start, **button_style,
        )
        self.start_button.pack(side="left", padx=(0, 6))
        self.stop_button = tk.Button(
            button_row, text="STOP", bg="#fbecef", fg=RED,
            activebackground="#f2d5dc", activeforeground=RED,
            state="disabled", command=self.stop, **button_style,
        )
        self.stop_button.pack(side="left", padx=6)
        self.reset_button = tk.Button(
            button_row, text="RESET", bg=PANEL, fg=FG,
            activebackground="#edf1f6", activeforeground=FG,
            command=self.reset, **button_style,
        )
        self.reset_button.pack(side="left", padx=(6, 0))

        status_panel = tk.Frame(
            self.content, bg=PANEL, padx=16, pady=10,
            highlightbackground=BORDER, highlightthickness=1,
        )
        status_panel.pack(fill="x", padx=28, pady=(0, 12))
        self.status_var = tk.StringVar(value="IDLE  ·  Ready to start")
        self.status_label = tk.Label(
            status_panel, textvariable=self.status_var, bg=PANEL, fg=AMBER,
            font=("Segoe UI", 10, "bold"),
        )
        self.status_label.pack(side="left")
        telemetry = tk.Frame(status_panel, bg=PANEL)
        telemetry.pack(side="right")
        tk.Label(
            telemetry, text="INFLUXDB", bg=PANEL, fg=FG_DIM,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left", padx=(0, 8))
        self.telemetry_var = tk.StringVar(value="Waiting for first write")
        self.telemetry_label = tk.Label(
            telemetry, textvariable=self.telemetry_var, bg=PANEL, fg=FG_DIM,
            font=("Segoe UI", 9, "bold"),
        )
        self.telemetry_label.pack(side="left")

        pipe = tk.Frame(
            self.content, bg=PANEL, padx=16, pady=12,
            highlightbackground=BORDER, highlightthickness=1,
        )
        pipe.pack(fill="x", padx=28, pady=(0, 12))
        tk.Label(
            pipe, text="Production pipeline", bg=PANEL, fg=FG,
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", padx=4)
        tk.Label(
            pipe, text="Live station activity", bg=PANEL, fg=FG_DIM,
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=4, pady=(2, 4))
        self.build_pipeline(pipe)

        log = tk.Frame(
            self.content, bg=PANEL, padx=16, pady=12,
            highlightbackground=BORDER, highlightthickness=1,
        )
        log.pack(fill="both", expand=True, padx=28, pady=(0, 18))
        tk.Label(
            log, text="Quality events", bg=PANEL, fg=FG,
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", pady=(0, 2))
        tk.Label(
            log, text="Rejected components and tables with inspection reason",
            bg=PANEL, fg=FG_DIM, font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 9))
        style = ttk.Style(self)
        style.theme_use("default")
        style.configure(
            "HMI.Treeview", background=PANEL, foreground=FG,
            fieldbackground=PANEL, rowheight=30, font=("Segoe UI", 9),
            borderwidth=0,
        )
        style.configure(
            "HMI.Treeview.Heading", background="#eef2f7", foreground=FG_DIM,
            font=("Segoe UI", 8, "bold"), relief="flat",
        )
        style.map(
            "HMI.Treeview", background=[("selected", "#dcefed")],
            foreground=[("selected", FG)],
        )
        cols = ("Item", "Station", "Reason")
        wrap = tk.Frame(log, bg=PANEL)
        wrap.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings",
                                 style="HMI.Treeview", height=6)
        for col, width in zip(cols, (220, 220, 480)):
            self.tree.heading(col, text=col)
            self.tree.column(col, width=width)
        scrollbar = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def build_mes_strip(self) -> None:
        strip = tk.Frame(self.content, bg=BG, padx=25, pady=14)
        strip.pack(fill="x")
        levels = (
            ("LEVEL 01", "FIELD I/O", "Simulated", AMBER),
            ("LEVEL 02", "HMI / SCADA", "Operator view", GREEN),
            ("LEVEL 03", "MES", "Execution + historian", ACCENT),
            ("LEVEL 04", "ERP", "Not connected", FG_DIM),
        )
        for level, title, status, color in levels:
            card = tk.Frame(
                strip, bg=PANEL, padx=12, pady=10,
                highlightbackground=BORDER, highlightthickness=1,
            )
            card.pack(side="left", fill="both", expand=True, padx=3)
            tk.Label(card, text=level, bg=PANEL, fg=FG_DIM,
                     font=("Segoe UI", 8, "bold")).pack(anchor="w")
            tk.Label(card, text=title, bg=PANEL, fg=FG,
                     font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(3, 0))
            tk.Label(card, text=status, bg=PANEL, fg=color,
                     font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 0))

    def _update_scroll_region(self, _event=None) -> None:
        self.viewport.configure(scrollregion=self.viewport.bbox("all"))

    def _on_mousewheel(self, event) -> str | None:
        pointer = self.winfo_containing(event.x_root, event.y_root)
        widget = pointer
        while widget is not None and widget is not self:
            if widget is self.tree:
                return None
            widget = getattr(widget, "master", None)
        if widget is not self:
            return None
        self.viewport.yview_scroll(int(-event.delta / 120), "units")
        return "break"

    def counter_tile(self, label, var, color, parent, col):
        tile = tk.Frame(
            parent, bg=PANEL, padx=18, pady=12,
            highlightbackground=BORDER, highlightthickness=1,
        )
        tile.grid(row=0, column=col, padx=8)
        tk.Label(tile, text=label, bg=PANEL, fg=FG_DIM,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w")
        tk.Label(tile, textvariable=var, bg=PANEL, fg=color,
                 font=("Segoe UI", 25, "bold")).pack(anchor="w", pady=(4, 0))

    def build_pipeline(self, parent) -> None:
        canvas = tk.Canvas(parent, bg=PANEL, width=720, height=190,
                           highlightthickness=0, borderwidth=0)
        canvas.pack(padx=4, pady=(8, 2), anchor="w")
        self.canvas = canvas
        lane_y = {"tabletop": 30, "legs": 72, "apron": 114, "screws": 156}
        x_make, x_qc, x_bin = 55, 145, 235
        shared = {"assembly": 345, "finishing": 435, "final_qc": 525, "packaging": 615}

        def box(x, y, label, key):
            rect = canvas.create_rectangle(x-28, y-13, x+28, y+13,
                                           fill="#f7f9fc", outline=BORDER, width=1.5)
            text = canvas.create_text(x, y, text=label, fill=FG_DIM,
                                      font=("Segoe UI", 7, "bold"))
            self.stage_items[key] = (rect, text)

        def arrow(x1, y1, x2, y2):
            canvas.create_line(x1, y1, x2, y2, fill="#b8c4d2", width=1.5,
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
        box(685, 93, "SHIP", "shipped")
        arrow(373, 93, 407, 93)
        arrow(463, 93, 497, 93)
        arrow(553, 93, 587, 93)
        arrow(643, 93, 657, 93)

    def highlight(self, stage, component):
        if self.active_stage in self.stage_items:
            rect, text = self.stage_items[self.active_stage]
            self.canvas.itemconfig(rect, fill="#f7f9fc", outline=BORDER)
            self.canvas.itemconfig(text, fill=FG_DIM)
        self.active_stage = stage
        if stage in self.stage_items:
            rect, text = self.stage_items[stage]
            color = COMP_COLORS.get(component, ACCENT)
            self.canvas.itemconfig(rect, fill=color, outline=color, width=2)
            self.canvas.itemconfig(text, fill="#ffffff")

    def reset_pipeline(self):
        for rect, text in self.stage_items.values():
            self.canvas.itemconfig(rect, fill="#f7f9fc", outline=BORDER, width=1.5)
            self.canvas.itemconfig(text, fill=FG_DIM)
        self.active_stage = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.assembled = self.rejected = 0
        self.assembled_var.set("0")
        self.rejected_var.set("0")
        self.rate_var.set("0.0")
        self.started_at = time.monotonic()
        self.telemetry_var.set("Connecting on first write")
        self.telemetry_label.config(fg=FG_DIM)
        self.tree.delete(*self.tree.get_children())
        self.status_var.set("STARTING  ·  Preparing line")
        self.status_label.config(fg=GREEN)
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
        self.status_var.set("STOPPING  ·  Completing current stage")
        self.status_label.config(fg=AMBER)
        self.stop_button.config(state="disabled")

    def reset(self):
        self.stop_event.set()
        self.assembled = self.rejected = 0
        self.assembled_var.set("0")
        self.rejected_var.set("0")
        self.rate_var.set("0.0")
        self.started_at = None
        self.telemetry_var.set("Waiting for first write")
        self.telemetry_label.config(fg=FG_DIM)
        self.tree.delete(*self.tree.get_children())
        self.status_var.set("IDLE  ·  Ready to start")
        self.status_label.config(fg=AMBER)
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
                    if self.started_at is not None:
                        elapsed_minutes = max((time.monotonic() - self.started_at) / 60, 1 / 60)
                        self.rate_var.set(f"{self.assembled / elapsed_minutes:.1f}")
                elif kind == "rejected":
                    self.rejected += 1
                    self.rejected_var.set(str(self.rejected))
                    self.tree.insert("", "end", values=(event["item"], event["station"], event["reason"]))
                    self.tree.yview_moveto(1)
                elif kind == "stage":
                    self.highlight(event["stage"], event["component"])
                elif kind == "status":
                    self.status_var.set(event["msg"])
                    self.status_label.config(
                        fg=GREEN if event["msg"].startswith("RUNNING") else AMBER
                    )
                elif kind == "telemetry":
                    self.telemetry_var.set(event["message"])
                    self.telemetry_label.config(
                        fg=GREEN if event["connected"] else RED
                    )
                elif kind == "stopped":
                    self.reset_pipeline()
                    self.start_button.config(state="normal")
        except queue.Empty:
            pass
        self.after(50, self.poll)


if __name__ == "__main__":
    HMI().mainloop()
