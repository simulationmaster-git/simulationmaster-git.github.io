"""
Reflector antenna analysis GUI (Tkinter + Matplotlib).

    python reflector_gui.py

Left:  the reflector geometry (frequency, diameter, f/D, offset), a feed model, the far-field cut and
       the integration settings, plus an Info box (D/lambda, half-angle subtended at the feed, ...).
Right: Geometry (side view), Pattern (co/cx cut), Feed pattern and Results tabs.

The calculation runs in a worker thread so the window stays responsive.
Engines: po_reflector.py (physical optics), mom_reflector.py (method of moments, body-of-revolution
EFIE; symmetric reflectors only) and dual_reflector.py (Cassegrain and ring-focus systems: PO chain,
blockage, PO iterations, GO, BoR-MoM).
System = single reflector (PO / MoM / both), dual reflector (Cassegrain) or ring-focus reflector
(Gregorian); the patterns of the selected cases are overlaid.  See README.md for the references.
"""
from __future__ import annotations

import csv
import dataclasses
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from dual_reflector import (CASES, DualGeometry, DualParams, RingFocusGeometry, RingFocusParams, case_labels,
                            run_dual)
from mom_reflector import run_mom
from po_reflector import FEED_TYPES, Geometry, ReflectorParams, Result, run_po

# (group, label, ReflectorParams field, caster)
FIELDS = [
    ("Reflector", "Frequency (GHz)", "freq_ghz", float),
    ("Reflector", "Reflector diameter (cm)", "diameter_cm", float),
    ("Reflector", "Reflector f/D", "f_over_d", float),
    ("Reflector", "Reflector offset / diameter", "offset_rel", float),
    ("Feed", "Edge taper (dB)", "taper_db", float),
    ("Feed", "Taper angle (deg, 0 = reflector edge)", "taper_angle_deg", float),
    ("Far-field cut", "phi (deg)", "phi_deg", float),
    ("Far-field cut", "theta start (deg)", "theta_start_deg", float),
    ("Far-field cut", "theta stop (deg)", "theta_stop_deg", float),
    ("Far-field cut", "Number of points", "n_points", int),
    ("PO integration", "Field accuracy (dB)", "field_accuracy_db", float),
    ("PO integration", "Radial points n_rho (manual)", "n_rho", int),
    ("PO integration", "Azimuthal points n_phi (manual)", "n_phi", int),
    ("PO integration", "MoM segments per wavelength", "mom_seg_per_lambda", float),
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
    SYSTEMS[0]: dict(freq_ghz=30, diameter_cm=50, f_over_d=0.5, offset_rel=0, taper_db=12, taper_angle_deg=0,
                     phi_deg=0, theta_start_deg=-180, theta_stop_deg=180, n_points=3601),
    SYSTEMS[1]: dict(freq_ghz=29.9792458, diameter_cm=50, f_over_d=0.5, offset_rel=0, taper_db=12,
                     taper_angle_deg=0, phi_deg=0, theta_start_deg=0, theta_stop_deg=45, n_points=451,
                     ecc=3.0, foci_rel=0.6, po_iterations=5),
    SYSTEMS[2]: dict(freq_ghz=30, diameter_cm=40, f_over_d=0.3, offset_rel=0, taper_db=12, taper_angle_deg=0,
                     phi_deg=0, theta_start_deg=0, theta_stop_deg=20, n_points=401, po_iterations=4,
                     sub_diameter_cm=5.0, sub_half_angle_deg=30.0),
}
PALETTE = ["k", "tab:red", "tab:green", "tab:blue", "tab:purple", "tab:orange", "tab:brown"]
GROUP_ORDER = ["System", "Reflector", "Dual reflector", "Ring focus reflector", "Feed", "Far-field cut", "PO integration",
               "Method", "Cases"]
METHODS = ["PO", "MoM (BoR)", "PO + MoM"]


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Reflector antenna - Physical Optics / Method of Moments")
        self.geometry("1400x860")
        self.results: dict[str, Result] = {}
        self.queue: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None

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
        canvas_l = tk.Canvas(outer, width=330, highlightthickness=0)
        scroll = ttk.Scrollbar(outer, orient="vertical", command=canvas_l.yview)
        left = ttk.Frame(canvas_l, padding=8)
        left.bind("<Configure>", lambda e: canvas_l.configure(scrollregion=canvas_l.bbox("all")))
        canvas_l.create_window((0, 0), window=left, anchor="nw")
        canvas_l.configure(yscrollcommand=scroll.set)
        canvas_l.pack(side=tk.LEFT, fill=tk.Y)
        scroll.pack(side=tk.LEFT, fill=tk.Y)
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
                     width=12).grid(row=0, column=1, padx=4, pady=1)
        rows["Feed"] = 1
        for i, name in enumerate(METHODS):
            ttk.Radiobutton(self.group_frames["Method"], text=name, value=name, variable=self.method
                            ).grid(row=i, column=0, sticky="w")
        labels = case_labels(DualParams())
        for i, c in enumerate(CASES):
            ttk.Checkbutton(self.group_frames["Cases"], text=labels[c], variable=self.case_vars[c]
                            ).grid(row=i, column=0, sticky="w")

        defaults = DualParams()
        for group, label, field, _ in FIELDS + DUAL_FIELDS + RING_FIELDS:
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
        ttk.Checkbutton(feedf, text="Add direct feed field to far field", variable=self.add_feed
                        ).grid(row=rows["Feed"], column=0, columnspan=2, sticky="w")
        po = self.group_frames["PO integration"]
        ttk.Checkbutton(po, text="Automatic convergence", variable=self.auto_conv, command=self.toggle_auto
                        ).grid(row=rows["PO integration"], column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(po, text="Thin phi points near centre", variable=self.thinning
                        ).grid(row=rows["PO integration"] + 1, column=0, columnspan=2, sticky="w")
        self.feed_type.trace_add("write", lambda *_: self.update_info())

        info = ttk.LabelFrame(left, text="Info", padding=6)
        self.info = ttk.Label(info, text="", justify="left")
        self.info.pack(anchor="w")
        btns = ttk.Frame(left)
        self.run_btn = ttk.Button(btns, text="Run", command=self.on_run)
        self.run_btn.pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Preview geometry", command=self.draw_geometry).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Load example for this system", command=self.load_example
                   ).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Save pattern CSV...", command=self.save_csv).pack(fill=tk.X, pady=2)
        self.progress = ttk.Progressbar(btns, mode="indeterminate")
        self.progress.pack(fill=tk.X, pady=2)
        self.status = ttk.Label(btns, text="Ready", wraplength=290)
        self.status.pack(anchor="w")
        self.info_frame, self.btn_frame = info, btns

        nb = ttk.Notebook(right)
        nb.pack(fill=tk.BOTH, expand=True)
        self.figs = {}
        for name in ("Geometry", "Pattern", "Feed"):
            tab = ttk.Frame(nb)
            nb.add(tab, text=name)
            fig = Figure(figsize=(8, 5), dpi=100)
            canvas = FigureCanvasTkAgg(fig, master=tab)
            canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
            NavigationToolbar2Tk(canvas, tab).update()
            if name == "Pattern":
                opts = ttk.Frame(tab)
                opts.pack(fill=tk.X)
                ttk.Checkbutton(opts, text="Cross-pol", variable=self.show_cx, command=self.draw_pattern
                                ).pack(side=tk.LEFT, padx=6)
                ttk.Checkbutton(opts, text="Total |E|", variable=self.show_total, command=self.draw_pattern
                                ).pack(side=tk.LEFT, padx=6)
            self.figs[name] = (fig, canvas)
        res_tab = ttk.Frame(nb)
        nb.add(res_tab, text="Results")
        self.text = tk.Text(res_tab, font=("Consolas", 11), wrap="none")
        self.text.pack(fill=tk.BOTH, expand=True)
        self.nb = nb

        self.toggle_auto()
        self.layout()
        self.update_info()
        self.draw_geometry()
        self.draw_feed()
        self.after(100, self.poll)

    # ---------------------------------------------------------------- layout / system
    @property
    def is_dual(self) -> bool:                       # any two-reflector system
        return self.system.get() != SYSTEMS[0]

    @property
    def is_ring(self) -> bool:
        return self.system.get() == SYSTEMS[2]

    def layout(self) -> None:
        for f in list(self.group_frames.values()) + [self.info_frame, self.btn_frame]:
            f.pack_forget()
        hidden = ({"Method", "Ring focus reflector"} if self.system.get() == SYSTEMS[1] else
                  {"Method", "Dual reflector"} if self.is_ring else
                  {"Dual reflector", "Ring focus reflector", "Cases"})
        if self.is_ring:                              # the ring-focus main reflector already has its hole
            self.case_vars["hole"].set(False)
        for g in GROUP_ORDER:
            if g not in hidden:
                self.group_frames[g].pack(fill=tk.X, pady=3)
        self.info_frame.pack(fill=tk.X, pady=3)
        self.btn_frame.pack(fill=tk.X, pady=6)

    def on_system_change(self) -> None:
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
        extra = RING_FIELDS if self.is_ring else DUAL_FIELDS if self.is_dual else []
        for _, label, field, cast in FIELDS + extra:
            t = self.vars[field].get().strip()
            try:
                vals[field] = cast(float(t)) if cast is int else cast(t)
            except ValueError:
                raise ValueError(f"'{label}': '{t}' is not a valid number") from None
        common = dict(feed_type=self.feed_type.get(), add_feed_field=self.add_feed.get(),
                      auto_converge=self.auto_conv.get(), thinning=self.thinning.get(), **vals)
        if self.is_dual:
            cases = tuple(c for c in CASES if self.case_vars[c].get())
            if not cases:
                raise ValueError("Select at least one case")
            p = (RingFocusParams if self.is_ring else DualParams)(cases=cases, **common)
            if not self.is_ring and (p.ecc <= 1 or p.foci_rel <= 0):
                raise ValueError("Eccentricity must be > 1 and the foci distance positive")
            if abs(p.offset_rel) > 1e-12:
                raise ValueError("The dual reflector is rotationally symmetric (offset must be 0)")
        else:
            p = ReflectorParams(**common)
        if p.freq_ghz <= 0 or p.diameter_cm <= 0 or p.f_over_d <= 0:
            raise ValueError("Frequency, diameter and f/D must be positive")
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
        except Exception:
            txt = "(invalid input)"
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
        fx, fz = g.focus[0], g.focus[2]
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
                         f"{np.degrees(g.half_angle):.1f} deg  (red: centre ray -> main rim; dashed: sub-rim ray -> hole edge)")
        else:
            x = np.linspace(g.x0 - g.R, g.x0 + g.R, 400)
            ax.plot(x, x * x / (4 * g.F), color="tab:orange", lw=3, label="main reflector")
            ax.plot([0, 0], [0, g.F * 1.35], ":", color="0.5")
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

    def draw_pattern(self) -> None:
        if not self.results:
            return
        fig, canvas = self.figs["Pattern"]
        fig.clear()
        ax = fig.add_subplot(111)
        peak = max(r.peak_dbi for r in self.results.values())
        for i, (name, r) in enumerate(self.results.items()):
            col = PALETTE[i % len(PALETTE)]
            ax.plot(r.theta, r.co_dbi, color=col, lw=0.9, label=f"{name}  E_co")
            if self.show_cx.get() and r.cx_peak_dbi > r.peak_dbi - 150:      # skip identically-zero cross-pol
                ax.plot(r.theta, r.cx_dbi, color=col, lw=0.7, ls="--", alpha=0.5, label=f"{name}  E_cx")
            if self.show_total.get():
                ax.plot(r.theta, r.total_dbi, color=col, lw=0.6, ls=":", label=f"{name}  |E|")
        r0 = next(iter(self.results.values()))
        ax.plot([r0.peak_theta], [r0.peak_dbi], "x", color="tab:blue", ms=9)
        ax.set_ylim(-30 if self.is_dual else max(peak - 90, -60), peak + 5)
        ax.set_xlim(r0.theta[0], r0.theta[-1])
        ax.set_xlabel("theta (deg)")
        ax.set_ylabel("Amplitude (dBi)")
        ax.set_title(f"cut -> Radiation Pattern (phi = {r0.geom.p.phi_deg:g} deg)")
        ax.grid(True, alpha=0.4)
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
        lines += [f"Feed                      {g.p.feed_type}, {g.p.taper_db:g} dB taper at "
                  f"{np.degrees(g.taper_angle):.2f} deg",
                  f"Cut                       phi = {g.p.phi_deg:g} deg, {len(any_r.theta)} points"]
        base = next(iter(self.results.values()))
        for name, r in self.results.items():
            ex = f"{r.hpbw_deg:.3f} deg" if r.hpbw_deg is not None else "n/a"
            sl = f"{r.first_sll_db:.1f} dB" if r.first_sll_db is not None else "n/a"
            cx = (f"{r.cx_peak_dbi:.1f} dBi" if r.cx_peak_dbi > r.peak_dbi - 150
                  else "negligible (zero by symmetry in this cut)")
            lines += ["", f"--- {name} " + "-" * max(2, 52 - len(name)),
                      f"Peak gain (co-pol)        {r.peak_dbi:.2f} dBi  at theta = {r.peak_theta:.3f} deg",
                      f"Aperture efficiency       {r.efficiency * 100:.1f} %   (vs (pi D/lambda)^2)"]
            if dual and r is not base:
                lines.append(f"Change vs first case      {r.peak_dbi - base.peak_dbi:+.2f} dB")
            lines += [f"{'Subreflector' if dual else 'Reflector'} spillover  "
                      f"{r.spillover_loss_db:.2f} dB   (efficiency {r.spillover_eff * 100:.1f} %)",
                      f"Half-power beamwidth      {ex}",
                      f"First sidelobe            {sl} rel. to peak",
                      f"Max cross-pol in cut      {cx}"]
            if r.n_unknowns:
                lines.append(f"MoM mesh                  {r.n_unknowns} unknowns, "
                             f"{g.p.mom_seg_per_lambda:g} segments/lambda")
            elif r.n_rho:
                lines.append(f"PO grid                   n_rho = {r.n_rho}, n_phi = {r.n_phi}, accuracy "
                             f"{g.p.field_accuracy_db:g} dB ({'auto' if g.p.auto_converge else 'manual'})")
            lines.append(f"Elapsed                   {r.elapsed_s:.1f} s")
        if "PO" in self.results and "MoM" in self.results:
            a, b = self.results["PO"], self.results["MoM"]
            ea, eb = 10 ** (a.co_dbi / 20), 10 ** (b.co_dbi / 20)
            lines += ["", "--- PO vs MoM " + "-" * 44,
                      f"Peak gain difference      {a.peak_dbi - b.peak_dbi:+.3f} dB  (PO - MoM)",
                      f"Max |E_PO - E_MoM| / peak {20 * np.log10(np.abs(ea - eb).max() / eb.max()):.1f} dB"]
        lines += ["", "Gain is referred to the power radiated by the feed (spillover included).",
                  "No feed/strut blockage in the single reflector; GO uses reflected rays only (no GTD)."]
        self.text.delete("1.0", tk.END)
        self.text.insert("1.0", "\n".join(lines))

    # ---------------------------------------------------------------- run / worker
    def on_run(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        try:
            p = self.read_params()
            self.make_geometry(p)
        except ValueError as e:
            messagebox.showerror("Invalid input", str(e))
            return
        dual = isinstance(p, DualParams)
        methods = [] if dual else {"PO": ["PO"], "MoM (BoR)": ["MoM"], "PO + MoM": ["PO", "MoM"]}[self.method.get()]
        if "MoM" in methods and abs(p.offset_rel) > 1e-12:
            messagebox.showerror("MoM", "The BoR MoM needs a rotationally symmetric reflector "
                                        "(offset = 0). Use PO for offset reflectors.")
            return
        self.draw_geometry()
        self.draw_feed()
        self.results = {}
        self.run_btn.state(["disabled"])
        self.progress.start(12)
        self.status.config(text="Running ...")

        def work():
            try:
                if dual:
                    for r in run_dual(p, progress=lambda s: self.queue.put(("status", s))).values():
                        self.queue.put(("result", r))
                else:
                    for m in methods:
                        cb = lambda s, m=m: self.queue.put(("status", f"{m}: {s}"))
                        res = run_po(p, progress=cb) if m == "PO" else run_mom(p, progress=cb)
                        self.queue.put(("result", res))
                self.queue.put(("done", None))
            except Exception as exc:  # report to the GUI thread
                self.queue.put(("error", exc))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def poll(self) -> None:
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "status":
                    self.status.config(text=str(payload))
                elif kind == "result":
                    self.results[payload.method] = payload
                    self.draw_pattern()
                    self.show_results()
                    self.nb.select(1)
                else:
                    self.progress.stop()
                    self.run_btn.state(["!disabled"])
                    if kind == "done":
                        self.status.config(text="Done: " + ", ".join(
                            f"{n} {r.peak_dbi:.2f} dBi" for n, r in self.results.items()))
                    else:
                        self.status.config(text="Error")
                        messagebox.showerror("Run failed", str(payload))
        except queue.Empty:
            pass
        self.after(100, self.poll)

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
