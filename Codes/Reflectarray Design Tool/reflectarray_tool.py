#!/usr/bin/env python3
"""
reflectarray_tool.py - design tool for printed reflectarrays: window and command line.

    python reflectarray_tool.py                                   opens the window
    python reflectarray_tool.py --out array --png array.png       default design from the command line, all files
    python reflectarray_tool.py --data-file data2.txt --theta-deg 20   element data from a file, as in the MATLAB version
    python reflectarray_tool.py -h                                all options

Needs numpy and matplotlib.  The window also needs Tkinter.
"""
from __future__ import annotations

import argparse
import dataclasses
import math
import os
import queue
import sys
import threading

import numpy as np

import reflectarray as ra
import reflectarray_export as ex
from reflectarray import ElementData, Reflectarray, Settings
from unit_cell import ELEMENTS, RATIO, RATIO_TEXT, outline

INK, A, B, G = "#17262E", "#1C6E8C", "#C8641B", "#7A8A93"
# label, setting
APERTURE = [("Frequency (GHz)", "freq_ghz"), ("Width or diameter (mm)", "width_mm"), ("Height (mm)", "height_mm"), ("Cell x (mm)", "cell_x_mm"), ("Cell y (mm)", "cell_y_mm")]
FEED = [("Feed x (mm)", "feed_x_mm"), ("Feed y (mm)", "feed_y_mm"), ("Feed z (mm)", "feed_z_mm"), ("Aim x (mm)", "aim_x_mm"), ("Aim y (mm)", "aim_y_mm")]
ELEMENT = [("Permittivity", "eps_r"), ("Loss tangent", "tan_d"), ("Board (mm)", "h_mm"), ("Foam (mm)", "foam_mm"), ("Foam permittivity", "foam_eps"), ("Copper (um)", "copper_um")]
LIMITS = [("Smallest size (mm, 0 = auto)", "size_min_mm"), ("Largest size (mm, 0 = auto)", "size_max_mm"), ("Smallest gap (mm)", "gap_mm"), ("Round sizes to (mm)", "step_mm"), ("Phase bits (0 = any phase)", "bits"),
          ("Etching error (mm)", "etch_mm")]
ELEMENT_KEYS = ("freq_ghz", "cell_x_mm", "cell_y_mm", "element", "ratio", "eps_r", "tan_d", "h_mm", "foam_mm", "foam_eps", "sigma", "size_min_mm", "size_max_mm", "gap_mm", "oblique")
OBLIQUE_KEYS = ("shape", "width_mm", "height_mm", "feed_x_mm", "feed_y_mm", "feed_z_mm")


def element_key(s: Settings) -> tuple:
    return tuple(getattr(s, k) for k in ELEMENT_KEYS + (OBLIQUE_KEYS if s.oblique else ()))


# --------------------------------------------------------------------------- #
# pictures
# --------------------------------------------------------------------------- #
def _clean(ax, grid=True):
    for q in ("top", "right"):
        ax.spines[q].set_visible(False)
    if grid:
        ax.grid(True, lw=0.5, color="#DDE3E6"); ax.set_axisbelow(True)


def plot_geometry(fig, a: Reflectarray) -> None:
    fig.clear(); s = a.s; ax = fig.add_subplot(121, projection="3d"); P = ex.board(a); f = a.feed.r; w = max(s.width_mm, s.size_y)
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    ax.add_collection3d(Poly3DCollection([np.c_[P, np.zeros(len(P))]], fc="#C9D6DB", ec=INK, lw=0.8, alpha=0.9))
    c = np.array([s.aim_x_mm, s.aim_y_mm, 0.0]); ax.plot(*np.c_[f, c], color=B, lw=1.2, ls="--"); ax.scatter(*f, color=B, s=45, depthshade=False)
    ax.text(*(f + [0.07 * w, 0, 0]), "feed", color=B, ha="left", va="center")
    L = 0.9 * w
    for i, (t, p, _) in enumerate(s.beams):
        d = ra.direction(t, p) * L; ax.quiver(0, 0, 0, *d, color=A, lw=2, arrow_length_ratio=0.08)
        ax.text(*(1.06 * d), "beam" if len(s.beams) == 1 else f"beam {i + 1}", color=A, ha="center")
    e = 0.68 * w
    for v, n in (((e, 0, 0), "x"), ((0, e, 0), "y"), ((0, 0, e), "z")):
        ax.plot([0, v[0]], [0, v[1]], [0, v[2]], color=G, lw=0.9); ax.text(*(1.06 * np.array(v)), n, color=INK)
    m = max(w / 2, abs(f[0]), abs(f[1])) * 1.05; h = max(f[2], L) * 1.05; ax.set_xlim(-m, m); ax.set_ylim(-m, m); ax.set_zlim(0, h); ax.set_box_aspect((2 * m, 2 * m, h)); ax.set_axis_off(); ax.view_init(20, -62)
    ax.set_title("Surface, feed and beam", fontsize=11)
    ax = fig.add_subplot(122); ph = math.radians(s.phi_deg if abs(s.theta_deg) > 0.01 else (math.degrees(math.atan2(f[1], f[0])) if np.hypot(f[0], f[1]) > 1e-6 else 0.0)); u = np.array([math.cos(ph), math.sin(ph)])
    q = P @ u; ax.plot([q.min(), q.max()], [0, 0], color=INK, lw=4, solid_capstyle="butt"); fu = f[:2] @ u
    for v in (q.min(), 0.0, q.max()):
        ax.plot([fu, v], [f[2], 0], color=B, lw=1)
        for t, p, _ in s.beams:
            d = ra.direction(t, p); g = d[:2] @ u; ax.annotate("", (v + 0.55 * w * g, 0.55 * w * d[2]), (v, 0), arrowprops=dict(arrowstyle="->", color=A, lw=1.2))
    ax.plot(fu, f[2], "o", color=B, ms=8); ax.set_aspect("equal"); _clean(ax); ax.set_xlabel(f"distance along phi = {math.degrees(ph):.0f} deg (mm)"); ax.set_ylabel("z (mm)"); ax.set_title("Section through the beam", fontsize=11); ax.margins(0.08)
    fig.subplots_adjust(left=0.01, right=0.97, bottom=0.14, top=0.9, wspace=0.16)


def plot_element(fig, a: Reflectarray) -> None:
    fig.clear(); d = a.data; s = a.s
    if d is None:
        fig.text(0.5, 0.5, "No element data: press Calculate element or Get element data...", ha="center"); return
    ax = fig.add_subplot(121); ax.plot(d.sizes, d.phase, color=A, lw=2, marker="o" if len(d.sizes) < 70 else None, ms=3); _clean(ax); ax.set_xlabel("element size (mm)"); ax.set_ylabel("reflection phase (deg)")
    ax.set_title(f"Phase curve: range {d.range_deg:.0f} deg, up to {d.slope:.0f} deg per mm", fontsize=11)
    if d.s is not None:
        for k, (n, ls) in enumerate((("in the plane of incidence", "-"), ("across it", ":"))):
            ax.plot(d.sizes, np.degrees(np.unwrap(np.angle(d.s[:, -1, 0, k]))) + 360 * round((d.phase[0] - math.degrees(np.angle(d.s[0, -1, 0, k]))) / 360), color=B, lw=1.4, ls=ls, label=f"{d.thetas[-1]:.0f} deg of incidence, field {n}")
        ax.legend(frameon=False, fontsize=8)
    ax = fig.add_subplot(222); ax.plot(d.sizes, 20 * np.log10(np.maximum(d.amp, 1e-6)), color=A, lw=2); _clean(ax); ax.set_ylabel("reflection (dB)"); ax.set_title("Loss in board and metal", fontsize=11); lo = min(20 * np.log10(max(d.amp.min(), 1e-6)) * 1.15, -0.05); ax.set_ylim(lo, 0.02 * abs(lo))
    ax = fig.add_subplot(224); n = 5; r = s.ratio or RATIO[s.element]; cx = s.cell_x_mm; top = min(d.sizes[-1], cx)
    for i, z in enumerate(np.linspace(d.sizes[0], top, n)):
        _draw_loops(ax, [q + (i * 1.25 * cx, 0) for q in outline(s.element, z, r)]); ax.plot(i * 1.25 * cx + cx / 2 * np.array([-1, 1, 1, -1, -1]), cx / 2 * np.array([-1, -1, 1, 1, -1]), color=G, lw=0.7, ls="--"); ax.text(i * 1.25 * cx, -0.72 * cx, f"{z:.2f} mm", ha="center", fontsize=8)
    ax.set_aspect("equal"); ax.axis("off"); ax.set_title(f"{s.element} in its cell", fontsize=11); fig.tight_layout()


def _draw_loops(ax, loops, color=B):
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path
    v = np.concatenate([np.vstack([q, q[:1]]) for q in loops]); c = np.concatenate([[Path.MOVETO] + [Path.LINETO] * (len(q) - 1) + [Path.CLOSEPOLY] for q in loops]); ax.add_patch(PathPatch(Path(v, c), fc=color, ec="none"))


def plot_layout(fig, a: Reflectarray) -> None:
    from matplotlib.collections import PolyCollection, PatchCollection
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path
    fig.clear(); s = a.s; dx, dy = s.cell_x_mm, s.cell_y_mm; sq = lambda i: [(a.x[i] - dx / 2, a.y[i] - dy / 2), (a.x[i] + dx / 2, a.y[i] - dy / 2), (a.x[i] + dx / 2, a.y[i] + dy / 2), (a.x[i] - dx / 2, a.y[i] + dy / 2)]
    ax = fig.add_subplot(121); c = PolyCollection([sq(i) for i in range(len(a.x))], cmap="twilight", edgecolors="face", linewidths=0.2); c.set_array(a.required); c.set_clim(-180, 180); ax.add_collection(c)
    ax.set_title("Required phase (deg)", fontsize=11); fig.colorbar(c, ax=ax, ticks=[-180, -90, 0, 90, 180], shrink=0.75); bx = fig.add_subplot(122)
    if a.size is None:
        bx.text(0.5, 0.5, "no element data yet", ha="center", transform=bx.transAxes); bx.axis("off")
    elif len(a.x) <= 12000:
        r = s.ratio or RATIO[s.element]; P = []
        for i in range(len(a.x)):
            L = [q + (a.x[i], a.y[i]) for q in outline(s.element, a.size[i], r, 20)]
            P.append(PathPatch(Path(np.concatenate([np.vstack([q, q[:1]]) for q in L]), np.concatenate([[Path.MOVETO] + [Path.LINETO] * (len(q) - 1) + [Path.CLOSEPOLY] for q in L]))))
        bx.add_collection(PatchCollection(P, fc=B, ec="none")); bx.set_title(f"{len(a.x)} elements, {a.size.min():.2f} to {a.size.max():.2f} mm", fontsize=11)
    else:
        c = PolyCollection([sq(i) for i in range(len(a.x))], cmap="viridis", edgecolors="face", linewidths=0.2); c.set_array(a.size); bx.add_collection(c); fig.colorbar(c, ax=bx, shrink=0.75); bx.set_title("Element size (mm)", fontsize=11)
    B_ = ex.board(a); B_ = np.vstack([B_, B_[:1]])
    for q in (ax, bx):
        if q.axison:
            q.plot(B_[:, 0], B_[:, 1], color=INK, lw=0.8); q.set_aspect("equal"); q.set_xlabel("x (mm)"); q.set_ylabel("y (mm)"); q.margins(0.02)
    fig.tight_layout()


def plot_pattern(fig, a: Reflectarray, m: dict) -> None:
    fig.clear(); ax = fig.add_subplot(121); c = m["cuts"]; g = m["gain_dbi"]
    ax.plot(c[0][0], c[0][1], color=A, lw=1.8, label="plane of the beam (theta)"); ax.plot(c[1][0], c[1][1], color=B, lw=1.3, label="across, from the maximum"); x = np.maximum(c[0][2], c[1][2])
    if x.max() > g - 65:
        ax.plot(c[0][0], x, color=G, lw=1, ls=":", label="cross-polar")
    ax.set_ylim(g - 60, g + 5); ax.set_xlim(-90, 90); ax.set_xticks(range(-90, 91, 30)); _clean(ax); ax.set_xlabel("angle (deg)"); ax.set_ylabel("gain (dBi)"); ax.legend(frameon=False, fontsize=8, loc="upper right"); ax.set_title("Cuts through the beam", fontsize=11)
    ax = fig.add_subplot(122); q, co, _ = a.map(321); im = ax.pcolormesh(q, q, np.clip(co.T, g - 45, g), cmap="viridis", shading="auto", rasterized=True); fig.colorbar(im, ax=ax, shrink=0.75, label="gain (dBi)"); ax.set_aspect("equal")
    t = np.linspace(0, 2 * np.pi, 200)
    for r in (30, 60, 90):
        v = math.sin(math.radians(r)); ax.plot(v * np.cos(t), v * np.sin(t), color="white" if r < 90 else INK, lw=0.6, ls=":" if r < 90 else "-"); ax.text(v * 0.7071, v * 0.7071, f"{r}°", color="white" if r < 90 else INK, fontsize=7)
    ax.set_xlabel("sin θ cos φ"); ax.set_ylabel("sin θ sin φ"); ax.set_title("Co-polar gain, all directions", fontsize=11); fig.tight_layout()


def plot_band(fig, a, rows) -> None:
    fig.clear(); ax = fig.add_subplot(111); f = [r["freq"] for r in rows]; ax.plot(f, [r["gain_dbi"] for r in rows], color=A, lw=2, marker="o", ms=4, label="towards the wanted direction")
    ax.plot(f, [r["peak_dbi"] for r in rows], color=B, lw=1.2, ls="--", label="maximum of the beam"); b = ra.bandwidth(rows); _clean(ax)
    if b:
        ax.axvspan(*b, color=A, alpha=0.1, lw=0); ax.set_title(f"1 dB gain bandwidth {b[0]:.2f} to {b[1]:.2f} GHz ({(b[1] - b[0]) / a.s.freq_ghz * 100:.1f} %)", fontsize=11)
    else:
        ax.set_title("Gain over frequency (the 1 dB band is wider than the sweep)", fontsize=11)
    ax.set_xlabel("frequency (GHz)" + ("" if a.cell is not None else "     (element phase taken as constant: the real bandwidth is smaller)")); ax.set_ylabel("gain (dBi)"); ax.legend(frameon=False, loc="lower center"); fig.tight_layout()


def plot_distance(fig, a, rows) -> None:
    fig.clear(); ax = fig.add_subplot(111); d = np.array([r["distance"] for r in rows]); w = max(a.s.width_mm, a.s.size_y); g = np.array([r["gain_dbi"] for r in rows]); ax.plot(d, g, color=A, lw=2, marker="o", ms=4); i = int(np.argmax(g)); ax.plot(d[i], g[i], "o", color=B, ms=9)
    ax.annotate(f"best: {d[i]:.0f} mm, {g[i]:.2f} dBi", (d[i], g[i]), (0, -26), textcoords="offset points", ha="center", color=B); now = np.linalg.norm(a.feed.r - [a.s.aim_x_mm, a.s.aim_y_mm, 0]); ax.axvline(now, color=G, lw=1, ls="--"); ax.text(now, g.min(), " now", color=G)
    _clean(ax); ax.set_xlabel(f"distance from the feed to its aim (mm); 1.0 times the width = {w:g} mm"); ax.set_ylabel("gain (dBi)"); ax.set_title("Where the feed gives the most gain", fontsize=11); fig.tight_layout()


# --------------------------------------------------------------------------- #
# window
# --------------------------------------------------------------------------- #
def make_window(first: Settings):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    from matplotlib.figure import Figure

    class App(tk.Tk):
        TABS = ("Geometry", "Element", "Phase and layout", "Pattern", "Bandwidth", "Feed distance")

        def __init__(self):
            super().__init__(); self.title("Reflectarray design tool"); self.geometry("1350x860"); self.minsize(1050, 700)
            self.q = queue.Queue(); self.busy = False; self.stop = False; self.v = {}; self.data = self.cell = self.key = None; self.source = "solver"; self.file = ""; self.array = self.m = self.rows = self.dist = None
            self._left(); self._right(); self.put(first); self.after(60, self._poll); self.protocol("WM_DELETE_WINDOW", self.destroy)
            if first.data_file:
                self.use_file(first.data_file)

        # -- layout
        def _entry(self, box, text, key, row, width=9):
            ttk.Label(box, text=text).grid(row=row, column=0, sticky="w", padx=(4, 6), pady=1); self.v[key] = tk.StringVar(); e = ttk.Entry(box, textvariable=self.v[key], width=width); e.grid(row=row, column=1, sticky="ew", padx=(0, 4), pady=1); box.columnconfigure(1, weight=1); return e

        def _combo(self, box, text, key, values, row, width=14, state="readonly"):
            ttk.Label(box, text=text).grid(row=row, column=0, sticky="w", padx=(4, 6), pady=1); self.v[key] = tk.StringVar(); c = ttk.Combobox(box, textvariable=self.v[key], values=values, state=state, width=width); c.grid(row=row, column=1, sticky="ew", padx=(0, 4), pady=1); box.columnconfigure(1, weight=1); return c

        def _left(self):
            L = ttk.Frame(self, padding=6); L.pack(side=tk.LEFT, fill=tk.Y)
            b = ttk.LabelFrame(L, text="Surface"); b.pack(fill=tk.X, pady=(0, 4)); self._combo(b, "Shape", "shape", ra.SHAPES, 0)
            for i, (t, k) in enumerate(APERTURE):
                self._entry(b, t, k, i + 1)
            b = ttk.LabelFrame(L, text="Feed: phase centre, direction, pattern"); b.pack(fill=tk.X, pady=4)
            for i, (t, k) in enumerate(FEED):
                self._entry(b, t, k, i)
            self._combo(b, "Pattern given as", "feed_model", ra.FEED_MODELS, 5, 16); self._entry(b, "Value", "feed_value", 6); self._combo(b, "Polarisation", "polarisation", ra.POLARISATIONS, 7); self._entry(b, "Feed blockage (mm)", "blockage_mm", 8)
            b = ttk.LabelFrame(L, text="Beam"); b.pack(fill=tk.X, pady=4); self._entry(b, "Theta (deg)", "theta_deg", 0); self._entry(b, "Phi (deg)", "phi_deg", 1); self._entry(b, "More beams: theta, phi, dB; ...", "more_beams", 2); self._entry(b, "Phase reference (deg)", "phase_ref_deg", 3)
            self.v["auto_ref"] = tk.BooleanVar(); ttk.Checkbutton(b, text="choose the best phase reference", variable=self.v["auto_ref"]).grid(row=4, column=0, columnspan=2, sticky="w", padx=4)
            self.buttons = []; f = ttk.Frame(L); f.pack(fill=tk.X, pady=(6, 0)); f.columnconfigure((0, 1), weight=1)
            for i, (t, c) in enumerate((("Preview", self.on_preview), ("Stop", self.on_stop), ("Get element data...", self.on_file), ("Calculate element", self.on_element), ("Open...", self.on_open), ("Save...", self.on_save), ("Export...", self.on_export), ("Construct in CST", self.on_cst))):
                w = ttk.Button(f, text=t, command=c); w.grid(row=i // 2, column=i % 2, sticky="ew", padx=2, pady=2)
                if t != "Stop":
                    self.buttons.append(w)
            self.status = tk.StringVar(value="Press Preview."); ttk.Label(L, textvariable=self.status, wraplength=270, foreground=INK).pack(fill=tk.X, pady=6)

        def _right(self):
            R = ttk.Frame(self, padding=(0, 6, 6, 6)); R.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            f = ttk.Frame(R); f.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0)); self.text = tk.Text(f, height=14, wrap="none", font="TkFixedFont", relief="flat", bg="white", fg=INK); y = ttk.Scrollbar(f, command=self.text.yview); self.text.configure(yscrollcommand=y.set, state="disabled"); y.pack(side=tk.RIGHT, fill=tk.Y); self.text.pack(fill=tk.X, expand=True)
            self.nb = ttk.Notebook(R); self.nb.pack(fill=tk.BOTH, expand=True); self.fig, self.canvas = {}, {}
            for t in self.TABS:
                f = ttk.Frame(self.nb); self.nb.add(f, text=t)
                if t == "Element":
                    self._element_bar(f)
                if t == "Bandwidth":
                    bar = ttk.Frame(f, padding=4); bar.pack(fill=tk.X); self.b = [tk.StringVar(value=v) for v in ("28", "36", "17")]
                    for n, v in zip(("From (GHz)", "to", "Points"), self.b):
                        ttk.Label(bar, text=n).pack(side=tk.LEFT, padx=(6, 2)); ttk.Entry(bar, textvariable=v, width=7).pack(side=tk.LEFT)
                    w = ttk.Button(bar, text="Sweep frequency", command=self.on_band); w.pack(side=tk.LEFT, padx=8); self.buttons.append(w)
                if t == "Feed distance":
                    bar = ttk.Frame(f, padding=4); bar.pack(fill=tk.X)
                    for n, c in (("Sweep distance", self.on_distance), ("Use the best distance", self.on_best)):
                        w = ttk.Button(bar, text=n, command=c); w.pack(side=tk.LEFT, padx=4); self.buttons.append(w)
                fig = Figure(figsize=(9, 5.4), dpi=100); cv = FigureCanvasTkAgg(fig, f); tb = NavigationToolbar2Tk(cv, f, pack_toolbar=False); tb.pack(side=tk.BOTTOM, fill=tk.X); cv.get_tk_widget().pack(fill=tk.BOTH, expand=True); self.fig[t], self.canvas[t] = fig, cv

        def _element_bar(self, f):
            bar = ttk.Frame(f, padding=4); bar.pack(fill=tk.X); one = ttk.Frame(bar); one.pack(side=tk.LEFT, anchor="n"); two = ttk.Frame(bar); two.pack(side=tk.LEFT, anchor="n", padx=12); three = ttk.Frame(bar); three.pack(side=tk.LEFT, anchor="n")
            self._combo(one, "Element", "element", ELEMENTS, 0); self._entry(one, "Width / size (0 = usual)", "ratio", 1); self.ratio_text = tk.StringVar(); ttk.Label(one, textvariable=self.ratio_text, foreground=G).grid(row=2, column=0, columnspan=2, sticky="w", padx=4)
            self.v["oblique"] = tk.BooleanVar(); ttk.Checkbutton(one, text="real angle of incidence at every element", variable=self.v["oblique"]).grid(row=3, column=0, columnspan=2, sticky="w", padx=4)
            w = ttk.Button(one, text="Save element data...", command=self.on_save_data); w.grid(row=4, column=0, columnspan=2, sticky="w", padx=4, pady=2); self.buttons.append(w)
            self.v["element"].trace_add("write", lambda *_: self.ratio_text.set(RATIO_TEXT[self.v["element"].get()] + f", usually {RATIO[self.v['element'].get()]:g}" if self.v["element"].get() in RATIO_TEXT else "not used for this element"))
            for i, (t, k) in enumerate(ELEMENT):
                self._entry(two, t, k, i, 8)
            for i, (t, k) in enumerate(LIMITS):
                self._entry(three, t, k, i, 8)

        # -- values
        def put(self, s: Settings):
            for f in dataclasses.fields(s):
                if f.name in self.v:
                    v = getattr(s, f.name); self.v[f.name].set(v if isinstance(v, bool) else f"{v:g}" if isinstance(v, float) else str(v))
            self.base = s; self._band_text(s)

        def _band_text(self, s):
            self.b[0].set(f"{0.9 * s.freq_ghz:g}"); self.b[1].set(f"{1.1 * s.freq_ghz:g}"); self.b_freq = s.freq_ghz

        def get(self) -> Settings:
            d = dataclasses.asdict(self.base); names = {k: t for g in (APERTURE, FEED, ELEMENT, LIMITS) for t, k in g}; names.update(theta_deg="Theta", phi_deg="Phi", phase_ref_deg="Phase reference", feed_value="Feed pattern value", blockage_mm="Feed blockage", ratio="Width / size")
            for f in dataclasses.fields(Settings):
                if f.name not in self.v:
                    continue
                t = self.v[f.name].get()
                if f.type in ("float", "int"):
                    try:
                        d[f.name] = float(str(t).replace(",", ".")) if f.type == "float" else int(float(t))
                    except ValueError:
                        raise ra.DesignError(f"{names.get(f.name, f.name)}: '{t}' is not a number") from None
                else:
                    d[f.name] = t
            return Settings(**d).check()

        # -- background work
        def work(self, job, done):
            if self.busy:
                return
            self.busy, self.stop = True, False; [w.configure(state="disabled") for w in self.buttons]; self.status.set("Working ...")

            def run():
                try:
                    self.q.put(("done", done, job()))
                except (ra.DesignError, ValueError, RuntimeError, OSError) as e:
                    self.q.put(("error", None, str(e)))
                except Exception as e:                                                # anything unexpected is shown as well, not swallowed
                    self.q.put(("error", None, f"{type(e).__name__}: {e}"))
            threading.Thread(target=run, daemon=True).start()

        def say(self, t):
            if self.stop:
                raise ra.DesignError("stopped")
            self.q.put(("say", None, t))

        def _poll(self):
            try:
                while True:
                    kind, fn, val = self.q.get_nowait()
                    if kind == "say":
                        self.status.set(val); continue
                    self.busy = False; [w.configure(state="normal") for w in self.buttons]
                    if kind == "error":
                        self.status.set("Stopped." if val == "stopped" else "Not done: " + val)
                        if val != "stopped":
                            messagebox.showerror("Reflectarray design tool", val)
                    else:
                        self.status.set("Done."); fn(val)
            except queue.Empty:
                pass
            self.after(60, self._poll)

        def start(self, job, done):
            """Reads the fields, brings the element data and the design up to date, then runs job(array)"""
            try:
                s = self.get()
            except ra.DesignError as e:
                messagebox.showerror("Invalid input", str(e)); return

            def run():
                data, cell, key = self.data, self.cell, self.key
                if self.source == "file":
                    cell = None
                elif self.source == "solver" and (data is None or key != element_key(s)):
                    data, cell = ra.solve_element(s, self.say); key = element_key(s)
                a = Reflectarray(s, data, cell); m = a.metrics(); return s, data, cell, key, a, m, job(a) if job else None

            def fin(r):
                s, self.data, self.cell, self.key, self.array, self.m, extra = r
                if s.freq_ghz != self.b_freq:
                    self._band_text(s)
                self.base = s; self.show(); done and done(extra)
            self.work(run, fin)

        def show(self):
            a = self.array
            for t, f in (("Geometry", lambda g: plot_geometry(g, a)), ("Element", lambda g: plot_element(g, a)), ("Phase and layout", lambda g: plot_layout(g, a)), ("Pattern", lambda g: plot_pattern(g, a, self.m))):
                f(self.fig[t]); self.canvas[t].draw_idle()
            self.write(ra.report(a, self.m, self.rows))

        def write(self, t):
            self.text.configure(state="normal"); self.text.delete("1.0", "end"); self.text.insert("1.0", t); self.text.configure(state="disabled")

        # -- buttons
        def on_stop(self):
            self.stop = True

        def on_preview(self):
            self.rows = None; self.start(None, lambda _: self.nb.select(2) if self.nb.index("current") in (4, 5) else None)

        def on_element(self):
            self.source, self.data, self.rows = "solver", None, None; self.base = dataclasses.replace(self.base, data_file=""); self.start(None, lambda _: self.nb.select(1))

        def on_file(self):
            p = filedialog.askopenfilename(title="Element data: phase (deg), size (mm)", filetypes=[("Element data", "*.txt *.csv"), ("All files", "*.*")])
            if p:
                self.use_file(p); self.rows = None; self.source == "file" and self.start(None, lambda _: self.nb.select(1))

        def use_file(self, p):
            try:
                self.data = ElementData.from_file(p); self.cell = self.key = None; self.source = "file"; self.base = dataclasses.replace(self.base, data_file=p)
            except (ra.DesignError, OSError) as e:
                messagebox.showerror("Element data", str(e))

        def on_save_data(self):
            if self.data is None:
                messagebox.showinfo("Element data", "Press Preview or Calculate element first."); return
            p = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text", "*.txt")])
            if p:
                save_data(p, self.data); self.status.set(f"Written: {p}")

        def on_band(self):
            try:
                f0, f1, n = float(self.b[0].get()), float(self.b[1].get()), int(float(self.b[2].get()))
                if not (0 < f0 < f1 and 3 <= n <= 201):
                    raise ValueError
            except ValueError:
                messagebox.showerror("Invalid input", "Bandwidth: enter two frequencies, the lower one first, and 3 to 201 points"); return

            def done(rows):
                self.rows = rows; plot_band(self.fig["Bandwidth"], self.array, rows); self.canvas["Bandwidth"].draw_idle(); self.nb.select(4); self.write(ra.report(self.array, self.m, rows))
            self.start(lambda a: ra.band(a, np.linspace(f0, f1, n), self.say), done)

        def on_distance(self):
            def done(rows):
                self.dist = rows; plot_distance(self.fig["Feed distance"], self.array, rows); self.canvas["Feed distance"].draw_idle(); self.nb.select(5)
            self.start(lambda a: ra.feed_distance(a.s, a.data, progress=self.say), done)

        def on_best(self):
            if not self.dist:
                messagebox.showinfo("Feed distance", "Press Sweep distance first."); return
            b = max(self.dist, key=lambda r: r["gain_dbi"])
            for k, v in (("feed_x_mm", b["x"]), ("feed_y_mm", b["y"]), ("feed_z_mm", b["z"])):
                self.v[k].set(f"{v:.1f}")
            self.on_preview()

        def on_open(self):
            p = filedialog.askopenfilename(filetypes=[("Reflectarray project", "*.json")])
            if p:
                try:
                    s = Settings.load(p); self.put(s); self.source, self.data, self.rows = "solver", None, None
                    if s.data_file:
                        self.use_file(s.data_file)
                    self.on_preview()
                except (ra.DesignError, OSError) as e:
                    messagebox.showerror("Open", str(e))

        def on_save(self):
            try:
                s = self.get()
            except ra.DesignError as e:
                messagebox.showerror("Invalid input", str(e)); return
            p = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("Reflectarray project", "*.json")])
            if p:
                s.save(p); self.status.set(f"Written: {p}")

        def on_export(self):
            p = filedialog.asksaveasfilename(title="Name for all files", initialfile="reflectarray")
            if p:
                self.start(lambda a: ex.export_all(p, a), lambda f: self.status.set("Written: " + ", ".join(os.path.basename(q) for q in f)))

        def on_cst(self):
            self.start(lambda a: ex.construct_in_cst(a, self.say), lambda _: self.status.set("The model is open in CST."))

    return App()


def save_data(path: str, d: ElementData) -> None:
    """The format that Get element data reads: phase, size, loss"""
    with open(path, "w") as f:
        f.write(f"# {d.source}\n# phase_deg size_mm loss_db\n")
        for p, s, a in zip(d.phase, d.sizes, d.amp):
            f.write(f"{p:.3f} {s:.5f} {-20 * math.log10(max(a, 1e-9)) + 0.0:.4f}\n")


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Reflectarray design tool. Without options the window opens.", formatter_class=lambda prog: argparse.HelpFormatter(prog, max_help_position=30))
    p.add_argument("--project", help="settings saved with Save...; the options below change them"); p.add_argument("--ideal", action="store_true", help="exact phases, without elements")
    p.add_argument("--out", help="name for all files"); p.add_argument("--png", help="saves the pictures as one file per tab: NAME_layout.png ..."); p.add_argument("--save-data", help="writes the element data"); p.add_argument("--band", nargs="+", type=float, metavar="F", help="frequency sweep: first last [points]"); p.add_argument("--distance", action="store_true", help="gain against the feed distance")
    g = p.add_argument_group("settings")
    text = dict(width_mm="width, or diameter of a circle", height_mm="rectangle only", more_beams="'theta, phi, dB; ...'", feed_value="value for --feed-model", ratio="width / size of cross and rings, 0: usual value", h_mm="thickness of the board",
                foam_mm="second layer below the board", step_mm="round the sizes to this step", bits="phase states 2^n, 0: any phase", auto_ref="choose the best phase reference", oblique="real angle of incidence at every element",
                data_file="element data from a file (phase in deg, size in mm, optional loss in dB) instead of the solver", size_min_mm="0: automatic", size_max_mm="0: automatic", blockage_mm="diameter of the feed", gap_mm="smallest gap between elements")
    for f in dataclasses.fields(Settings):
        n = "--" + f.name.replace("_", "-")
        if f.type == "bool":
            g.add_argument(n, action="store_true", default=argparse.SUPPRESS, help=text.get(f.name))
        else:
            choice = {"shape": ra.SHAPES, "polarisation": ra.POLARISATIONS, "element": ELEMENTS, "feed_model": ra.FEED_MODELS}.get(f.name)
            g.add_argument(n, type={"float": float, "int": int, "str": str}[f.type], choices=choice, default=argparse.SUPPRESS, metavar=None if choice else "X", help=(text.get(f.name, "") + f" (default {f.default if f.default != '' else 'none'})").strip())
    argv = sys.argv[1:] if argv is None else argv; o = vars(p.parse_args(argv))
    try:
        s = Settings.load(o["project"]) if o["project"] else Settings()
        s = dataclasses.replace(s, **{f.name: o[f.name] for f in dataclasses.fields(Settings) if f.name in o}).check()
        if not argv or not any(o[k] for k in ("out", "png", "save_data", "band", "distance", "ideal")) and set(argv) <= {"--project", o["project"]}:
            make_window(s).mainloop(); return 0
        say = lambda t: print(t, file=sys.stderr); cell = data = None
        if s.data_file and not o["ideal"]:
            data = ElementData.from_file(s.data_file)
        elif not o["ideal"]:
            data, cell = ra.solve_element(s, say)
        a = Reflectarray(s, data, cell); m = a.metrics(); rows = None
        if o["band"]:
            b = o["band"]
            if len(b) not in (2, 3) or not 0 < b[0] < b[1]:
                raise ra.DesignError("--band needs the first and last frequency, and optionally the number of points")
            rows = ra.band(a, np.linspace(b[0], b[1], int(b[2]) if len(b) > 2 else 17), say)
        print(ra.report(a, m, rows))
        if rows:
            print("\n   GHz     gain dBi   maximum dBi   loss dB"); [print(f"{r['freq']:8.3f} {r['gain_dbi']:9.2f} {r['peak_dbi']:12.2f} {r['loss_db']:10.2f}") for r in rows]
        dist = ra.feed_distance(s, data, progress=say) if o["distance"] else None
        if dist:
            print("\n distance mm   z mm    gain dBi   spillover dB"); [print(f"{r['distance']:10.1f} {r['z']:9.1f} {r['gain_dbi']:9.2f} {r['spill_db']:12.2f}") for r in dist]
        if o["save_data"]:
            if data is None:
                raise ra.DesignError("--save-data needs element data")
            save_data(o["save_data"], data); print("written:", o["save_data"])
        if o["out"]:
            print("written:", ", ".join(ex.export_all(o["out"], a)))
        if o["png"]:
            from matplotlib.backends.backend_agg import FigureCanvasAgg
            from matplotlib.figure import Figure
            base, e = os.path.splitext(o["png"]); jobs = [("geometry", lambda g: plot_geometry(g, a)), ("layout", lambda g: plot_layout(g, a)), ("pattern", lambda g: plot_pattern(g, a, m))]
            jobs += [("element", lambda g: plot_element(g, a))] if data else []; jobs += [("band", lambda g: plot_band(g, a, rows))] if rows else []; jobs += [("distance", lambda g: plot_distance(g, a, dist))] if dist else []
            for n, f in jobs:
                fig = Figure(figsize=(12, 5.6), dpi=110); FigureCanvasAgg(fig); f(fig); fig.savefig(f"{base}_{n}{e or '.png'}")
            print("written:", ", ".join(f"{base}_{n}{e or '.png'}" for n, _ in jobs))
        return 0
    except (ra.DesignError, OSError, ValueError) as e:
        print("error:", e, file=sys.stderr); return 1


if __name__ == "__main__":
    sys.exit(main())
