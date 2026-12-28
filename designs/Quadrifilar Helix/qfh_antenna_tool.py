#!/usr/bin/env python3
"""
qfh_antenna_tool.py - quadrifilar helix antenna (QFH) for circular polarisation over the whole sky: window and command line.

    python qfh_antenna_tool.py                                       opens the window
    python qfh_antenna_tool.py --freq 137.5 --out weather            sizes, results and all files
    python qfh_antenna_tool.py --freq 437 --wire 2 --ratio 0.35 --png qfh.png
    python qfh_antenna_tool.py -h                                    all options

Needs numpy and matplotlib.  The window also needs Tkinter.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Dict, List, Optional, Sequence

import numpy as np

import qfh_antenna_export as ex
from qfh_antenna import HANDS, PLASTIC, DesignError, Quadrifilar, band

INK, A, B, G = "#17262E", "#1C6E8C", "#C8641B", "#7A8A93"
TITLE = "Quadrifilar helix antenna"
SENSE = ("right-hand", "left-hand")


# --------------------------------------------------------------------------- #
# report
# --------------------------------------------------------------------------- #
def _range(rows, f: float, key: str, level: float) -> str:
    b = band(rows, f, key, level); n = 1 if f < 1000 else 0
    return "nowhere near this frequency" if not b else (f"{b[0]:.{n}f}" if b[0] else f"<{rows[0]['freq']:.{n}f}") + " to " + (f"{b[1]:.{n}f}" if b[1] else f">{rows[-1]['freq']:.{n}f}") + " MHz"


def report(q: Quadrifilar, r: Dict[str, float], rows: Sequence[Dict[str, float]], mast: Optional[float] = None) -> str:
    out = [f"Quadrifilar helix antenna for {q.freq:g} MHz, {HANDS[q.hand]}", f"wire or pipe of {q.wire:g} mm" + (f", {q.coat:g} mm with the insulation" if q.coat else ", bare") + f", corners with a radius of {q.bend:g} mm", "", f"What to build{'':<17}small loop   large loop"]
    names, two = [], []
    for n, v, t in ex.workshop(q)[:-1]:
        loop, name = n.split(": "); (names if loop == ex.NAMES[0] else two).append((name, v))
    out += [f"  {n:<26}{v:>9} mm {w:>9} mm" for (n, v), (_, w) in zip(names, two)] + ["  The bends count from one end of the straight wire. The last three rows are for pipe with elbows,", "  from corner to corner."]
    try:
        h = ex.Head(q, mast); out += [f"  With the printed head on a mast of {h.mast:g} mm, the holes for the lower arms are {q.small.H + h.z[1]:.1f}", f"  and {q.large.H + h.z[1]:.1f} mm below the top edge of the mast."]
    except DesignError as e:
        out += [f"  {e}"]
    out += [f"  Seen from above, the sides turn {'clockwise' if q.hand else 'counter-clockwise'} on their way down.", ""]
    return "\n".join(out + [f"Results at {q.freq:g} MHz", f"  gain                      {r['gain']:.1f} dBic straight up, {r['at45']:.1f} at 45 deg, {r['at20']:.1f} at 20 deg, {r['at10']:.1f} at 10 deg above the horizon", f"  beam width                {r['width']:.0f} deg", f"  highest gain downwards    {r['behind']:.1f} dBic", f"  SWR at 50 ohm             {r['swr']:.2f} ({r['r']:.0f} {'-' if r['x'] < -0.5 else '+'} j{abs(r['x']):.0f} ohm)", f"  SWR below 2               {_range(rows, q.freq, 'swr', 2)}", f"  axial ratio below 3 dB    {_range(rows, q.freq, 'axial', 3)} (straight up)"]) + "\n"


# --------------------------------------------------------------------------- #
# pictures
# --------------------------------------------------------------------------- #
def _clean(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(True, lw=0.5, color="#DDE3E6"); ax.set_axisbelow(True)


def plot_model(fig, q: Quadrifilar) -> None:
    """The antenna from the side, and the top from above with the places of the cable"""
    fig.clear(); a, b = fig.subplots(1, 2, gridspec_kw={"width_ratios": (1, 1.1)}); H = q.large.H; W = 2 * q.large.R; g = q.gap(); lw = max(2.0, min(6, 300 * q.wire / H)); q45 = math.pi / 5
    for l, colour, name in ((q.large, A, "large loop"), (q.small, B, "small loop")):
        P = np.concatenate([f(np.linspace(t0, t1, 60)) for _, f, t0, t1 in ex.way(q, l)]); x = P[:, 0] * math.cos(q45) + P[:, 1] * math.sin(q45); y = P[:, 1] * math.cos(q45) - P[:, 0] * math.sin(q45); e = 0.02 * W; far = np.ma.masked_where(y > e, x), np.ma.masked_where(y <= -e, x); a.plot(far[1], P[:, 2], color=colour, lw=lw, alpha=0.45, solid_capstyle="butt"); a.plot(far[0], P[:, 2], color=colour, lw=lw, solid_capstyle="butt", label=f"{name}: {l.H:.1f} high, {2 * l.R:.1f} wide")
    a.set_aspect("equal"); a.set_xlim(-0.85 * W, 0.85 * W); a.set_ylim(-1.24 * H, 0.05 * H); a.set_xticks([]); a.set_ylabel("height (mm)"); a.legend(loc="lower right", frameon=False, fontsize=9); a.set_title("from the side", fontsize=11)
    for s in ("top", "right", "bottom"):
        a.spines[s].set_visible(False)
    r = max(8 * g, 0.5 * q.small.R); turn = q.small.turn
    for i, (l, colour, name) in enumerate(((q.small, B, "small"), (q.large, A, "large"))):
        for e in (0, 1):
            t = l.start + math.pi * e; d = np.array([math.cos(t), math.sin(t)]); b.plot(*np.array([1.5 * g * d, r * d]).T, color=colour, lw=9, solid_capstyle="butt"); b.annotate(name, 0.72 * r * d, xytext=(0, 14) if i == 0 else (12, 0), textcoords="offset points", ha="center" if i == 0 else "left", va="center", fontsize=10, color=INK)
    for e, colour, name in ((1, "#7A3A12", "inner conductor"), (-1, "#6B7486", "screen")):
        c, d = np.array([1.5 * g, 0]) * e, np.array([0, 1.5 * g * turn]) * e; b.plot(*np.array([c, d]).T, color=colour, lw=4, solid_capstyle="round"); m = (c + d) / 2; b.annotate(name, m, xytext=(46 * np.sign(m[0]), 46 * np.sign(m[1])), textcoords="offset points", ha="left" if m[0] > 0 else "right", va="center", fontsize=10, color=INK, arrowprops=dict(arrowstyle="-", color=INK, lw=0.8))
    b.set_aspect("equal"); b.set_xlim(-1.25 * r, 1.25 * r); b.set_ylim(-1.25 * r, 1.25 * r); b.axis("off"); b.set_title("the upper arms from above, and where the cable goes", fontsize=11); fig.tight_layout()


def plot_pattern(fig, q: Quadrifilar) -> None:
    fig.clear(); e, g, x = q.pattern(); ax = fig.add_subplot(111); ax.plot(e, g, color=A, lw=2, label=SENSE[q.hand] + " circular"); ax.plot(e, x, color=B, lw=1.6, ls="--", label=SENSE[1 - q.hand] + " circular"); ax.set_ylim(-30, 10); ax.set_xlim(-90, 90); ax.set_xticks(range(-90, 91, 30)); _clean(ax); ax.axvline(0, color=G, lw=0.8, ls="--"); ax.legend(frameon=False)
    ax.set_xlabel("height above the horizon (deg), 90: straight up"); ax.set_ylabel("gain (dBic), average all around"); ax.set_title(f"Pattern at {q.freq:g} MHz", fontsize=11); fig.tight_layout()


def plot_sweep(fig, q: Quadrifilar, rows: Sequence[Dict[str, float]]) -> None:
    fig.clear(); f = [r["freq"] for r in rows]
    for i, (key, name, colour, low, high, line) in enumerate((("swr", "SWR", B, 1, 5, 2), ("axial", "axial ratio straight up (dB)", A, 0, 6, 3), ("gain", "gain straight up (dBic)", A, None, None, None))):
        ax = fig.add_subplot(1, 3, i + 1); v = [r[key] for r in rows]; ax.plot(f, v, color=colour, lw=2); _clean(ax); ax.set_xlabel("frequency (MHz)"); ax.set_title(name, fontsize=11); ax.axvline(q.freq, color=G, lw=0.8, ls="--"); ax.set_xlim(f[0], f[-1]); ax.set_ylim(*((max(v) - 6, max(v) + 1) if low is None else (low, high)))
        if line:
            ax.axhline(line, color=INK, lw=0.8, ls=":")
    fig.tight_layout()


# --------------------------------------------------------------------------- #
# window
# --------------------------------------------------------------------------- #
def make_window():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    from matplotlib.figure import Figure

    MAIN = [("Frequency (MHz)", "freq", "137.5"), ("Thickness of wire or pipe (mm)", "wire", ""), ("With the insulation (mm)", "coat", "")]
    SHAPE = [("Width over height", "ratio", "0.44"), ("Radius of the corners (mm)", "bend", ""), ("Diameter of the mast (mm)", "mast", "")]
    EMPTY = ("wire", "coat", "bend", "mast")

    class App(tk.Tk):
        def __init__(self):
            super().__init__(); self.title(TITLE); self.geometry("1240x860"); self.minsize(980, 700); self.v = {}; self.antenna = self.rows = None
            L = ttk.Frame(self, padding=6); L.pack(side=tk.LEFT, fill=tk.Y); R = ttk.Frame(self, padding=(0, 6, 6, 6)); R.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            box = self._group(L, "Frequency and wire", MAIN); self.plastic = tk.StringVar(value="PVC"); ttk.Combobox(box, textvariable=self.plastic, values=list(PLASTIC), state="readonly", width=10).grid(row=8, column=0, columnspan=2, sticky="ew", padx=4, pady=2)
            ttk.Label(box, text="An empty thickness takes a usual size. Leave the insulation empty for bare wire. For coaxial cable, enter the thickness of its screen and of its jacket.", wraplength=260, foreground=G).grid(row=9, column=0, columnspan=2, sticky="w", padx=4, pady=2)
            box = self._group(L, "Shape", SHAPE); ttk.Label(box, text="The mast only matters for the printed head.", wraplength=260, foreground=G).grid(row=9, column=0, columnspan=2, sticky="w", padx=4, pady=2)
            box = ttk.LabelFrame(L, text="Polarisation"); box.pack(fill=tk.X, pady=4); self.hand = tk.StringVar(value=HANDS[0]); ttk.Combobox(box, textvariable=self.hand, values=HANDS, state="readonly", width=32).pack(fill=tk.X, padx=4, pady=3)
            f = ttk.Frame(L); f.pack(fill=tk.X, pady=(4, 0)); self._buttons(f, (("Calculate", self.on_run), ("Export...", self.on_export), ("Construct in CST", self.on_cst))); self.bind("<Return>", lambda _: self.on_run())
            self.status = tk.StringVar(); ttk.Label(L, textvariable=self.status, wraplength=280, foreground=INK).pack(fill=tk.X, pady=6)
            f = ttk.Frame(R); f.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0)); self.text = tk.Text(f, height=20, wrap="none", font="TkFixedFont", relief="flat", bg="white", fg=INK); y = ttk.Scrollbar(f, command=self.text.yview); self.text.configure(yscrollcommand=y.set, state="disabled"); y.pack(side=tk.RIGHT, fill=tk.Y); self.text.pack(fill=tk.X, expand=True)
            self.nb = ttk.Notebook(R); self.nb.pack(fill=tk.BOTH, expand=True); self.tab = {}
            for t in ("Model", "Pattern", "Frequency"):
                f = ttk.Frame(self.nb); self.nb.add(f, text=t); fig = Figure(figsize=(9, 4.4), dpi=100); cv = FigureCanvasTkAgg(fig, f); NavigationToolbar2Tk(cv, f, pack_toolbar=False).pack(side=tk.BOTTOM, fill=tk.X); cv.get_tk_widget().pack(fill=tk.BOTH, expand=True); self.tab[t] = (fig, cv)
            self.protocol("WM_DELETE_WINDOW", self.destroy); self.after(50, self.on_run)

        def _group(self, parent, title, rows):
            box = ttk.LabelFrame(parent, text=title); box.pack(fill=tk.X, pady=4); box.columnconfigure(1, weight=1)
            for i, (text, key, value) in enumerate(rows):
                ttk.Label(box, text=text).grid(row=i, column=0, sticky="w", padx=(4, 6), pady=1); self.v[key] = tk.StringVar(value=value); ttk.Entry(box, textvariable=self.v[key], width=10).grid(row=i, column=1, sticky="ew", padx=(0, 4), pady=1)
            return box

        def _buttons(self, box, items):
            for i, (t, c) in enumerate(items):
                box.columnconfigure(i, weight=1); ttk.Button(box, text=t, command=c).grid(row=0, column=i, sticky="ew", padx=2)

        def number(self, key):
            name = next(t for t, k, _ in MAIN + SHAPE if k == key).split(" (")[0]; t = self.v[key].get().strip()
            if not t and key in EMPTY:
                return None
            try:
                v = float(t.replace(",", "."))
                if math.isfinite(v):
                    return v
            except ValueError:
                pass
            raise DesignError(f"{name}: '{t}' is not a number.")

        def attempt(self, job):
            """Runs a button.  Anything that goes wrong is shown, not swallowed"""
            self.configure(cursor="watch"); self.update_idletasks()
            try:
                job()
            except (DesignError, ValueError, RuntimeError, OSError) as e:
                self.status.set(str(e)); messagebox.showerror(TITLE, str(e))
            except Exception as e:                                          # for example an error message of CST
                self.status.set(f"{type(e).__name__}: {e}"); messagebox.showerror(TITLE, f"{type(e).__name__}: {e}")
            finally:
                self.configure(cursor="")

        def say(self, t):
            self.status.set(t); self.update_idletasks()

        def run(self):
            """Works the antenna out again if a field has changed"""
            mast = self.number("mast"); v = {k: self.number(k) for k in self.v if k != "mast"}; v["hand"] = HANDS.index(self.hand.get()); v["eps"] = PLASTIC[self.plastic.get()]
            if self.antenna is not None and (v, mast) == self.values:
                return self.antenna
            self.say("Working..."); q = Quadrifilar(**v); r = q.summary(); rows = q.sweep(progress=self.say); self.antenna, self.values, self.rows = q, (v, mast), rows
            for t, f in (("Model", lambda g: plot_model(g, q)), ("Pattern", lambda g: plot_pattern(g, q)), ("Frequency", lambda g: plot_sweep(g, q, rows))):
                f(self.tab[t][0]); self.tab[t][1].draw_idle()
            self.text.configure(state="normal"); self.text.delete("1.0", "end"); self.text.insert("1.0", report(q, r, rows, mast)); self.text.configure(state="disabled"); self.status.set("Done."); return q

        # -- buttons
        def on_run(self):
            self.attempt(self.run)

        def on_export(self):
            def job():
                q = self.run(); mast = self.number("mast"); ex.Head(q, mast) if mast else None; p = filedialog.asksaveasfilename(title="Name for all files", initialfile="qfh")
                if p:
                    self.status.set("Written: " + ", ".join(os.path.basename(n) for n in ex.export_all(p, q, self.rows, mast)))
            self.attempt(job)

        def on_cst(self):
            def job():
                q = self.run(); ex.construct_in_cst(q, 0.85 * q.freq, 1.15 * q.freq, progress=self.say); self.status.set("The model is open in CST. Check the mesh, then start the solver.")
            self.attempt(job)

    return App()


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Quadrifilar helix antenna. Without options the window opens.", formatter_class=lambda prog: argparse.HelpFormatter(prog, max_help_position=30))
    p.add_argument("--freq", type=float, default=137.5, help="frequency in MHz (137.5)"); p.add_argument("--wire", type=float, help="thickness of the wire or pipe in mm (suits the frequency)"); p.add_argument("--coat", type=float, help="thickness with the insulation in mm (bare)"); p.add_argument("--plastic", choices=list(PLASTIC), default="PVC", help="insulation (PVC)")
    p.add_argument("--ratio", type=float, default=0.44, help="width over height, 0.25 to 0.7 (0.44)"); p.add_argument("--bend", type=float, help="radius of the corners in mm, to the middle of the wire (twice the thickness)"); p.add_argument("--left", action="store_true", help="left-hand instead of right-hand circular polarisation"); p.add_argument("--mast", type=float, help="outer diameter of the mast in mm, for the printed head (suits the antenna)")
    p.add_argument("--out", metavar="NAME", help="writes all files with this name"); p.add_argument("--png", metavar="FILE", help="saves the pictures: FILE_model.png ..."); p.add_argument("--cst", action="store_true", help="builds the model in CST (Windows)")
    argv = sys.argv[1:] if argv is None else argv; o = p.parse_args(argv)
    if not argv:
        make_window().mainloop(); return 0
    try:
        q = Quadrifilar(o.freq, o.wire, o.coat, PLASTIC[o.plastic], o.ratio, o.bend, int(o.left)); rows = q.sweep(); print(report(q, q.summary(), rows, o.mast))
        if o.out:
            print("Written: " + ", ".join(ex.export_all(o.out, q, rows, o.mast)))
        if o.png:
            import matplotlib
            matplotlib.use("Agg")
            from matplotlib.figure import Figure
            base, end = os.path.splitext(o.png)
            for name, draw in (("model", lambda g: plot_model(g, q)), ("pattern", lambda g: plot_pattern(g, q)), ("frequency", lambda g: plot_sweep(g, q, rows))):
                fig = Figure(figsize=(10, 5.2), dpi=130); draw(fig); fig.savefig(f"{base}_{name}{end or '.png'}")
        if o.cst:
            ex.construct_in_cst(q, 0.85 * q.freq, 1.15 * q.freq, progress=print)
    except (DesignError, RuntimeError, OSError) as e:
        print(f"Not done: {e}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
