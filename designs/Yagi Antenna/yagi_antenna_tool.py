#!/usr/bin/env python3
"""
yagi_antenna_tool.py - Yagi antenna for a 50 ohm cable: window and command line.

    python yagi_antenna_tool.py                                          opens the window
    python yagi_antenna_tool.py --freq 437 --rods 7 --out yagi           sizes, results and all files
    python yagi_antenna_tool.py --freq 145.9 --rods 5 --mount 1 --boom 20 --png yagi.png
    python yagi_antenna_tool.py -h                                       all options

Needs numpy and matplotlib.  The window also needs Tkinter.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Dict, List, Optional, Sequence

import numpy as np

import yagi_antenna as ya
import yagi_antenna_export as ex
from yagi_antenna import MOUNTS, DesignError, Yagi, band

INK, A, B, G = "#17262E", "#1C6E8C", "#C8641B", "#7A8A93"
TITLE = "Yagi antenna designer"


# --------------------------------------------------------------------------- #
# report
# --------------------------------------------------------------------------- #
def _range(rows, y: Yagi, key: str, level: float, above: bool = False) -> str:
    b = band(rows, y.freq, key, level, above)
    if not b:
        return "not at this frequency"
    n = 1 if y.freq < 1000 else 0; return (f"{b[0]:.{n}f}" if b[0] else f"<{rows[0]['freq']:.{n}f}") + " to " + (f"{b[1]:.{n}f}" if b[1] else f">{rows[-1]['freq']:.{n}f}") + " MHz"


def report(y: Yagi, s: Dict[str, float], rows: Sequence[Dict[str, float]]) -> str:
    out = [f"Yagi antenna for {y.freq:g} MHz, {y.rods} rods of {y.rod:g} mm, boom {y.boom:g} mm wide", f"{MOUNTS[y.mount]}", "", "Cutting list                from the end   length"]
    out += [f"  {n:<14}{z:>22.0f} mm {l:>7.1f} mm" + (f"   {q}" if q else "") for n, z, l, q in ex.cutting_list(y)] + [f"  boom                                {y.length:>7.0f} mm", ""]
    lobe = lambda v: f"{v:.0f} dB below the main beam" if v < 90 else "none"
    return "\n".join(out + [f"Results at {y.freq:g} MHz", f"  gain                   {s['gain']:.1f} dBi", f"  beam width             {s['along']:.0f} deg in the plane of the rods, {s['across']:.0f} deg across it", f"  strongest side lobe    {lobe(s['side'])}", f"  strongest lobe behind  {lobe(s['behind'])}",
                            f"  S11 at 50 ohm          {s['s11']:.0f} dB ({s['r']:.0f} {'-' if s['x'] < 0 else '+'} j{abs(s['x']):.0f} ohm)", "", "Range", f"  gain at most 1 dB down {_range(rows, y, 'gain', s['gain'] - 1, True)}", f"  S11 below -10 dB       {_range(rows, y, 's11', -10)}"]) + "\n"


# --------------------------------------------------------------------------- #
# pictures
# --------------------------------------------------------------------------- #
def _clean(ax):
    for q in ("top", "right"):
        ax.spines[q].set_visible(False)
    ax.grid(True, lw=0.5, color="#DDE3E6"); ax.set_axisbelow(True)


def plot_model(fig, y: Yagi) -> None:
    """The antenna as shaded triangles from back to front, with a plan of the rods below it"""
    from matplotlib.collections import PolyCollection
    fig.clear(); S = ex.solids(y); grey, copper, wood = (0.74, 0.77, 0.81), (0.85, 0.47, 0.22), (0.80, 0.64, 0.40); col = lambda k: ((wood if not y.mount else (0.62, 0.66, 0.71)) if k == "boom" else copper if k in ("rod 2", "rod 3") else grey)
    parts = [(T, col(k)) for k, T in S.items()] + ([(np.concatenate([ex.Holder(y, i == 1).triangles() + [0, -y.rise, z] for i, z in enumerate(y.x)]), (0.93, 0.93, 0.90))] if y.mount < 2 else [])
    a, b = math.radians(-58), math.radians(24); view = np.array([-math.cos(b) * math.sin(a), math.sin(b), math.cos(b) * math.cos(a)]); right = np.array([math.cos(a), 0, math.sin(a)]); up = np.cross(view, right); T = np.concatenate([p for p, _ in parts]); c = np.concatenate([np.tile(q, (len(p), 1)) for p, q in parts])
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]; seen = n @ view > 0; T, c, n = T[seen], c[seen], n[seen]; light = 0.45 + 0.55 * np.clip(n @ (0.45 * view + 0.8 * up - 0.35 * right), 0, 1); order = np.argsort((T @ view).mean(1))
    flat = np.stack([T @ right, T @ up], 2)[order]; ax = fig.add_axes([0.02, 0.42, 0.96, 0.50]); ax.add_collection(PolyCollection(flat, facecolors=np.clip(c * light[:, None], 0, 1)[order], edgecolors="face", linewidths=0.4)); ax.set_aspect("equal"); ax.autoscale_view(); ax.axis("off"); ax.set_title(f"{y.rods} rods, boom {y.length:.0f} mm long", fontsize=11)
    ax = fig.add_axes([0.06, 0.13, 0.90, 0.24]); ax.plot([-y.end, y.x[-1] + y.end], [0, 0], color=G, lw=3, solid_capstyle="butt")
    for i, (z, l) in enumerate(zip(y.x, y.cut)):
        ax.plot([z, z], [-l / 2, l / 2], color=B if i == 1 else INK, lw=2.4); ax.text(z, l / 2 + 0.05 * y.cut[0], f"{l:.0f}", ha="center", va="bottom", fontsize=8, color=INK)
    ax.set_xlim(-y.end * 1.6, y.x[-1] + y.end * 1.6); ax.set_ylim(-0.62 * y.cut[0], 0.78 * y.cut[0]); ax.set_xticks(y.x); ax.set_xticklabels([f"{z:.0f}" if i != 1 or y.rods < 13 else "" for i, z in enumerate(y.x)], fontsize=8); ax.set_yticks([])
    for q in ("top", "right", "left"):
        ax.spines[q].set_visible(False)
    ax.set_xlabel("mm from the reflector; lengths of the rods above them", fontsize=9)


def plot_pattern(fig, y: Yagi) -> None:
    fig.clear(); t, a, b = y.pattern(); ax = fig.add_subplot(111); ax.plot(t, a, color=A, lw=2, label="in the plane of the rods"); ax.plot(t, b, color=B, lw=2, ls="--", label="across it"); ax.set_ylim(a[0] - 40, a[0] + 3); ax.set_xlim(0, 180); ax.set_xticks(range(0, 181, 30)); _clean(ax)
    ax.set_xlabel("angle from the beam (deg)"); ax.set_ylabel("gain (dBi)"); ax.legend(frameon=False, fontsize=9); ax.set_title(f"Pattern at {y.freq:g} MHz", fontsize=11); fig.tight_layout()


def plot_sweep(fig, y: Yagi, rows: Sequence[Dict[str, float]]) -> None:
    fig.clear(); f = [r["freq"] for r in rows]
    for i, (key, name, colour, low, high, line) in enumerate((("gain", "gain (dBi)", A, None, None, None), ("back", "front to back (dB)", B, 0, 40, None), ("s11", "S11 (dB)", G, -40, 0, -10))):
        ax = fig.add_subplot(1, 3, i + 1); v = [r[key] for r in rows]; ax.plot(f, v, color=colour, lw=2); _clean(ax); ax.set_xlabel("frequency (MHz)"); ax.set_title(name, fontsize=11); ax.axvline(y.freq, color=G, lw=0.8, ls="--"); ax.set_xlim(f[0], f[-1]); ax.set_ylim(*((max(v) - 6, max(v) + 1) if low is None else (low, high)))
        if line is not None:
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

    MAIN = [("Frequency (MHz)", "freq", "437"), ("Number of rods", "rods", "7"), ("Thickness of the rods (mm)", "rod", "4")]
    MORE = [("Width of the boom (mm)", "boom", "15")]

    class App(tk.Tk):
        def __init__(self):
            super().__init__(); self.title(TITLE); self.geometry("1240x840"); self.minsize(980, 680); self.v = {}; self.yagi = self.rows = None
            L = ttk.Frame(self, padding=6); L.pack(side=tk.LEFT, fill=tk.Y); R = ttk.Frame(self, padding=(0, 6, 6, 6)); R.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            box = self._group(L, "Antenna", MAIN); ttk.Label(box, text="Reflector and driven rod count too. Leave thickness or width empty for ones that suit the frequency.", wraplength=260, foreground=G).grid(row=9, column=0, columnspan=2, sticky="w", padx=4, pady=2)
            box = self._group(L, "Boom", MORE); self.mount = tk.StringVar(value=MOUNTS[0]); ttk.Combobox(box, textvariable=self.mount, values=MOUNTS, state="readonly", width=36).grid(row=5, column=0, columnspan=2, sticky="ew", padx=4, pady=3)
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
            name = next(t for t, k, _ in MAIN + MORE if k == key).split(" (")[0]; t = self.v[key].get().strip()
            if not t and key in ("rod", "boom"):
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
            v = {k: self.number(k) for k in self.v}; v["mount"] = MOUNTS.index(self.mount.get())
            if self.yagi is not None and v == self.values:
                return self.yagi
            self.say("Working..."); y = Yagi(**v); s = y.summary(); rows = y.sweep(progress=self.say); self.yagi, self.values, self.rows = y, v, rows
            for t, f in (("Model", lambda g: plot_model(g, y)), ("Pattern", lambda g: plot_pattern(g, y)), ("Frequency", lambda g: plot_sweep(g, y, rows))):
                f(self.tab[t][0]); self.tab[t][1].draw_idle()
            self.text.configure(state="normal"); self.text.delete("1.0", "end"); self.text.insert("1.0", report(y, s, rows)); self.text.configure(state="disabled"); self.status.set("Done."); return y

        # -- buttons
        def on_run(self):
            self.attempt(self.run)

        def on_export(self):
            def job():
                y = self.run(); p = filedialog.asksaveasfilename(title="Name for all files", initialfile="yagi")
                if p:
                    self.status.set("Written: " + ", ".join(os.path.basename(q) for q in ex.export_all(p, y, self.rows)))
            self.attempt(job)

        def on_cst(self):
            self.attempt(lambda: (lambda y: (ex.construct_in_cst(y, 0.85 * y.freq, 1.15 * y.freq, progress=self.say), self.status.set("The model is open in CST. Check the mesh, then start the solver.")))(self.run()))

    return App()


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Yagi antenna designer. Without options the window opens.", formatter_class=lambda prog: argparse.HelpFormatter(prog, max_help_position=30))
    p.add_argument("--freq", type=float, default=437, help="frequency in MHz (437)"); p.add_argument("--rods", type=int, default=7, help="number of rods with reflector and driven rod, 3 to 20 (7)"); p.add_argument("--rod", type=float, help="thickness of the rods in mm (about 0.006 wavelengths)")
    p.add_argument("--mount", type=int, default=0, choices=range(4), help="0 " + ", ".join(f"{i} {t}" for i, t in enumerate(MOUNTS)).replace("0 ", "", 1).replace("Wood", "wood").replace("Metal", "metal")); p.add_argument("--boom", type=float, help="width of the square boom in mm (suits the frequency)")
    p.add_argument("--out", metavar="NAME", help="writes all files with this name"); p.add_argument("--png", metavar="FILE", help="saves the pictures: FILE_model.png ..."); p.add_argument("--cst", action="store_true", help="builds the model in CST (Windows)")
    argv = sys.argv[1:] if argv is None else argv; q = p.parse_args(argv)
    if not argv:
        make_window().mainloop(); return 0
    try:
        y = Yagi(q.freq, q.rods, q.rod, q.mount, q.boom); rows = y.sweep(); print(report(y, y.summary(), rows))
        if q.out:
            print("Written: " + ", ".join(ex.export_all(q.out, y, rows)))
        if q.png:
            import matplotlib
            matplotlib.use("Agg")
            from matplotlib.figure import Figure
            base, end = os.path.splitext(q.png)
            for name, draw in (("model", lambda g: plot_model(g, y)), ("pattern", lambda g: plot_pattern(g, y)), ("frequency", lambda g: plot_sweep(g, y, rows))):
                fig = Figure(figsize=(10, 5.2), dpi=130); draw(fig); fig.savefig(f"{base}_{name}{end or '.png'}")
        if q.cst:
            ex.construct_in_cst(y, 0.85 * y.freq, 1.15 * y.freq, progress=print)
    except (DesignError, RuntimeError, OSError) as e:
        print(f"Not done: {e}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
