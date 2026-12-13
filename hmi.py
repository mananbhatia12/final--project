"""Tkinter HMI for the wooden-table production line."""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
from dataclasses import replace
from datetime import datetime
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Optional
from xml.sax.saxutils import escape

import requests
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)
from reportlab.platypus.doctemplate import LayoutError

sys.path.insert(0, os.path.dirname(__file__))
from mes import LineStatus, MES
from prod import ProductionLine, WoodenTable
from work_orders import (
    COMPONENT_NAMES, MAX_ORDERS, PART_CATALOG, WorkOrder,
    default_work_orders, load_presets, save_preset,
)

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
        self.org = os.getenv("INFLUX_ORG", "srh")
        self.bucket = os.getenv("INFLUX_BUCKET", "wooden_tables")
        self.token = os.getenv("INFLUX_TOKEN", "srh-ap-token")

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
    def __init__(
        self,
        work_order: WorkOrder,
        target: int,
        event_queue: queue.Queue,
        stop_event: threading.Event,
        mes: MES,
    ):
        super().__init__(
            order_number=work_order.order_number,
            order_name=work_order.name,
            part_variants=work_order.parts,
            defect_multipliers=work_order.multipliers(),
        )
        self.work_order = work_order
        self.target = target
        self.q = event_queue
        self.stop = stop_event
        self.mes = mes
        self.influx = InfluxWriter()

    def stage(self, key: str, component: str) -> None:
        if not self.stop.is_set():
            self.q.put({
                "type": "stage",
                "order_number": self.order_number,
                "stage": key,
                "component": component,
            })
            time.sleep(STEP_DELAY)

    def write_telemetry(self) -> None:
        try:
            totals = self.mes.totals()
            state = 0 if self.stop.is_set() else 1
            connected = self.influx.write(
                "production",
                {
                    "parts_produced": totals["produced"],
                    "reject_count": totals["rejected"],
                    "machine_state": state,
                },
                tags={"order": str(self.order_number)},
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
                    item = f"{name.title()} #{raw.serial}"
                    station = f"QC - {name}"
                    reason = "Defective component"
                    self.mes.record_rejected(
                        self.order_number, item, station, reason,
                    )
                    self.q.put({
                        "type": "rejected",
                        "order_number": self.order_number,
                        "order_name": self.work_order.name,
                        "item": item,
                        "station": station,
                        "reason": reason,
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
        table = self.assembly.process(
            parts, self.order_number, self.work_order.name,
        )
        self.stage("finishing", "table")
        table = self.finishing.process(table)
        self.stage("final_qc", "table")
        result = self.final_qc.process(table)
        if result is None:
            reasons = "; ".join(table.defect_reasons) or "Failed final inspection"
            item = f"Table #{table.serial}"
            self.mes.record_rejected(
                self.order_number, item, "Final QC", reasons, is_table=True,
            )
            self.q.put({
                "type": "rejected",
                "order_number": self.order_number,
                "order_name": self.work_order.name,
                "item": item,
                "station": "Final QC",
                "reason": reasons,
            })
            return None
        self.stage("packaging", "table")
        result = self.packaging.process(result)
        self.mes.record_genealogy(result)
        target_met = self.mes.record_produced(self.order_number)
        self.q.put({
            "type": "assembled",
            "order_number": self.order_number,
            "table": result,
        })
        self.stage("shipped", "table")
        self.write_telemetry()
        return result, target_met

    def run_until_done(self) -> None:
        self.mes.set_status(self.order_number, LineStatus.RUNNING)
        self.q.put({
            "type": "status",
            "order_number": self.order_number,
            "msg": "RUNNING  ·  Production active",
        })
        while not self.stop.is_set() and len(self.shipped) < self.target:
            self._refill_bins()
            if self.stop.is_set():
                break
            result = self._assemble_one()
            if result is not None:
                table, target_met = result
                self.shipped.append(table)
                if target_met:
                    break

        line_data = self.mes.data(self.order_number)
        final_status = (
            LineStatus.DONE if line_data.target_met() else LineStatus.STOPPED
        )
        self.mes.set_status(self.order_number, final_status)
        self.q.put({
            "type": "status",
            "order_number": self.order_number,
            "msg": f"{final_status.value.upper()}  ·  {line_data.produced}/{line_data.target} tables",
        })
        self.q.put({"type": "stopped", "order_number": self.order_number})


class OrderRow:
    def __init__(
        self,
        parent: tk.Widget,
        index: int,
        work_order: WorkOrder,
        preset_names: list[str],
        on_presets_changed,
    ):
        self.on_presets_changed = on_presets_changed
        self.frame = tk.Frame(parent, bg=PANEL, pady=4)
        self.frame.pack(fill="x", pady=2)
        tk.Label(
            self.frame, text=f"#{index}", bg=PANEL, fg=FG_DIM, width=4,
            font=("Segoe UI", 9, "bold"),
        ).grid(row=0, column=0, padx=4)
        self.name_var = tk.StringVar(value=work_order.name)
        tk.Entry(
            self.frame, textvariable=self.name_var, width=19,
            bg="#f3f6fa", fg=FG, relief="flat", font=("Segoe UI", 9),
        ).grid(row=0, column=1, padx=4)
        self.quantity_var = tk.StringVar(value=str(work_order.quantity))
        tk.Entry(
            self.frame, textvariable=self.quantity_var, width=5, justify="center",
            bg="#f3f6fa", fg=FG, relief="flat", font=("Segoe UI", 9),
        ).grid(row=0, column=2, padx=4)

        self.part_vars: dict[str, tk.StringVar] = {}
        column = 3
        for component in COMPONENT_NAMES:
            variable = tk.StringVar(value=work_order.part(component))
            ttk.Combobox(
                self.frame,
                textvariable=variable,
                width=19 if component != "screws" else 23,
                state="readonly",
                values=list(PART_CATALOG[component]),
                font=("Segoe UI", 9),
            ).grid(row=0, column=column, padx=3)
            self.part_vars[component] = variable
            column += 1

        self.preset_var = tk.StringVar()
        self.preset_box = ttk.Combobox(
            self.frame, textvariable=self.preset_var, width=20,
            state="readonly", values=preset_names, font=("Segoe UI", 9),
        )
        self.preset_box.grid(row=0, column=column, padx=(8, 3))
        column += 1
        tk.Button(
            self.frame, text="Load", command=self.load_preset,
            bg="#e8eef5", fg=FG, relief="flat", font=("Segoe UI", 8, "bold"),
        ).grid(row=0, column=column, padx=3)
        column += 1
        tk.Button(
            self.frame, text="Save as", command=self.save_preset,
            bg=ACCENT, fg="#ffffff", relief="flat",
            font=("Segoe UI", 8, "bold"),
        ).grid(row=0, column=column, padx=3)

    def load_preset(self) -> None:
        name = self.preset_var.get()
        parts = load_presets().get(name)
        if parts is None:
            return
        for component, variable in self.part_vars.items():
            variable.set(parts[component])

    def save_preset(self) -> None:
        name = simpledialog.askstring(
            "Save table recipe", "Name this component combination:",
            parent=self.frame.winfo_toplevel(),
        )
        if not name:
            return
        try:
            save_preset(name, {
                component: variable.get()
                for component, variable in self.part_vars.items()
            })
        except (OSError, ValueError) as exc:
            messagebox.showerror(
                "Could not save recipe", str(exc),
                parent=self.frame.winfo_toplevel(),
            )
            return
        self.on_presets_changed()

    def set_presets(self, names: list[str]) -> None:
        self.preset_box.configure(values=names)

    def to_work_order(self, order_number: int) -> WorkOrder:
        try:
            quantity = int(self.quantity_var.get())
        except ValueError:
            quantity = 0
        name = self.name_var.get().strip() or f"Table order {order_number}"
        parts = {component: variable.get()
                 for component, variable in self.part_vars.items()}
        return WorkOrder(order_number, name, quantity, parts)

    def destroy(self) -> None:
        self.frame.destroy()


class WorkOrderDialog(tk.Toplevel):
    def __init__(self, parent: tk.Widget, orders: list[WorkOrder], on_apply):
        super().__init__(parent)
        self.title("Configure table work orders")
        self.configure(bg=BG)
        self.geometry("1180x540")
        self.minsize(1000, 460)
        self.transient(parent)
        self.grab_set()
        self.on_apply = on_apply
        self.rows: list[OrderRow] = []

        tk.Label(
            self, text="WORK ORDER SETUP", bg=BG, fg=FG,
            font=("Segoe UI", 15, "bold"),
        ).pack(anchor="w", padx=18, pady=(16, 3))
        tk.Label(
            self,
            text="Choose order quantities and table components. Save combinations as reusable recipes.",
            bg=BG, fg=FG_DIM, font=("Segoe UI", 9),
        ).pack(anchor="w", padx=18, pady=(0, 12))

        count_row = tk.Frame(self, bg=BG)
        count_row.pack(fill="x", padx=18, pady=(0, 10))
        tk.Label(
            count_row, text="Number of orders", bg=BG, fg=FG,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(0, 8))
        self.count_var = tk.StringVar(value=str(max(1, len(orders))))
        tk.Spinbox(
            count_row, from_=1, to=MAX_ORDERS, width=4,
            textvariable=self.count_var, command=self.resize_rows,
        ).pack(side="left")
        tk.Button(
            count_row, text="Apply count", command=self.resize_rows,
            bg="#e8eef5", fg=FG, relief="flat",
            font=("Segoe UI", 8, "bold"), padx=8, pady=5,
        ).pack(side="left", padx=8)

        headings = ("#", "Order name", "Qty", "Tabletop", "Leg set", "Apron", "Fasteners", "Recipe")
        labels = tk.Frame(self, bg=BG)
        labels.pack(fill="x", padx=18)
        widths = (4, 19, 5, 20, 20, 20, 24, 20)
        for column, (heading, width) in enumerate(zip(headings, widths)):
            tk.Label(
                labels, text=heading, bg=BG, fg=FG_DIM, width=width,
                anchor="w", font=("Segoe UI", 8, "bold"),
            ).grid(row=0, column=column, padx=3, sticky="w")
        self.rows_frame = tk.Frame(self, bg=BG, padx=18)
        self.rows_frame.pack(fill="both", expand=True)
        for order in orders or default_work_orders()[:1]:
            self.add_row(order)

        actions = tk.Frame(self, bg=BG, pady=12)
        actions.pack()
        tk.Button(
            actions, text="Apply work orders", command=self.apply,
            bg=GREEN, fg="#ffffff", relief="flat",
            font=("Segoe UI", 9, "bold"), padx=14, pady=8,
        ).pack(side="left", padx=6)
        tk.Button(
            actions, text="Cancel", command=self.destroy,
            bg="#e8eef5", fg=FG, relief="flat",
            font=("Segoe UI", 9, "bold"), padx=14, pady=8,
        ).pack(side="left", padx=6)

    def preset_names(self) -> list[str]:
        return sorted(load_presets())

    def add_row(self, order: WorkOrder) -> None:
        self.rows.append(OrderRow(
            self.rows_frame, len(self.rows) + 1, order,
            self.preset_names(), self.refresh_presets,
        ))

    def refresh_presets(self) -> None:
        names = self.preset_names()
        for row in self.rows:
            row.set_presets(names)

    def resize_rows(self) -> None:
        try:
            count = max(1, min(MAX_ORDERS, int(self.count_var.get())))
        except ValueError:
            count = len(self.rows)
        self.count_var.set(str(count))
        while len(self.rows) < count:
            index = len(self.rows) + 1
            self.add_row(WorkOrder(index, f"Table order {index}", 10))
        while len(self.rows) > count:
            self.rows.pop().destroy()

    def apply(self) -> None:
        orders = []
        for index, row in enumerate(self.rows, start=1):
            order = row.to_work_order(index)
            if order.quantity <= 0:
                messagebox.showerror(
                    "Invalid quantity",
                    f"{order.name} must have a quantity greater than zero.",
                    parent=self,
                )
                return
            orders.append(order)
        self.on_apply(orders)
        self.destroy()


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
        self.mes = MES()
        self.work_orders = default_work_orders()
        self.mes.configure(self.work_orders)
        self.pending_orders = list(self.work_orders)
        self.current_order: WorkOrder | None = None
        self.next_order_number = max(
            (order.order_number for order in self.work_orders), default=0,
        ) + 1
        self.active_stage = None
        self.stage_items = {}
        self.build_ui()
        self.refresh_metrics()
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

        toolbar = tk.Frame(
            self.content, bg=PANEL, padx=24, pady=10,
            highlightbackground=BORDER, highlightthickness=1,
        )
        toolbar.pack(fill="x", padx=25, pady=(12, 0))
        toolbar_buttons = tk.Frame(toolbar, bg=PANEL)
        toolbar_buttons.pack(side="left")
        tk.Button(
            toolbar_buttons, text="CONFIGURE WORK ORDERS",
            command=self.open_work_order_dialog, bg=ACCENT, fg="#ffffff",
            activebackground="#06636d", activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"), relief="flat", bd=0,
            padx=12, pady=9, cursor="hand2",
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            toolbar_buttons, text="DOWNLOAD REPORT PDF",
            command=self.download_report, bg="#e8eef5", fg=FG,
            activebackground="#dce5ef", activeforeground=FG,
            font=("Segoe UI", 9, "bold"), relief="flat", bd=0,
            padx=12, pady=9, cursor="hand2",
        ).pack(side="left")
        self.queue_summary_var = tk.StringVar()
        tk.Label(
            toolbar, textvariable=self.queue_summary_var, bg=PANEL,
            fg=FG_DIM, font=("Segoe UI", 9),
        ).pack(side="right")

        self.build_mes_strip()

        order_panel = tk.Frame(
            self.content, bg=PANEL, padx=16, pady=10,
            highlightbackground=BORDER, highlightthickness=1,
        )
        order_panel.pack(fill="x", padx=28, pady=(0, 10))
        self.current_order_var = tk.StringVar(value="Current order: none")
        self.next_order_var = tk.StringVar(value="Next order: none")
        tk.Label(
            order_panel, textvariable=self.current_order_var, bg=PANEL, fg=FG,
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w")
        tk.Label(
            order_panel, textvariable=self.next_order_var, bg=PANEL, fg=FG_DIM,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(3, 0))

        mid = tk.Frame(self.content, bg=BG, padx=24, pady=12)
        mid.pack(fill="x")
        self.assembled_var = tk.StringVar(value="0")
        self.rejected_var = tk.StringVar(value="0")
        self.rate_var = tk.StringVar(value="0.0")
        self.yield_var = tk.StringVar(value="0.0%")
        self.counter_tile("GOOD TABLES", self.assembled_var, GREEN, mid, 0)
        self.counter_tile("REJECTED", self.rejected_var, RED, mid, 1)
        self.counter_tile("TABLES / MIN", self.rate_var, ACCENT, mid, 2)
        self.counter_tile("TABLE YIELD", self.yield_var, GREEN, mid, 3)

        controls = tk.Frame(mid, bg=BG)
        controls.grid(row=0, column=4, padx=(14, 0), sticky="nsew")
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
            button_row, text="REQUEUE", bg=PANEL, fg=FG,
            activebackground="#edf1f6", activeforeground=FG,
            command=self.requeue_work_orders, **button_style,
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
        cols = ("Order #", "Order", "Item", "Station", "Reason")
        wrap = tk.Frame(log, bg=PANEL)
        wrap.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings",
                                 style="HMI.Treeview", height=6)
        for col, width in zip(cols, (75, 170, 190, 170, 410)):
            self.tree.heading(col, text=col)
            self.tree.column(col, width=width)
        scrollbar = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        genealogy = tk.Frame(
            self.content, bg=PANEL, padx=16, pady=12,
            highlightbackground=BORDER, highlightthickness=1,
        )
        genealogy.pack(fill="both", expand=True, padx=28, pady=(0, 18))
        tk.Label(
            genealogy, text="Table genealogy & traceability", bg=PANEL,
            fg=FG, font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", pady=(0, 2))
        tk.Label(
            genealogy,
            text="Shipped table and the component variants, machines, timestamps, and work order",
            bg=PANEL, fg=FG_DIM, font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 9))
        trace_wrap = tk.Frame(genealogy, bg=PANEL)
        trace_wrap.pack(fill="both", expand=True)
        trace_cols = ("Variant", "Machine", "Timestamp", "Order #")
        self.genealogy_tree = ttk.Treeview(
            trace_wrap, columns=trace_cols, show="tree headings",
            style="HMI.Treeview", height=7,
        )
        self.genealogy_tree.heading("#0", text="Table / component")
        self.genealogy_tree.column("#0", width=260, anchor="w")
        for col, width in zip(trace_cols, (230, 190, 190, 80)):
            self.genealogy_tree.heading(col, text=col)
            self.genealogy_tree.column(col, width=width, anchor="w")
        trace_scrollbar = ttk.Scrollbar(
            trace_wrap, orient="vertical", command=self.genealogy_tree.yview,
        )
        self.genealogy_tree.configure(yscrollcommand=trace_scrollbar.set)
        self.genealogy_tree.pack(side="left", fill="both", expand=True)
        trace_scrollbar.pack(side="right", fill="y")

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
            if widget in (self.tree, self.genealogy_tree):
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

    def refresh_metrics(self) -> None:
        totals = self.mes.totals()
        self.assembled = totals["produced"]
        self.rejected = totals["rejected"]
        self.assembled_var.set(str(self.assembled))
        self.rejected_var.set(str(self.rejected))
        self.yield_var.set(f"{totals['yield_pct']:.1f}%")
        if self.started_at is None:
            self.rate_var.set("0.0")
        else:
            elapsed = max((time.monotonic() - self.started_at) / 60, 1 / 60)
            self.rate_var.set(f"{self.assembled / elapsed:.1f}")
        self.update_order_summary()

    def update_order_summary(self) -> None:
        if self.current_order is None:
            self.current_order_var.set("Current order: idle")
        else:
            data = self.mes.data(self.current_order.order_number)
            self.current_order_var.set(
                f"Current: {self.current_order.name}  ·  "
                f"Order #{self.current_order.order_number}  ·  "
                f"{data.produced}/{data.target} tables"
            )
        if self.pending_orders:
            order = self.pending_orders[0]
            self.next_order_var.set(
                f"Next: {order.name}  ·  Order #{order.order_number}  ·  "
                f"Target {order.quantity}"
            )
        else:
            self.next_order_var.set("Next: no queued work orders")
        self.queue_summary_var.set(
            f"{len(self.pending_orders)} order(s) waiting"
        )

    def open_work_order_dialog(self) -> None:
        if self.current_order is not None:
            messagebox.showwarning(
                "Production active",
                "Stop the current work order before changing the queue.",
                parent=self,
            )
            return
        WorkOrderDialog(self, list(self.work_orders), self.apply_work_orders)

    def apply_work_orders(self, orders: list[WorkOrder]) -> None:
        assigned = []
        for order in orders:
            assigned.append(replace(
                order, order_number=self.next_order_number,
            ))
            self.next_order_number += 1
        self.work_orders = assigned
        self.pending_orders = list(assigned)
        self.mes.configure(assigned)
        self.status_var.set("QUEUE READY  ·  Work orders configured")
        self.status_label.config(fg=ACCENT)
        self.start_button.config(state="normal")
        self.refresh_metrics()

    def requeue_work_orders(self) -> None:
        if self.current_order is not None:
            messagebox.showwarning(
                "Production active",
                "Stop the current work order before re-queuing.",
                parent=self,
            )
            return
        self.apply_work_orders(list(self.work_orders))

    def start(self) -> None:
        if self.current_order is not None:
            return
        if not self.pending_orders:
            messagebox.showinfo(
                "Queue empty",
                "Configure work orders before starting production.",
                parent=self,
            )
            return
        self.launch_next_order()

    def launch_next_order(self) -> None:
        while self.pending_orders:
            order = self.pending_orders.pop(0)
            data = self.mes.data(order.order_number)
            remaining = order.quantity - data.produced
            if remaining <= 0:
                self.mes.set_status(order.order_number, LineStatus.DONE)
                continue
            self.current_order = order
            self.stop_event = threading.Event()
            self.reset_pipeline()
            self.status_var.set(f"STARTING  ·  {order.name}")
            self.status_label.config(fg=GREEN)
            self.telemetry_var.set("Connecting on first write")
            self.telemetry_label.config(fg=FG_DIM)
            if self.started_at is None:
                self.started_at = time.monotonic()
            self.start_button.config(state="disabled")
            self.stop_button.config(state="normal")
            self.refresh_metrics()
            line = InstrumentedLine(
                order, remaining, self.event_queue, self.stop_event, self.mes,
            )
            self.thread = threading.Thread(
                target=line.run_until_done, daemon=True,
            )
            self.thread.start()
            return

        self.current_order = None
        self.status_var.set("QUEUE COMPLETE  ·  All configured orders finished")
        self.status_label.config(fg=GREEN)
        self.start_button.config(state="disabled")
        self.stop_button.config(state="disabled")
        self.reset_pipeline()
        self.refresh_metrics()

    def stop(self) -> None:
        if self.current_order is None:
            return
        self.stop_event.set()
        self.status_var.set("STOPPING  ·  Completing current stage")
        self.status_label.config(fg=AMBER)
        self.stop_button.config(state="disabled")

    def on_order_stopped(self, order_number: int) -> None:
        if self.current_order is None:
            return
        if self.current_order.order_number != order_number:
            return
        order = self.current_order
        data = self.mes.data(order_number)
        self.current_order = None
        self.reset_pipeline()
        self.stop_button.config(state="disabled")
        if data.status is LineStatus.DONE:
            self.status_var.set(
                "QUEUE COMPLETE  ·  All configured orders finished"
            )
            self.status_label.config(fg=GREEN)
            if self.pending_orders:
                self.launch_next_order()
                return
            self.start_button.config(state="disabled")
        else:
            self.pending_orders.insert(0, order)
            self.status_var.set(
                f"STOPPED  ·  {data.produced}/{data.target} tables complete"
            )
            self.status_label.config(fg=AMBER)
            self.start_button.config(state="normal")
        self.stop_button.config(state="disabled")
        self.refresh_metrics()

    def insert_genealogy(self, table: WoodenTable) -> None:
        timestamp = time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(table.timestamp),
        )
        parent = self.genealogy_tree.insert(
            "", 0,
            text=f"Table #{table.serial}  ·  {table.order_name}",
            values=("Finished table", "ASSEMBLY", timestamp, table.order_number),
            open=True,
        )
        for component_name in COMPONENT_NAMES:
            component = getattr(table, component_name)
            if component is None:
                continue
            component_time = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(component.timestamp),
            )
            self.genealogy_tree.insert(
                parent, "end",
                text=f"{component_name.title()} #{component.serial}",
                values=(
                    component.variant or "Standard",
                    component.machine,
                    component_time,
                    table.order_number,
                ),
            )
        for old in self.genealogy_tree.get_children("")[200:]:
            self.genealogy_tree.delete(old)

    def download_report(self) -> None:
        suggested_name = (
            f"wooden_table_production_{datetime.now():%Y%m%d_%H%M%S}.pdf"
        )
        destination = filedialog.asksaveasfilename(
            parent=self,
            title="Save production report",
            initialfile=suggested_name,
            defaultextension=".pdf",
            filetypes=(("PDF document", "*.pdf"),),
        )
        if not destination:
            return
        orders = self.mes.orders_snapshot()
        rejections = self.mes.rejections_snapshot()
        genealogy = self.mes.genealogy_snapshot()
        totals = self.mes.totals()

        styles = getSampleStyleSheet()
        styles.add(ParagraphStyle(
            name="ReportSmall", parent=styles["BodyText"], fontSize=8, leading=10,
        ))
        doc = SimpleDocTemplate(
            destination,
            pagesize=landscape(A4),
            rightMargin=1.2*cm,
            leftMargin=1.2*cm,
            topMargin=1.3*cm,
            bottomMargin=1.3*cm,
            title="Wooden Table Production Report",
            author="Wooden Table Production Line",
        )
        story = [
            Paragraph("Wooden Table Production Report", styles["Title"]),
            Paragraph(
                f"Generated {datetime.now():%Y-%m-%d %H:%M:%S} "
                "· cumulative records for this HMI session",
                styles["BodyText"],
            ),
            Spacer(1, 0.4*cm),
            Paragraph("Overall production", styles["Heading2"]),
            self.report_table(
                [["Metric", "Value"],
                 ["Good tables packaged", totals["produced"]],
                 ["Rejected components", totals["component_rejected"]],
                 ["Rejected tables", totals["table_rejected"]],
                 ["Total rejection events", totals["rejected"]],
                 ["Table first-pass yield", f"{totals['yield_pct']:.1f}%"],
                 ["Configured work orders", len(orders)]],
                [7*cm, 5*cm],
            ),
            Spacer(1, 0.4*cm),
            Paragraph("Work-order history", styles["Heading2"]),
        ]
        order_rows = [[
            "Order #", "Name", "Target", "Good", "Rejects", "Yield", "Status",
        ]]
        for order in orders:
            order_rows.append([
                order.order_number, escape(order.name), order.target,
                order.produced, order.rejected, f"{order.yield_pct():.1f}%",
                order.status.value,
            ])
        story.append(self.report_table(
            order_rows, [2.2*cm, 7*cm, 2*cm, 2*cm, 2.5*cm, 2.2*cm, 3.2*cm],
        ))

        story.extend([
            Spacer(1, 0.4*cm),
            Paragraph("Rejection history", styles["Heading2"]),
        ])
        rejection_rows = [[
            "Order", "Name", "Item", "Station", "Reason", "Timestamp",
        ]]
        for rejection in rejections:
            rejection_rows.append([
                rejection.order_number, escape(rejection.order_name),
                escape(rejection.item), escape(rejection.station),
                escape(rejection.reason),
                time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(rejection.timestamp)),
            ])
        if not rejections:
            rejection_rows.append(["—", "—", "No rejected items", "—", "—", "—"])
        story.append(self.report_table(
            rejection_rows,
            [1.4*cm, 3.8*cm, 3.6*cm, 3.4*cm, 9*cm, 4*cm],
        ))

        story.extend([
            Spacer(1, 0.4*cm),
            Paragraph("Shipped-table genealogy", styles["Heading2"]),
        ])
        trace_rows = [[
            "Order", "Table", "Component", "Variant", "Machine", "Timestamp",
        ]]
        for table in genealogy:
            timestamp = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(table.timestamp),
            )
            for component_name in COMPONENT_NAMES:
                component = getattr(table, component_name)
                if component is None:
                    continue
                trace_rows.append([
                    table.order_number, table.serial, component_name.title(),
                    escape(component.variant or "Standard"),
                    escape(component.machine),
                    time.strftime(
                        "%Y-%m-%d %H:%M:%S",
                        time.localtime(component.timestamp),
                    ),
                ])
        if not genealogy:
            trace_rows.append(["—", "—", "No shipped tables yet", "—", "—", "—"])
        story.append(self.report_table(
            trace_rows, [1.8*cm, 1.8*cm, 3.4*cm, 7*cm, 5*cm, 5.5*cm],
        ))
        try:
            doc.build(story)
        except (OSError, LayoutError) as exc:
            messagebox.showerror(
                "Report export failed", str(exc), parent=self,
            )
            return
        messagebox.showinfo(
            "Report exported", f"Production report saved to:\n{destination}",
            parent=self,
        )

    @staticmethod
    def report_table(rows: list[list], widths: list[float]) -> Table:
        styles = getSampleStyleSheet()
        cell_style = ParagraphStyle(
            name="TableCell", parent=styles["BodyText"], fontSize=7.5, leading=9,
        )
        formatted_rows = [
            [Paragraph(str(value), cell_style) for value in row]
            for row in rows
        ]
        return Table(formatted_rows, colWidths=widths, repeatRows=1, splitByRow=1,
                     style=TableStyle([
                         ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#142033")),
                         ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                         ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d5dce5")),
                         ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                         ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                         ("VALIGN", (0, 0), (-1, -1), "TOP"),
                         ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                          [colors.white, colors.HexColor("#f3f6fa")]),
                         ("LEFTPADDING", (0, 0), (-1, -1), 5),
                         ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                         ("TOPPADDING", (0, 0), (-1, -1), 4),
                         ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                     ]))

    def poll(self) -> None:
        try:
            while True:
                event = self.event_queue.get_nowait()
                kind = event["type"]
                order_number = event.get("order_number")
                is_current = (
                    self.current_order is not None
                    and self.current_order.order_number == order_number
                )
                if kind == "assembled":
                    self.refresh_metrics()
                    self.insert_genealogy(event["table"])
                elif kind == "rejected":
                    self.refresh_metrics()
                    self.tree.insert("", "end", values=(
                        order_number,
                        event["order_name"],
                        event["item"],
                        event["station"],
                        event["reason"],
                    ))
                    self.tree.yview_moveto(1)
                elif kind == "stage" and is_current:
                    self.highlight(event["stage"], event["component"])
                elif kind == "status" and is_current:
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
                    self.on_order_stopped(order_number)
        except queue.Empty:
            pass
        self.after(50, self.poll)


if __name__ == "__main__":
    HMI().mainloop()
