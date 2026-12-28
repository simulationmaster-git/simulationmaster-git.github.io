#!/usr/bin/env python3
"""
simple_antennas_tool.py - ground plane, dipole, J-pole and collinear antenna for a 50 ohm cable: window and command line.

    python simple_antennas_tool.py                                       opens the window
    python simple_antennas_tool.py --kind ground --freq 1090 --out adsb  sizes, results and all files
    python simple_antennas_tool.py --kind collinear --parts 3 --freq 868 --wire 1.8 --coat 3.4 --png lora.png
    python simple_antennas_tool.py -h                                    all options

Needs numpy and matplotlib.  The window also needs Tkinter.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Dict, List, Optional, Sequence

import numpy as np

import simple_antennas as sa
import simple_antennas_export as ex
from simple_antennas import KINDS, PLASTIC, DesignError, Simple, band

INK, A, B, G = "#17262E", "#1C6E8C", "#C8641B", "#7A8A93"
TITLE = "Simple antennas"


# --------------------------------------------------------------------------- #
# report
# --------------------------------------------------------------------------- #
def _range(rows, f: float) -> str:
    b = band(rows, f)
    if not b:
        return "nowhere near this frequency"
    n = 1 if f < 1000 else 0; return (f"{b[0]:.{n}f}" if b[0] else f"<{rows[0]['freq']:.{n}f}") + " to " + (f"{b[1]:.{n}f}" if b[1] else f">{rows[-1]['freq']:.{n}f}") + " MHz"


def report(s: Simple, r: Dict[str, float], rows: Sequence[Dict[str, float]]) -> str:
    out = [f"{KINDS[s.kind]} antenna for {s.freq:g} MHz", f"wire of {s.wire:g} mm" + (f", {s.coat:g} mm with the insulation" if s.coat else ", bare") + (f", {int(s.radials)} lower wires at a slope of {s.slope:g} deg" if s.kind == 0 else ""), "", "What to build"]
    out += [f"  {n:<18}{v:>8} mm" + (f"   {t}" if t else "") for n, v, t in ex.workshop(s)] + [f"  {'height':<18}{s.height():>8.0f} mm", ""]
    return "\n".join(out + [f"Results at {s.freq:g} MHz", f"  SWR at 50 ohm        {r['swr']:.2f} ({r['r']:.0f} {'-' if r['x'] < -0.5 else '+'} j{abs(r['x']):.0f} ohm)", f"  gain to the horizon  {r['gain']:.1f} dBi, all around within {r['uneven']:.1f} dB", f"  highest gain         {r['best']:.1f} dBi, {r['at']:.0f} deg above the horizon", f"  SWR below 2          {_range(rows, s.freq)}"]) + "\n"


# --------------------------------------------------------------------------- #
# pictures
# --------------------------------------------------------------------------- #
def _clean(ax):
    for q in ("top", "right"):
        ax.spines[q].set_visible(False)
    ax.grid(True, lw=0.5, color="#DDE3E6"); ax.set_axisbelow(True)


def plot_model(fig, s: Simple) -> None:
    """The antenna from two sides, with its heights"""
    fig.clear(); a, b = fig.subplots(1, 2, sharey=True); lw = max(1.6, min(5, 160 * s.wire / s.height()))
    for ax, i, name in ((a, 0, "from the front"), (b, 1, "from the side")):
        for n, P in ex.paths(s):
            ax.plot(P[:, i], P[:, 2], color=B if n in ("upright wire", "upper half", "wire") else A, lw=lw, solid_capstyle="butt", solid_joinstyle="round")
        if s.kind >= 2 and i == 0:
            ax.plot([0, s.gap], [s.tap, s.tap], color=INK, lw=1.2); ax.annotate(f"cable, {s.tap:.1f} mm above the bottom", (s.gap, s.tap), xytext=(18, 0), textcoords="offset points", va="center", fontsize=9, color=INK)
        if s.kind == 0:
            r, t = ex.disc(s); ax.plot([-r, r], [-t / 2, -t / 2], color=G, lw=3, solid_capstyle="butt")
        ax.set_title(name, fontsize=11); ax.set_aspect("equal"); ax.margins(0.08); ax.set_xticks([])
        for q in ("top", "right", "bottom"):
            ax.spines[q].set_visible(False)
        ax.set_xlim(-0.35 * s.height(), 0.35 * s.height()) if s.kind else None
    a.set_ylabel("height (mm)"); fig.tight_layout()


def plot_pattern(fig, s: Simple) -> None:
    fig.clear(); e, g = s.pattern(); ax = fig.add_subplot(111); ax.plot(e, g, color=A, lw=2); top = math.ceil((max(g) + 1) / 5) * 5; ax.set_ylim(top - 30, top); ax.set_xlim(-90, 90); ax.set_xticks(range(-90, 91, 30)); _clean(ax); ax.axvline(0, color=G, lw=0.8, ls="--")
    ax.set_xlabel("height above the horizon (deg)"); ax.set_ylabel("gain (dBi), average all around"); ax.set_title(f"Pattern at {s.freq:g} MHz", fontsize=11); fig.tight_layout()


def plot_sweep(fig, s: Simple, rows: Sequence[Dict[str, float]]) -> None:
    fig.clear(); f = [r["freq"] for r in rows]
    for i, (key, name, colour, low, high) in enumerate((("swr", "SWR", B, 1, 5), ("gain", "gain to the horizon (dBi)", A, None, None))):
        ax = fig.add_subplot(1, 2, i + 1); v = [r[key] for r in rows]; ax.plot(f, v, color=colour, lw=2); _clean(ax); ax.set_xlabel("frequency (MHz)"); ax.set_title(name, fontsize=11); ax.axvline(s.freq, color=G, lw=0.8, ls="--"); ax.set_xlim(f[0], f[-1]); ax.set_ylim(*((max(v) - 6, max(v) + 1) if low is None else (low, high)))
        if key == "swr":
            ax.axhline(2, color=INK, lw=0.8, ls=":")
    fig.tight_layout()


# --------------------------------------------------------------------------- #
# window
# --------------------------------------------------------------------------- #
def make_window():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    from matplotlib.figure import Figure

    MAIN = [("Frequency (MHz)", "freq", "1090"), ("Thickness of the wire (mm)", "wire", ""), ("With the insulation (mm)", "coat", "")]
    SHAPE = [("Ground plane: lower wires", "radials", "4"), ("Ground plane: slope (deg)", "slope", "45"), ("J-pole, collinear: distance (mm)", "gap", ""), ("Collinear: straight parts", "parts", "2")]
    EMPTY = ("wire", "coat", "gap")

    class App(tk.Tk):
        def __init__(self):
            super().__init__(); self.title(TITLE); self.geometry("1240x840"); self.minsize(980, 680); self.v = {}; self.antenna = self.rows = None
            L = ttk.Frame(self, padding=6); L.pack(side=tk.LEFT, fill=tk.Y); R = ttk.Frame(self, padding=(0, 6, 6, 6)); R.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            box = ttk.LabelFrame(L, text="Antenna"); box.pack(fill=tk.X, pady=4); self.kind = tk.StringVar(value=KINDS[0]); ttk.Combobox(box, textvariable=self.kind, values=KINDS, state="readonly", width=36).pack(fill=tk.X, padx=4, pady=3); self.kind.trace_add("write", lambda *_: self.on_run())
            box = self._group(L, "Frequency and wire", MAIN); ttk.Label(box, text="An empty thickness takes a usual size. Leave the insulation empty for bare wire. PVC is counted with a dielectric constant of 3.0, PE with 2.3.", wraplength=260, foreground=G).grid(row=9, column=0, columnspan=2, sticky="w", padx=4, pady=2)
            self.plastic = tk.StringVar(value="PVC"); ttk.Combobox(box, textvariable=self.plastic, values=list(PLASTIC), state="readonly", width=10).grid(row=8, column=0, columnspan=2, sticky="ew", padx=4, pady=2); self._group(L, "Shape", SHAPE)
            f = ttk.Frame(L); f.pack(fill=tk.X, pady=(4, 0)); self._buttons(f, (("Calculate", self.on_run), ("Export...", self.on_export), ("Construct in CST", self.on_cst))); self.bind("<Return>", lambda _: self.on_run())
            self.status = tk.StringVar(); ttk.Label(L, textvariable=self.status, wraplength=280, foreground=INK).pack(fill=tk.X, pady=6)
            f = ttk.Frame(R); f.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0)); self.text = tk.Text(f, height=17, wrap="none", font="TkFixedFont", relief="flat", bg="white", fg=INK); y = ttk.Scrollbar(f, command=self.text.yview); self.text.configure(yscrollcommand=y.set, state="disabled"); y.pack(side=tk.RIGHT, fill=tk.Y); self.text.pack(fill=tk.X, expand=True)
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
            v = {k: self.number(k) for k in self.v}; v["kind"] = KINDS.index(self.kind.get()); v["eps"] = PLASTIC[self.plastic.get()]
            if v["parts"] != int(v["parts"]):
                raise DesignError("The collinear antenna has 2 to 4 straight parts.")
            v["parts"] = int(v["parts"])
            if self.antenna is not None and v == self.values:
                return self.antenna
            self.say("Working..."); s = Simple(**v); r = s.summary(); rows = s.sweep(progress=self.say); self.antenna, self.values, self.rows = s, v, rows
            for t, f in (("Model", lambda g: plot_model(g, s)), ("Pattern", lambda g: plot_pattern(g, s)), ("Frequency", lambda g: plot_sweep(g, s, rows))):
                f(self.tab[t][0]); self.tab[t][1].draw_idle()
            self.text.configure(state="normal"); self.text.delete("1.0", "end"); self.text.insert("1.0", report(s, r, rows)); self.text.configure(state="disabled"); self.status.set("Done."); return s

        # -- buttons
        def on_run(self):
            self.attempt(self.run)

        def on_export(self):
            def job():
                s = self.run(); p = filedialog.asksaveasfilename(title="Name for all files", initialfile="antenna")
                if p:
                    self.status.set("Written: " + ", ".join(os.path.basename(q) for q in ex.export_all(p, s, self.rows)))
            self.attempt(job)

        def on_cst(self):
            def job():
                s = self.run(); d = 0.25 if s.kind < 2 else 0.15; ex.construct_in_cst(s, (1 - d) * s.freq, (1 + d) * s.freq, progress=self.say); self.status.set("The model is open in CST. Check the mesh, then start the solver.")
            self.attempt(job)

    return App()


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def main(argv: Optional[List[str]] = None) -> int:
    names = ("ground", "dipole", "jpole", "collinear"); p = argparse.ArgumentParser(description="Simple antennas. Without options the window opens.", formatter_class=lambda prog: argparse.HelpFormatter(prog, max_help_position=30))
    p.add_argument("--kind", choices=names, default="ground", help="ground plane (ground), dipole, J-pole (jpole) or collinear"); p.add_argument("--freq", type=float, default=1090, help="frequency in MHz (1090)"); p.add_argument("--wire", type=float, help="thickness of the wire in mm (suits the frequency)"); p.add_argument("--coat", type=float, help="thickness with the insulation in mm (bare wire)")
    p.add_argument("--plastic", choices=list(PLASTIC), default="PVC", help="insulation (PVC)"); p.add_argument("--radials", type=int, default=4, help="ground plane: number of lower wires, 3 to 8 (4)"); p.add_argument("--slope", type=float, default=45, help="ground plane: slope of the lower wires in degrees, 0 to 60 (45)"); p.add_argument("--gap", type=float, help="J-pole and collinear: distance of the two wires in mm (suits the wire)"); p.add_argument("--parts", type=int, default=2, choices=(2, 3, 4), help="collinear: straight parts (2)")
    p.add_argument("--out", metavar="NAME", help="writes all files with this name"); p.add_argument("--png", metavar="FILE", help="saves the pictures: FILE_model.png ..."); p.add_argument("--cst", action="store_true", help="builds the model in CST (Windows)")
    argv = sys.argv[1:] if argv is None else argv; q = p.parse_args(argv)
    if not argv:
        make_window().mainloop(); return 0
    try:
        s = Simple(names.index(q.kind), q.freq, q.wire, q.coat, PLASTIC[q.plastic], q.radials, q.slope, q.gap, q.parts); rows = s.sweep(); print(report(s, s.summary(), rows))
        if q.out:
            print("Written: " + ", ".join(ex.export_all(q.out, s, rows)))
        if q.png:
            import matplotlib
            matplotlib.use("Agg")
            from matplotlib.figure import Figure
            base, end = os.path.splitext(q.png)
            for name, draw in (("model", lambda g: plot_model(g, s)), ("pattern", lambda g: plot_pattern(g, s)), ("frequency", lambda g: plot_sweep(g, s, rows))):
                fig = Figure(figsize=(10, 5.2), dpi=130); draw(fig); fig.savefig(f"{base}_{name}{end or '.png'}")
        if q.cst:
            d = 0.25 if s.kind < 2 else 0.15; ex.construct_in_cst(s, (1 - d) * s.freq, (1 + d) * s.freq, progress=print)
    except (DesignError, RuntimeError, OSError) as e:
        print(f"Not done: {e}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
