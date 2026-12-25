"""
Reflector antenna analysis GUI (Tkinter + Matplotlib).

    python reflector_gui.py

Left:  the reflector geometry (frequency, diameter, f/D, offset, blockage, surface error), a feed model with
       optional displacement from the focus, the far-field cut and the integration settings, plus an Info box.
Right: Geometry (side view), Pattern (co/cx cut), Feed pattern, Results, Design (diameter and edge taper for a
       required gain and sidelobe level) and Sweep (performance against one parameter) tabs.

The calculation runs in a worker thread so the window stays responsive; Stop ends it.
Engines: po_reflector.py and bor_po.py (physical optics), mom_reflector.py (method of moments,
body-of-revolution EFIE; symmetric reflectors only), dual_reflector.py (Cassegrain and ring-focus systems:
PO chain, blockage, PO iterations, GO, BoR-MoM) and design.py (sizing, sweeps, STL export).
System = single reflector (PO / MoM / both), dual reflector (Cassegrain) or ring-focus reflector
(Gregorian); the patterns of the selected cases are overlaid.  See README.md for the references.
"""
from __future__ import annotations

import csv
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import numpy as np
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from design import SWEEP_DUAL, SWEEP_RING, SWEEP_SINGLE, Design, design_single, export_stl, sweep
from dual_reflector import (CASES, DualGeometry, DualParams, RingFocusGeometry, RingFocusParams, case_labels,
                            run_dual)
from mom_reflector import run_mom
from po_reflector import FEED_TYPES, Geometry, ReflectorParams, Result, cut_angles, run_po

# (group, label, ReflectorParams field, caster)
FIELDS = [
    ("Reflector", "Frequency (GHz)", "freq_ghz", float),
    ("Reflector", "Reflector diameter (cm)", "diameter_cm", float),
    ("Reflector", "Reflector f/D", "f_over_d", float),
    ("Reflector", "Surface error, rms (mm)", "surface_rms_mm", float),
    ("Feed", "Edge taper (dB)", "taper_db", float),
    ("Feed", "Taper angle (deg, 0 = reflector edge)", "taper_angle_deg", float),
    ("Far-field cut", "phi (deg)", "phi_deg", float),
    ("Far-field cut", "theta start (deg)", "theta_start_deg", float),
    ("Far-field cut", "theta stop (deg)", "theta_stop_deg", float),
    ("Far-field cut", "Number of points", "n_points", int),
    ("PO integration", "Field accuracy (dB)", "field_accuracy_db", float),
    ("PO integration", "Rings n_rho (manual)", "n_rho", int),
    ("PO integration", "Azimuthal points n_phi (manual, single)", "n_phi", int),
    ("PO integration", "MoM segments per wavelength", "mom_seg_per_lambda", float),
]
SINGLE_FIELDS = [
    ("Single reflector", "Offset / diameter", "offset_rel", float),
    ("Single reflector", "Central blockage diameter (cm)", "blockage_cm", float),
    ("Single reflector", "Feed displacement dx (cm)", "feed_dx_cm", float),
    ("Single reflector", "Feed displacement dy (cm)", "feed_dy_cm", float),
    ("Single reflector", "Feed displacement dz (cm)", "feed_dz_cm", float),
]
DUAL_FIELDS = [
    ("Dual reflector", "Subreflector eccentricity", "ecc", float),
    ("Dual reflector", "Foci distance / main focal length", "foci_rel", float),
    ("Dual reflector", "PO iterations (blockage)", "po_iterations", int),
]
RING_FIELDS = [
    ("Ring focus reflector", "Subreflector diameter d (cm)", "sub_diameter_cm", float),
    ("Ring focus reflector", "Sub half-angle v at the feed (deg)", "sub_half_angle_deg", float),
]
SYSTEMS = ["Single reflector", "Dual reflector (Cassegrain)", "Ring focus reflector (Gregorian)"]
DEFAULTS = {
    SYSTEMS[0]: dict(freq_ghz=30, diameter_cm=50, f_over_d=0.5, surface_rms_mm=0, offset_rel=0, blockage_cm=0,
                     feed_dx_cm=0, feed_dy_cm=0, feed_dz_cm=0, taper_db=12, taper_angle_deg=0, phi_deg=0, theta_start_deg=-180, theta_stop_deg=180, n_points=3601),
    SYSTEMS[1]: dict(freq_ghz=29.9792458, diameter_cm=50, f_over_d=0.5, surface_rms_mm=0, taper_db=12,
                     taper_angle_deg=0, phi_deg=0, theta_start_deg=0, theta_stop_deg=45, n_points=451,
                     ecc=3.0, foci_rel=0.6, po_iterations=10),
    SYSTEMS[2]: dict(freq_ghz=30, diameter_cm=40, f_over_d=0.3, surface_rms_mm=0, taper_db=12, taper_angle_deg=0,
                     phi_deg=0, theta_start_deg=0, theta_stop_deg=20, n_points=401, po_iterations=10,
                     sub_diameter_cm=5.0, sub_half_angle_deg=30.0),
}
# one fixed colour per method / case, distinguishable with colour-vision deficiency
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
INK, MUTED = "#222222", "#8a8a8a"
SWEEPS = dict(zip(SYSTEMS, (SWEEP_SINGLE, SWEEP_DUAL, SWEEP_RING)))
SWEEP_RANGE = {"taper_db": (4, 20), "f_over_d": (0.3, 1.0), "surface_rms_mm": (0, 0.5), "offset_rel": (0, 1),
               "blockage_cm": (0, 15), "feed_dx_cm": (-3, 3), "feed_dz_cm": (-1, 1), "ecc": (1.5, 5),
               "foci_rel": (0.3, 0.9), "sub_diameter_cm": (3, 8), "sub_half_angle_deg": (10, 60)}
GROUP_ORDER = ["System", "Reflector", "Single reflector", "Dual reflector", "Ring focus reflector", "Feed",
               "Far-field cut", "PO integration", "Method", "Cases"]
METHODS = ["PO", "MoM (BoR)", "PO + MoM"]


class Stopped(Exception):
    """Raised inside the worker when the user presses Stop."""


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Reflector antenna design - Physical Optics / Method of Moments")
        self.geometry("1400x860")
        self.results: dict[str, Result] = {}
        self.queue: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.stop = threading.Event()
        self.run_id = 0                                  # messages of an earlier run are ignored
        self.design: Design | None = None
        self.sweep_data = None

        self.system = tk.StringVar(value=SYSTEMS[0])
        self.method = tk.StringVar(value=METHODS[0])
        self.vars: dict[str, tk.StringVar] = {}
        self.entries: dict[str, ttk.Entry] = {}
        self.feed_type = tk.StringVar(value=FEED_TYPES[0])
        self.add_feed = tk.BooleanVar(value=True)
        self.auto_conv = tk.BooleanVar(value=True)
        self.thinning = tk.BooleanVar(value=True)
        self.show_cx = tk.BooleanVar(value=True)
        self.show_total = tk.BooleanVar(value=False)
        self.case_vars = {c: tk.BooleanVar(value=True) for c in CASES}

        outer = ttk.Frame(self)
        outer.pack(side=tk.LEFT, fill=tk.Y)
        pinned = ttk.Frame(outer, padding=8)              # run controls stay visible, the inputs scroll
        pinned.pack(side=tk.BOTTOM, fill=tk.X)
        canvas_l = tk.Canvas(outer, highlightthickness=0)
        scroll = ttk.Scrollbar(outer, orient="vertical", command=canvas_l.yview)
        left = ttk.Frame(canvas_l, padding=8)
        left.bind("<Configure>", lambda e: canvas_l.configure(scrollregion=canvas_l.bbox("all"),
                                                              width=max(360, left.winfo_reqwidth())))
        canvas_l.create_window((0, 0), window=left, anchor="nw")
        canvas_l.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        canvas_l.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        def wheel(e):
            up = e.num == 4 or getattr(e, "delta", 0) > 0
            if str(e.widget).startswith(str(canvas_l)) and left.winfo_height() > canvas_l.winfo_height():
                canvas_l.yview_scroll(-2 if up else 2, "units")
        for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind_all(ev, wheel)
        right = ttk.Frame(self)
        right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        self.group_frames: dict[str, ttk.LabelFrame] = {}
        rows: dict[str, int] = {}
        for g in GROUP_ORDER:
            self.group_frames[g] = ttk.LabelFrame(left, text={"Method": "Method (single reflector)",
                                                               "Cases": "Cases (dual reflector)"}.get(g, g),
                                                  padding=6)
            rows[g] = 0
        sysf = self.group_frames["System"]
        for name in SYSTEMS:
            ttk.Radiobutton(sysf, text=name, value=name, variable=self.system,
                            command=self.on_system_change).grid(row=rows["System"], column=0, sticky="w")
            rows["System"] += 1
        feedf = self.group_frames["Feed"]
        ttk.Label(feedf, text="Pattern").grid(row=0, column=0, sticky="w")
        ttk.Combobox(feedf, values=FEED_TYPES, textvariable=self.feed_type, state="readonly",
                     width=20).grid(row=0, column=1, padx=4, pady=1)
        rows["Feed"] = 1
        for i, name in enumerate(METHODS):
            ttk.Radiobutton(self.group_frames["Method"], text=name, value=name, variable=self.method
                            ).grid(row=i, column=0, sticky="w")
        labels = {**case_labels(DualParams()), "iter": "+ blockage: PO iterations"}
        self.case_boxes = {}
        for i, c in enumerate(CASES):
            self.case_boxes[c] = ttk.Checkbutton(self.group_frames["Cases"], text=labels[c], variable=self.case_vars[c])
            self.case_boxes[c].grid(row=i, column=0, sticky="w")

        defaults = DualParams()
        for group, label, field, _ in FIELDS + SINGLE_FIELDS + DUAL_FIELDS + RING_FIELDS:
            lf, r = self.group_frames[group], rows[group]
            ttk.Label(lf, text=label).grid(row=r, column=0, sticky="w", pady=1)
            var = tk.StringVar(value=str(getattr(RingFocusParams() if field.startswith("sub_") else
                                                 defaults if field in ("ecc", "foci_rel", "po_iterations")
                                                 else ReflectorParams(), field)))
            ent = ttk.Entry(lf, textvariable=var, width=12)
            ent.grid(row=r, column=1, padx=4, pady=1)
            self.entries[field] = ent
            var.trace_add("write", lambda *_: self.update_info())
            self.vars[field] = var
            rows[group] = r + 1
        ttk.Checkbutton(self.group_frames["Single reflector"], text="Add direct feed field to far field",
                        variable=self.add_feed).grid(row=rows["Single reflector"], column=0, columnspan=2, sticky="w")
        po = self.group_frames["PO integration"]
        ttk.Checkbutton(po, text="Automatic convergence", variable=self.auto_conv, command=self.toggle_auto
                        ).grid(row=rows["PO integration"], column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(po, text="Thin phi points near centre", variable=self.thinning
                        ).grid(row=rows["PO integration"] + 1, column=0, columnspan=2, sticky="w")
        self.feed_type.trace_add("write", lambda *_: self.update_info())

        info = ttk.LabelFrame(left, text="Info", padding=6)
        self.info = ttk.Label(info, text="", justify="left", wraplength=330)
        self.info.pack(anchor="w")
        def button(row, col, text, command, span=1):
            w = ttk.Button(pinned, text=text, command=command)
            w.grid(row=row, column=col, columnspan=span, sticky="ew", padx=2, pady=2)
            return w

        pinned.columnconfigure((0, 1), weight=1, uniform="b")
        self.run_btn = button(0, 0, "Run", self.on_run)
        self.stop_btn = button(0, 1, "Stop", self.stop.set)
        self.stop_btn.state(["disabled"])
        button(1, 0, "Preview geometry", self.draw_geometry)
        button(1, 1, "Load example", self.load_example)
        button(2, 0, "Save pattern CSV...", self.save_csv)
        button(2, 1, "Export STL...", self.save_stl)
        self.progress = ttk.Progressbar(pinned, mode="indeterminate")
        self.progress.grid(row=3, column=0, columnspan=2, sticky="ew", padx=2, pady=2)
        self.status = ttk.Label(pinned, text="Ready", wraplength=340)
        self.status.grid(row=4, column=0, columnspan=2, sticky="w", padx=2)
        self.info_frame = info

        nb = ttk.Notebook(right)
        nb.pack(fill=tk.BOTH, expand=True)
        self.figs = {}
        for name in ("Geometry", "Pattern", "Feed"):
            tab = ttk.Frame(nb)
            nb.add(tab, text=name)
            fig = Figure(figsize=(8, 5), dpi=100)
            canvas = FigureCanvasTkAgg(fig, master=tab)
            NavigationToolbar2Tk(canvas, tab).update()        # packed first: stays visible in a small window
            if name == "Pattern":
                opts = ttk.Frame(tab)
                opts.pack(side=tk.BOTTOM, fill=tk.X)
                ttk.Checkbutton(opts, text="Cross-pol", variable=self.show_cx, command=self.draw_pattern
                                ).pack(side=tk.LEFT, padx=6)
                ttk.Checkbutton(opts, text="Total |E|", variable=self.show_total, command=self.draw_pattern
                                ).pack(side=tk.LEFT, padx=6)
            canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
            self.figs[name] = (fig, canvas)
        res_tab = ttk.Frame(nb)
        nb.add(res_tab, text="Results")
        self.text = tk.Text(res_tab, font=("Consolas", 11), wrap="none")
        self.text.pack(fill=tk.BOTH, expand=True)
        self.nb = nb
        self.build_design_tab()
        self.build_sweep_tab()

        self.toggle_auto()
        self.layout()
        self.update_info()
        self.draw_geometry()
        self.draw_feed()
        self.after(100, self.poll)

    # ---------------------------------------------------------------- design / sweep tabs
    def plot_tab(self, name: str) -> ttk.Frame:
        """New tab with a row of controls above a figure; returns the row."""
        tab = ttk.Frame(self.nb)
        self.nb.add(tab, text=name)
        row = ttk.Frame(tab, padding=6)
        row.pack(fill=tk.X)
        fig = Figure(figsize=(8, 5), dpi=100)
        canvas = FigureCanvasTkAgg(fig, master=tab)
        NavigationToolbar2Tk(canvas, tab).update()
        canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self.figs[name] = (fig, canvas)
        return row

    def build_design_tab(self) -> None:
        row = self.plot_tab("Design")
        self.goal_gain, self.goal_sll = tk.StringVar(value="45"), tk.StringVar(value="-25")
        for text, var in (("Gain (dBi)", self.goal_gain), ("Highest sidelobe (dB, empty = no limit)", self.goal_sll)):
            ttk.Label(row, text=text).pack(side=tk.LEFT, padx=(6, 2))
            ttk.Entry(row, textvariable=var, width=7).pack(side=tk.LEFT)
        self.design_btn = ttk.Button(row, text="Size the reflector", command=self.on_design)
        self.design_btn.pack(side=tk.LEFT, padx=8)
        self.apply_btn = ttk.Button(row, text="Use this design", command=self.apply_design)
        self.apply_btn.state(["disabled"])
        self.apply_btn.pack(side=tk.LEFT)
        self.design_text = ttk.Label(row.master, padding=(12, 0), justify="left", wraplength=900, text=(
            "Finds the smallest single reflector with this gain, and the edge taper that gives the highest "
            "efficiency within the sidelobe limit.\nFrequency, f/D, offset, feed type, blockage and surface error "
            "are taken from the left panel."))
        self.design_text.pack(fill=tk.X, after=row)

    def build_sweep_tab(self) -> None:
        row = self.plot_tab("Sweep")
        self.sweep_label = tk.StringVar()
        self.sweep_from, self.sweep_to, self.sweep_n = (tk.StringVar(value=v) for v in ("4", "20", "33"))
        ttk.Label(row, text="Parameter").pack(side=tk.LEFT, padx=(6, 2))
        self.sweep_box = ttk.Combobox(row, textvariable=self.sweep_label, state="readonly", width=30)
        self.sweep_box.pack(side=tk.LEFT)
        self.sweep_box.bind("<<ComboboxSelected>>", lambda e: self.sweep_defaults())
        for text, var in (("from", self.sweep_from), ("to", self.sweep_to), ("steps", self.sweep_n)):
            ttk.Label(row, text=text).pack(side=tk.LEFT, padx=(8, 2))
            ttk.Entry(row, textvariable=var, width=7).pack(side=tk.LEFT)
        self.sweep_btn = ttk.Button(row, text="Run sweep", command=self.on_sweep)
        self.sweep_btn.pack(side=tk.LEFT, padx=8)
        ttk.Button(row, text="Save CSV...", command=self.save_sweep).pack(side=tk.LEFT)

    def sweep_field(self) -> str:
        return next(f for f, l in SWEEPS[self.system.get()].items() if l == self.sweep_label.get())

    def sweep_defaults(self) -> None:
        f = self.sweep_field()
        try:
            v = float(self.vars[f].get())
        except ValueError:
            v = 1.0
        lo, hi = SWEEP_RANGE.get(f, (0.5 * v, 2 * v))
        self.sweep_from.set(f"{lo:g}")
        self.sweep_to.set(f"{hi:g}")

    def on_design(self) -> None:
        if self.busy():
            return
        try:
            if self.is_dual:
                raise ValueError("Sizing is available for the single reflector.  For dual reflectors use the Sweep tab.")
            p = self.read_params()
            gain = float(self.goal_gain.get())
            sll = float(self.goal_sll.get()) if self.goal_sll.get().strip() else None
        except ValueError as e:
            messagebox.showerror("Invalid input", str(e))
            return
        self.start(lambda say, post: post("design", (design_single(p, gain, sll, say), sll)))

    def show_design(self, d: Design, limit) -> None:
        self.design = d
        self.apply_btn.state(["!disabled"])
        q = d.params
        lam_cm = Geometry(q).lam * 100
        self.design_text.config(text=(
            f"Diameter {q.diameter_cm:.2f} cm ({q.diameter_cm / lam_cm:.1f} wavelengths), edge taper {q.taper_db:.1f} dB.   "
            f"Gain {d.gain_dbi:.2f} dBi, efficiency {d.efficiency * 100:.1f} %, highest sidelobe {d.sll_db:.1f} dB, "
            f"beamwidth {d.hpbw_deg:.3g} deg.\n{d.message[0].upper() + d.message[1:]}."))
        fig, canvas = self.figs["Design"]
        fig.clear()
        a1, a2 = fig.subplots(2, 1, sharex=True)
        x = d.curve["value"]
        a1.plot(x, d.curve["efficiency"] * 100, color=PALETTE[0], lw=2)
        a1.set_ylabel("efficiency (%)")
        a1.set_title(f"Edge taper of a {q.diameter_cm:.1f} cm reflector")
        a2.plot(x, d.curve["sll_db"], color=PALETTE[0], lw=2)
        a2.set_ylabel("highest sidelobe (dB)")
        a2.set_xlabel("edge taper (dB)")
        if limit is not None:
            a2.axhline(limit, color=MUTED, lw=1, ls="--")
            a2.annotate("limit", (x[-1], limit), color=MUTED, ha="right", va="bottom")
        for ax, v in ((a1, d.efficiency * 100), (a2, d.sll_db)):
            ax.axvline(q.taper_db, color=MUTED, lw=1, ls=":")
            ax.plot([q.taper_db], [v], "o", color=INK, ms=8)
            ax.grid(True, alpha=0.3)
        a1.annotate(f"chosen: {q.taper_db:.1f} dB", (q.taper_db, d.efficiency * 100), xytext=(8, -60),
                    textcoords="offset points", color=INK)
        fig.tight_layout()
        canvas.draw()
        self.nb.select(self.tab_index("Design"))

    def apply_design(self) -> None:
        if self.design is None:
            return
        if self.is_dual:
            messagebox.showinfo("Design", "This design is for the single reflector.  Select that system first.")
            return
        for f in ("diameter_cm", "taper_db", "f_over_d", "freq_ghz", "offset_rel", "blockage_cm", "surface_rms_mm",
                  "feed_dx_cm", "feed_dy_cm", "feed_dz_cm"):
            self.vars[f].set(f"{getattr(self.design.params, f):.6g}")
        self.feed_type.set(self.design.params.feed_type)
        self.draw_geometry()
        self.draw_feed()
        self.status.config(text="Design copied to the input fields; press Run for the full pattern.")

    def on_sweep(self) -> None:
        if self.busy():
            return
        try:
            p, field, label = self.read_params(), self.sweep_field(), self.sweep_label.get()
            lo, hi, n = float(self.sweep_from.get()), float(self.sweep_to.get()), int(float(self.sweep_n.get()))
            if not (np.isfinite([lo, hi]).all() and lo != hi and 2 <= n <= 500):
                raise ValueError("The sweep needs two different limits and 2 to 500 steps")
        except ValueError as e:
            messagebox.showerror("Invalid input", str(e))
            return
        self.start(lambda say, post: post("sweep", (label, sweep(p, field, np.linspace(lo, hi, n), say))))

    def show_sweep(self, label: str, d) -> None:
        self.sweep_data = (label, d)
        fig, canvas = self.figs["Sweep"]
        fig.clear()
        axes = fig.subplots(3, 1, sharex=True)
        x = d["value"]
        mk = dict(lw=2, marker="o" if len(x) <= 40 else None, ms=4)
        axes[0].plot(x, d["gain_dbi"], color=PALETTE[0], **mk)
        axes[0].set_ylabel("gain (dBi)")
        axes[1].plot(x, d["sll_db"], color=PALETTE[0], **mk)
        axes[1].set_ylabel("highest\nsidelobe (dB)")
        axes[2].plot(x, d["hpbw0_deg"], color=PALETTE[0], label="phi = 0", **mk)
        axes[2].plot(x, d["hpbw90_deg"], color=PALETTE[1], ls="--", label="phi = 90 deg", **mk)
        axes[2].set_ylabel("half-power\nbeamwidth (deg)")
        axes[2].legend(fontsize=8)
        axes[2].set_xlabel(label)
        missing = int(np.sum(~np.isfinite(d["gain_dbi"])))
        axes[0].set_title("PO, highest sidelobe within 6 lambda/D of the beam"
                          + (f"   ({missing} impossible geometries skipped)" if missing else ""), fontsize=10)
        for ax in axes:
            ax.grid(True, alpha=0.3)
        fig.tight_layout()
        canvas.draw()
        self.nb.select(self.tab_index("Sweep"))

    def tab_index(self, name: str) -> int:
        return next(i for i in range(self.nb.index("end")) if self.nb.tab(i, "text") == name)

    # ---------------------------------------------------------------- layout / system
    @property
    def is_dual(self) -> bool:                       # any two-reflector system
        return self.system.get() != SYSTEMS[0]

    @property
    def is_ring(self) -> bool:
        return self.system.get() == SYSTEMS[2]

    def layout(self) -> None:
        for f in list(self.group_frames.values()) + [self.info_frame]:
            f.pack_forget()
        hidden = ({"Method", "Single reflector", "Ring focus reflector"} if self.system.get() == SYSTEMS[1] else
                  {"Method", "Single reflector", "Dual reflector"} if self.is_ring else
                  {"Dual reflector", "Ring focus reflector", "Cases"})
        self.case_vars["hole"].set(not self.is_ring)  # the ring-focus main reflector already has its hole
        self.case_boxes["hole"].state(["disabled"] if self.is_ring else ["!disabled"])
        labels = list(SWEEPS[self.system.get()].values())
        self.sweep_box.config(values=labels)
        if self.sweep_label.get() not in labels:
            self.sweep_label.set(labels[0])
            self.sweep_defaults()
        for g in GROUP_ORDER:
            if g not in hidden:
                self.group_frames[g].pack(fill=tk.X, pady=3)
        self.info_frame.pack(fill=tk.X, pady=3)

    def on_system_change(self) -> None:
        self.stop.set()                               # a run of the previous system is no longer of interest
        self.run_id += 1
        self.idle("Ready")
        for f, v in DEFAULTS[self.system.get()].items():
            self.vars[f].set(str(v))
        self.results = {}
        self.layout()
        self.update_info()
        self.draw_geometry()
        self.draw_feed()

    def load_example(self) -> None:
        for f, v in DEFAULTS[self.system.get()].items():
            self.vars[f].set(str(v))
        self.vars["field_accuracy_db"].set("-80")
        if not self.is_dual:
            self.vars["n_points"].set("18001")
        self.feed_type.set("Gaussian")
        self.add_feed.set(True)
        self.auto_conv.set(True)
        self.toggle_auto()
        self.draw_geometry()
        self.draw_feed()

    # ---------------------------------------------------------------- parameters
    def read_params(self):
        vals = {}
        extra = RING_FIELDS if self.is_ring else DUAL_FIELDS if self.is_dual else SINGLE_FIELDS
        for _, label, field, cast in FIELDS + extra:
            t = self.vars[field].get().strip()
            try:
                vals[field] = cast(float(t)) if cast is int else cast(t)
                if not np.isfinite(vals[field]):
                    raise ValueError
            except (ValueError, OverflowError):
                raise ValueError(f"'{label}': '{t}' is not a valid number") from None
        common = dict(feed_type=self.feed_type.get(), add_feed_field=self.add_feed.get(),
                      auto_converge=self.auto_conv.get(), thinning=self.thinning.get(), **vals)
        if self.is_dual:
            cases = tuple(c for c in CASES if self.case_vars[c].get())
            if not cases:
                raise ValueError("Select at least one case")
            p = (RingFocusParams if self.is_ring else DualParams)(cases=cases, **common)
        else:
            p = ReflectorParams(**common)
        cut_angles(p)
        if p.surface_rms_mm < 0:
            raise ValueError("The surface error must not be negative")
        if p.n_points < 2 or p.n_rho < 2 or p.n_phi < 4:
            raise ValueError("Number of points >= 2, n_rho >= 2, n_phi >= 4 required")
        if p.mom_seg_per_lambda < 4:
            raise ValueError("MoM needs at least 4 segments per wavelength (8-20 recommended)")
        if p.taper_db <= 0:
            raise ValueError("Edge taper must be positive (dB below peak)")
        return p

    def toggle_auto(self) -> None:
        auto = self.auto_conv.get()
        for f in ("n_rho", "n_phi"):
            self.entries[f].state(["disabled"] if auto else ["!disabled"])
        self.entries["field_accuracy_db"].state(["!disabled"] if auto else ["disabled"])

    def make_geometry(self, p):
        if isinstance(p, RingFocusParams):
            return RingFocusGeometry(p)
        return DualGeometry(p) if isinstance(p, DualParams) else Geometry(p)

    def update_info(self) -> None:
        try:
            p = self.read_params()
            g = self.make_geometry(p)
            txt = (f"Diameter in wavelengths: {g.D / g.lam:.4f}\nWavelength: {g.lam * 1000:.4f} mm\n"
                   f"Main focal length: {g.F * 100:.3f} cm\n")
            if isinstance(g, DualGeometry):
                txt += (f"Subreflector rim radius: {g.sub_R * 100:.3f} cm\n"
                        f"Half-angle subtended by sub\nat the feed: {np.degrees(g.half_angle):.2f} deg\n"
                        f"Equivalent focal length: {g.magnification * g.F * 100:.2f} cm\n")
            elif isinstance(g, RingFocusGeometry):
                txt += (f"Hole radius = sub rim radius: {g.r_hole * 100:.3f} cm\n"
                        f"Sub tip height above feed: {g.sub_tip_z * 100:.3f} cm\n"
                        f"Sub half-angle v at the feed: {np.degrees(g.half_angle):.2f} deg\n")
            else:
                txt += f"Half-angle subtended by reflector\nat the feed: {np.degrees(g.half_angle):.2f} deg\n"
            txt += f"Feed taper angle: {np.degrees(g.taper_angle):.2f} deg"
            if g.q is not None:
                txt += f"\nCosine-q exponent q = {g.q:.2f}"
            txt += f"\nIdeal uniform-aperture gain: {10 * np.log10((np.pi * g.D / g.lam) ** 2):.2f} dBi"
        except Exception as e:                        # shown while typing, so no dialog
            txt = f"Invalid input: {e}"
        self.info.config(text=txt)

    # ---------------------------------------------------------------- drawing
    def draw_geometry(self) -> None:
        try:
            p = self.read_params()
            g = self.make_geometry(p)
        except ValueError as e:
            messagebox.showerror("Invalid input", str(e))
            return
        fig, canvas = self.figs["Geometry"]
        fig.clear()
        ax = fig.add_subplot(111)
        fx, fz = g.feed_pos[0], g.feed_pos[2]
        if isinstance(g, RingFocusGeometry):
            rr = np.linspace(g.r_hole, g.R, 300)
            for sg in (-1, 1):
                ax.plot(sg * rr, g.main_profile(rr)[0], color="tab:orange", lw=3,
                        label="main reflector (ring focus)" if sg == 1 else None)
                sr, sz = g.sub_curve()
                ax.plot(sg * sr, sz, color="tab:green", lw=3, label="subreflector (ellipse)" if sg == 1 else None)
                P = g.P
                ax.plot([sg * 0, sg * P["P3"][0], sg * P["P2"][0]], [0, P["P3"][1], P["P2"][1]], color="tab:red", lw=1)
                ax.plot([0, sg * P["P4"][0], sg * P["P1"][0]], [0, P["P4"][1], P["P1"][1]], color="tab:red", lw=1, ls="--")
            ax.plot([-g.r_hole, g.r_hole], [g.P["P6"][1]] * 2, "s", color="tab:purple", label="ring focus")
            ax.plot([0, 0], [g.z1 - 0.1 * g.D, g.P["P4"][1] * 1.6], ":", color="0.5")
            ax.set_title(f"D = {g.D * 100:.1f} cm, hole = sub diameter {2 * g.r_hole * 100:.2f} cm, v = "
                         f"{np.degrees(g.half_angle):.1f} deg\nred: centre ray to main rim; dashed: sub-rim ray to hole "
                         f"edge", fontsize=10)
        else:
            x = np.linspace(g.x0 - g.R, g.x0 + g.R, 400)
            ax.plot(x, x * x / (4 * g.F), color="tab:orange", lw=3, label="main reflector")
            ax.plot([0, 0], [0, g.F * 1.35], ":", color="0.5")
            if g.a_hole > 0:
                xb = np.linspace(-g.a_hole, g.a_hole, 50)
                ax.plot(xb, xb * xb / (4 * g.F), color=INK, lw=3, label="blocked")
            if getattr(g, "feed_shift", 0) > 0:
                ax.plot([0], [g.F], "s", color="tab:purple", label="focus")
        if isinstance(g, RingFocusGeometry):
            pass
        elif isinstance(g, DualGeometry):
            xs = np.linspace(-g.sub_R, g.sub_R, 200)
            ax.plot(xs, g.sub_profile(xs)[0], color="tab:green", lw=3, label="subreflector")
            zp = g.sub_profile(g.sub_R)[0]
            zr = g.R ** 2 / (4 * g.F)
            for sg in (-1, 1):
                ax.plot([fx, sg * g.sub_R], [fz, zp], color="tab:red", lw=1)
                ax.plot([sg * g.sub_R, sg * g.R], [zp, zr], color="tab:red", lw=1, ls="--")
            ax.plot([0], [g.F], "s", color="tab:purple", label="paraboloid focus F1")
            ax.set_title(f"D = {g.D * 100:.1f} cm, sub rim radius = {g.sub_R * 100:.2f} cm, feed half-angle = "
                         f"{np.degrees(g.half_angle):.2f} deg, eccentricity {g.e:g}")
        else:
            for xe in (g.x0 - g.R, g.x0 + g.R):
                ax.plot([fx, xe], [fz, xe * xe / (4 * g.F)], color="tab:red", lw=1)
            ax.set_title(f"D = {g.D * 100:.1f} cm, F = {g.F * 100:.1f} cm, half-angle = "
                         f"{np.degrees(g.half_angle):.2f} deg, offset = {g.x0 * 100:.1f} cm")
        L = (0.28 * g.F + 0.1 * g.D) if not isinstance(g, RingFocusGeometry) else 0.08 * g.D
        ax.annotate("", xy=(fx + L * g.zf[0], fz + L * g.zf[2]), xytext=(fx, fz),
                    arrowprops=dict(arrowstyle="->", color="tab:blue", lw=2))
        ax.plot([fx], [fz], "o", color="tab:blue", label="feed")
        ax.set_aspect("equal", adjustable="datalim")
        ax.set_xlabel("x (m)")
        ax.set_ylabel("z (m)")
        ax.grid(True, alpha=0.4)
        ax.legend(loc="upper right")
        canvas.draw()

    def draw_feed(self) -> None:
        try:
            g = self.make_geometry(self.read_params())
        except ValueError:
            return
        fig, canvas = self.figs["Feed"]
        fig.clear()
        ax = fig.add_subplot(111)
        th = np.linspace(0, 180, 721)
        ax.plot(th, g.feed_gain_dbi(th), "k")
        ax.axvline(np.degrees(g.half_angle), color="tab:red", ls="--",
                   label="subreflector edge angle" if isinstance(g, (DualGeometry, RingFocusGeometry)) else "reflector edge angle")
        ax.axhline(g.feed_gain_dbi(0.0) - g.p.taper_db, color="0.6", ls=":")
        ax.set_ylim(g.feed_gain_dbi(0.0) - 60, g.feed_gain_dbi(0.0) + 3)
        ax.set_xlabel("angle from feed axis (deg)")
        ax.set_ylabel("feed gain (dBi)")
        ax.set_title(f"{g.p.feed_type} feed, peak {g.feed_gain_dbi(0.0):.2f} dBi")
        ax.grid(True, alpha=0.4)
        ax.legend()
        canvas.draw()

    def color(self, name: str) -> str:
        """Colour by method / case, independent of which of them were run."""
        order = ["PO", "MoM"] if not self.is_dual else list(case_labels(self.results[name].geom.p).values())
        return PALETTE[order.index(name)]

    def draw_pattern(self) -> None:
        if not self.results:
            return
        fig, canvas = self.figs["Pattern"]
        fig.clear()
        ax = fig.add_subplot(111)
        peak = max(r.peak_dbi for r in self.results.values())
        styles = set()
        for name, r in self.results.items():
            col = self.color(name)
            ax.plot(r.theta, r.co_dbi, color=col, lw=1.2, label=name)
            if self.show_cx.get() and r.cx_peak_dbi > r.peak_dbi - 150:      # skip identically-zero cross-pol
                ax.plot(r.theta, r.cx_dbi, color=col, lw=0.9, ls="--", alpha=0.7)
                styles.add("cx")
            if self.show_total.get():
                ax.plot(r.theta, r.total_dbi, color=col, lw=0.9, ls=":")
                styles.add("total")
        if "cx" in styles:
            ax.plot([], [], color=MUTED, lw=0.9, ls="--", label="dashed: cross-polar")
        if "total" in styles:
            ax.plot([], [], color=MUTED, lw=0.9, ls=":", label="dotted: total |E|")
        r0 = next(iter(self.results.values()))
        ax.set_ylim(max(peak - (75 if self.is_dual else 90), -60), peak + 5)
        ax.set_xlim(r0.theta[0], r0.theta[-1])
        ax.set_xlabel("theta (deg)")
        ax.set_ylabel("gain (dBi)")
        ax.set_title(f"Radiation pattern, phi = {r0.geom.p.phi_deg:g} deg")
        ax.grid(True, alpha=0.3)
        ax.legend(loc="upper right", fontsize=8)
        fig.tight_layout()
        canvas.draw()

    def show_results(self) -> None:
        any_r = next(iter(self.results.values()))
        g = any_r.geom
        dual = isinstance(g, (DualGeometry, RingFocusGeometry))
        ring = isinstance(g, RingFocusGeometry)
        lines = [
            "Ring focus reflector (Gregorian)" if ring else "Dual reflector (Cassegrain)" if dual else "Single reflector",
            "=" * 58,
            f"Frequency                 {g.p.freq_ghz:g} GHz   (lambda = {g.lam * 1000:.3f} mm)",
            f"Main diameter             {g.D * 100:g} cm  = {g.D / g.lam:.2f} lambda",
            f"Main f/D                  {g.p.f_over_d:g}   (F = {g.F * 100:.2f} cm)",
        ]
        if ring:
            lines += [f"Ring focus (Gregorian)    hole radius = sub radius = {g.r_hole * 100:.2f} cm, "
                      f"sub tip at {g.sub_tip_z * 100:.2f} cm",
                      f"Feed seen under           {np.degrees(g.half_angle):.2f} deg half-angle (v)"]
        elif dual:
            lines += [f"Subreflector              e = {g.e:g}, foci distance {2 * g.c * 100:.1f} cm, "
                      f"rim radius {g.sub_R * 100:.2f} cm",
                      f"Feed seen under           {np.degrees(g.half_angle):.2f} deg half-angle"]
        else:
            lines.append(f"Offset / D                {g.p.offset_rel:g}")
            if g.a_hole > 0:
                lines.append(f"Central blockage          {g.p.blockage_cm:g} cm diameter")
            if g.feed_shift > 0:
                lines.append(f"Feed displacement         ({g.p.feed_dx_cm:g}, {g.p.feed_dy_cm:g}, {g.p.feed_dz_cm:g}) cm")
        lines += [f"Feed                      {g.p.feed_type}, {g.p.taper_db:g} dB taper at "
                  f"{np.degrees(g.taper_angle):.2f} deg",
                  f"Cut                       phi = {g.p.phi_deg:g} deg, {len(any_r.theta)} points"]
        base = next(iter(self.results.values()))
        for name, r in self.results.items():
            ex = f"{r.hpbw_deg:.3f} deg" if r.hpbw_deg is not None else "n/a"
            sl = f"{r.first_sll_db:.1f} dB" if r.first_sll_db is not None else "n/a"
            ms = f"{r.max_sll_db:.1f} dB" if r.max_sll_db is not None else "n/a"
            cx = (f"{r.cx_peak_dbi:.1f} dBi" if r.cx_peak_dbi > r.peak_dbi - 150
                  else "zero by symmetry in this cut (try phi = 45)")
            lines += ["", f"--- {name} " + "-" * max(2, 52 - len(name)),
                      f"Peak gain (co-pol)        {r.peak_dbi:.2f} dBi  at theta = {round(r.peak_theta, 3) + 0.0:.3f} deg",
                      f"Aperture efficiency       {r.efficiency * 100:.1f} %   (vs (pi D/lambda)^2)"]
            if r.ruze_loss_db > 0:
                lines.append(f"Gain with surface error   {r.net_gain_dbi:.2f} dBi  (Ruze loss {r.ruze_loss_db:.2f} dB, "
                             f"{g.p.surface_rms_mm:g} mm rms)")
            if dual and r is not base:
                lines.append(f"Change vs first case      {r.peak_dbi - base.peak_dbi:+.2f} dB")
            lines += [f"{'Subreflector spillover' if dual else 'Reflector spillover':26s}"
                      f"{r.spillover_loss_db:.2f} dB   (efficiency {r.spillover_eff * 100:.1f} %)",
                      f"Half-power beamwidth      {ex}",
                      f"First / highest sidelobe  {sl} / {ms} rel. to peak",
                      f"Max cross-pol, front half {cx}"]
            if r.n_unknowns:
                lines.append(f"MoM mesh                  {r.n_unknowns} unknowns, "
                             f"{g.p.mom_seg_per_lambda:g} segments/lambda")
            elif r.n_rho:
                acc = f"accuracy {g.p.field_accuracy_db:g} dB" if g.p.auto_converge else "set manually"
                lines.append(f"PO grid                   {r.n_rho} rings, "
                             + (f"n_phi = {r.n_phi}" if r.n_phi else "azimuth in closed form") + f", {acc}")
            lines.append(f"Elapsed                   {r.elapsed_s:.1f} s")
            lines += [f"Warning: {w}" for w in r.warnings]
        if "PO" in self.results and "MoM" in self.results:
            a, b = self.results["PO"], self.results["MoM"]
            ea, eb = 10 ** (a.co_dbi / 20), 10 ** (b.co_dbi / 20)
            lines += ["", "--- PO vs MoM " + "-" * 44,
                      f"Peak gain difference      {a.peak_dbi - b.peak_dbi:+.3f} dB  (PO - MoM)",
                      f"Max |E_PO - E_MoM| / peak {20 * np.log10(np.abs(ea - eb).max() / eb.max()):.1f} dB"]
        lines += ["", "Gain is referred to the power radiated by the feed (spillover included).",
                  "No struts; GO uses reflected rays only (no GTD)."]
        self.text.delete("1.0", tk.END)
        self.text.insert("1.0", "\n".join(lines))

    # ---------------------------------------------------------------- run / worker
    def busy(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def start(self, job) -> None:
        """Run job(say, post) in a thread; post(kind, payload) hands results to the window."""
        self.done_text = "Done"
        self.run_id += 1
        self.stop = stop = threading.Event()
        self.stop_btn.config(command=stop.set)
        run = self.run_id
        post = lambda kind, payload=None: self.queue.put((run, kind, payload))

        def say(text):
            if stop.is_set():
                raise Stopped
            post("status", text)

        def work():
            try:
                job(say, post)
                post("done")
            except Stopped:
                post("stopped")
            except Exception as exc:  # report to the GUI thread
                post("error", exc)

        for b in (self.run_btn, self.design_btn, self.sweep_btn):
            b.state(["disabled"])
        self.stop_btn.state(["!disabled"])
        self.progress.start(12)
        self.status.config(text="Running ...")
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def idle(self, text: str) -> None:
        self.progress.stop()
        for b in (self.run_btn, self.design_btn, self.sweep_btn):
            b.state(["!disabled"])
        self.stop_btn.state(["disabled"])
        self.status.config(text=text)

    def on_run(self) -> None:
        if self.busy():
            return
        try:
            p = self.read_params()
            g = self.make_geometry(p)
        except ValueError as e:
            messagebox.showerror("Invalid input", str(e))
            return
        dual = isinstance(p, DualParams)
        methods = [] if dual else {"PO": ["PO"], "MoM (BoR)": ["MoM"], "PO + MoM": ["PO", "MoM"]}[self.method.get()]
        if "MoM" in methods and not g.symmetric:
            messagebox.showerror("MoM", "The BoR MoM needs a rotationally symmetric system (offset = 0, feed on the "
                                        "axis). Use PO for offset reflectors and laterally displaced feeds.")
            return
        self.draw_geometry()
        self.draw_feed()
        self.results = {}

        def job(say, post):
            if dual:
                for r in run_dual(p, progress=say).values():
                    post("result", r)
            for m in methods:
                post("result", (run_po if m == "PO" else run_mom)(p, progress=lambda s: say(f"{m}: {s}")))

        self.start(job)

    def handle(self, kind: str, payload) -> None:
        if kind == "status":
            self.status.config(text=str(payload))
        elif kind == "result":
            self.results[payload.method] = payload
            self.draw_pattern()
            self.show_results()
            self.nb.select(self.tab_index("Pattern"))
            self.done_text = "Done: " + ", ".join(f"{n} {r.peak_dbi:.2f} dBi" for n, r in self.results.items())
        elif kind == "design":
            self.show_design(*payload)
        elif kind == "sweep":
            self.show_sweep(*payload)
        elif kind == "error":
            self.idle("Error")
            messagebox.showerror("Run failed", str(payload))
        else:
            self.idle("Stopped" if kind == "stopped" else self.done_text)

    def poll(self) -> None:
        try:
            while True:
                run, kind, payload = self.queue.get_nowait()
                if run == self.run_id:
                    self.handle(kind, payload)
        except queue.Empty:
            pass
        finally:                                      # keep polling even if a drawing call fails
            self.after(100, self.poll)

    def save_stl(self) -> None:
        try:
            g = self.make_geometry(self.read_params())
        except ValueError as e:
            messagebox.showerror("Invalid input", str(e))
            return
        t = simpledialog.askfloat("Export STL", "Reflector thickness (mm), added behind the reflecting surface:",
                                  initialvalue=2.0, minvalue=0.001, parent=self)
        path = t and filedialog.asksaveasfilename(defaultextension=".stl", filetypes=[("STL, mm", "*.stl")])
        if path:
            self.status.config(text="Saved " + ", ".join(export_stl(g, path, t)))

    def save_sweep(self) -> None:
        if self.sweep_data is None:
            messagebox.showinfo("Nothing to save", "Run a sweep first.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if path:
            label, d = self.sweep_data
            with open(path, "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow([label] + list(d)[1:])
                w.writerows(zip(*d.values()))

    def save_csv(self) -> None:
        if not self.results:
            messagebox.showinfo("Nothing to save", "Run the analysis first.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if path:
            names = list(self.results)
            theta = self.results[names[0]].theta
            with open(path, "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["theta_deg"] + [f"{n}_{c}_dBi" for n in names for c in ("co", "cx", "total")])
                cols = [theta] + [getattr(self.results[n], a) for n in names
                                  for a in ("co_dbi", "cx_dbi", "total_dbi")]
                w.writerows(zip(*cols))


if __name__ == "__main__":
    App().mainloop()
