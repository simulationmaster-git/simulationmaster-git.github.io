#!/usr/bin/env python3
"""
helix_antenna_tool.py - helical antenna for circular polarisation: window and command line.

    python helix_antenna_tool.py                                         opens the window
    python helix_antenna_tool.py --freq 2.4 --turns 8 --out helix        sizes, results and all files
    python helix_antenna_tool.py --freq 1.55 --turns 5 --cup 50 --png helix.png
    python helix_antenna_tool.py -h                                      all options

Needs numpy and matplotlib.  The window also needs Tkinter.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Dict, List, Optional, Sequence

import numpy as np

import helix_antenna as ha
import helix_antenna_export as ex
from helix_antenna import HANDS, DesignError, Helix, band

INK, A, B, G = "#17262E", "#1C6E8C", "#C8641B", "#7A8A93"
TITLE = "Helical antenna designer"


# --------------------------------------------------------------------------- #
# report
# --------------------------------------------------------------------------- #
def _range(rows, h: Helix, key: str, level: float, above: bool = False) -> str:
    b = band(rows, h.freq, key, level, above)
    if not b:
        return "not at this frequency"
    n = 3 if h.freq < 1 else 2; return (f"{b[0]:.{n}f}" if b[0] else f"<{rows[0]['freq']:.{n}f}") + " to " + (f"{b[1]:.{n}f}" if b[1] else f">{rows[-1]['freq']:.{n}f}") + " GHz"


def report(h: Helix, s: Dict[str, float], rows: Sequence[Dict[str, float]]) -> str:
    l, w = h.strip; return "\n".join([
        f"Helical antenna for {h.freq:g} GHz, {h.turns} turns, {HANDS[h.hand]}", "", "Sizes",
        f"  helix diameter         {h.diameter:.1f} mm, middle of the wire to middle of the wire", f"  tube to wind it on     {h.diameter - h.wire:.1f} mm", f"  distance of the turns  {h.spacing:.1f} mm (pitch angle {h.pitch:g} deg)",
        f"  wire                   {h.wire:g} mm thick, {h.length / 1000:.2f} m long", f"  height                 {h.height:.0f} mm above the ground plane",
        f"  ground plane           {h.plate:g} mm across" + (f", with a rim {h.cup:g} mm high" if h.cup else ""), f"  hole for the wire      {ex.hole(h):.1f} mm",
        f"  matching strip         copper sheet, {l:.1f} x {w:.1f} mm, {h.start:.1f} mm above the ground plane", "                         under the first fifth of a turn, which runs level", "",
        f"Results at {h.freq:g} GHz", f"  gain                   {s['gain']:.1f} dBic", f"  beam width             {s['beamwidth']:.0f} deg", f"  axial ratio            {s['axial']:.1f} dB on the axis", f"  strongest lobe behind  {-s['back']:.0f} dB below the main beam",
        f"  S11 at 50 ohm          {s['s11']:.0f} dB ({s['r']:.0f} {'-' if s['x'] < 0 else '+'} j{abs(s['x']):.0f} ohm)", "", "Range", f"  gain at most 1 dB down {_range(rows, h, 'gain', s['gain'] - 1, True)}", f"  axial ratio below 3 dB {_range(rows, h, 'axial', 3)}", f"  S11 below -10 dB       {_range(rows, h, 's11', -10)}"]) + "\n"


# --------------------------------------------------------------------------- #
# pictures
# --------------------------------------------------------------------------- #
def _clean(ax):
    for q in ("top", "right"):
        ax.spines[q].set_visible(False)
    ax.grid(True, lw=0.5, color="#DDE3E6"); ax.set_axisbelow(True)


def plot_model(fig, h: Helix) -> None:
    """The antenna lying on its side, as shaded triangles from back to front"""
    from matplotlib.collections import PolyCollection
    fig.clear(); parts = [(ex.plate_triangles(h, 48), (0.72, 0.77, 0.80)), (ex.strip_triangles(h, 8), (0.90, 0.52, 0.22)), (ex.wire_triangles(h, 28, 8), (0.82, 0.45, 0.20))]; a, b = math.radians(-62), math.radians(24)
    # the axis of the helix points to the right and a little towards the viewer
    X = np.array([math.cos(a) * 0 + math.sin(-a), 0, math.cos(a)]); right = np.array([-math.cos(-a), 0, math.sin(-a)]); view = np.array([math.sin(-a) * math.cos(b), -math.sin(b), math.cos(-a) * math.cos(b)]); up = np.cross(view, right); T = np.concatenate([p for p, _ in parts]); c = np.concatenate([np.tile(q, (len(p), 1)) for p, q in parts])
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]; seen = n @ view > 0; T, c, n = T[seen], c[seen], n[seen]; light = 0.45 + 0.55 * np.clip(n @ (0.45 * view + 0.8 * up - 0.35 * right), 0, 1); order = np.argsort((T @ view).mean(1))
    flat = np.stack([T @ right, T @ up], 2)[order]; ax = fig.add_axes([0.02, 0.04, 0.96, 0.88]); ax.add_collection(PolyCollection(flat, facecolors=np.clip(c * light[:, None], 0, 1)[order], edgecolors="face", linewidths=0.3)); ax.set_aspect("equal"); ax.autoscale_view(); ax.axis("off")
    ax.set_title(f"{h.turns} turns, {h.diameter:.1f} mm across, {h.height:.0f} mm high, {HANDS[h.hand]}", fontsize=11)


def plot_pattern(fig, h: Helix) -> None:
    fig.clear(); s = h.solve(); t = np.arange(-180, 180.5, 1.0); ax = fig.add_subplot(111); db = lambda v: 10 * np.log10(np.maximum(v, 1e-9)); other = 1 - h.hand
    for ph, ls in ((0, "-"), (90, ":")):
        g = s.gain(abs(t), np.where(t < 0, ph + 180.0, ph)); ax.plot(t, db(g[h.hand]), color=A, lw=2 if ph == 0 else 1.3, ls=ls, label=f"{HANDS[h.hand]} (wanted), cut at {ph} deg"); ax.plot(t, db(g[other]), color=B, lw=1.5 if ph == 0 else 1.1, ls=ls, label=f"{HANDS[other]}, cut at {ph} deg")
    top = float(db(s.gain(0.0)[h.hand])[0]); ax.set_ylim(top - 40, top + 3); ax.set_xlim(-180, 180); ax.set_xticks(range(-180, 181, 45)); _clean(ax); ax.set_xlabel("angle from the axis (deg)"); ax.set_ylabel("gain (dBic)"); ax.legend(frameon=False, fontsize=8, loc="upper right"); ax.set_title(f"Pattern at {h.freq:g} GHz", fontsize=11); fig.tight_layout()


def plot_sweep(fig, h: Helix, rows: Sequence[Dict[str, float]]) -> None:
    fig.clear(); f = [r["freq"] for r in rows]
    for i, (key, name, colour, low, high, line) in enumerate((("gain", "gain (dBic)", A, None, None, None), ("axial", "axial ratio (dB)", B, 0, 6, 3), ("s11", "S11 (dB)", G, -40, 0, -10))):
        ax = fig.add_subplot(1, 3, i + 1); y = [r[key] for r in rows]; ax.plot(f, y, color=colour, lw=2); _clean(ax); ax.set_xlabel("frequency (GHz)"); ax.set_title(name, fontsize=11); ax.axvline(h.freq, color=G, lw=0.8, ls="--"); ax.set_xlim(f[0], f[-1])
        ax.set_ylim(*((max(y) - 8, max(y) + 1) if low is None else (low, high)))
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

    MAIN = [("Frequency (GHz)", "freq", "2.4"), ("Number of turns", "turns", "8")]
    MORE = [("Wire diameter (mm)", "wire", ""), ("Pitch angle (deg)", "pitch", "13"), ("Ground plane diameter (mm)", "plate", ""), ("Height of its rim (mm)", "cup", "0")]

    class App(tk.Tk):
        def __init__(self):
            super().__init__(); self.title(TITLE); self.geometry("1240x800"); self.minsize(980, 660); self.v = {}; self.helix = self.rows = None
            L = ttk.Frame(self, padding=6); L.pack(side=tk.LEFT, fill=tk.Y); R = ttk.Frame(self, padding=(0, 6, 6, 6)); R.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            box = self._group(L, "Antenna", MAIN); ttk.Label(box, text="Polarisation").grid(row=5, column=0, sticky="w", padx=(4, 6)); self.hand = tk.StringVar(value=HANDS[0]); ttk.Combobox(box, textvariable=self.hand, values=HANDS, state="readonly", width=17).grid(row=5, column=1, sticky="ew", padx=(0, 4), pady=1)
            box = self._group(L, "Details", MORE); ttk.Label(box, text="Leave the wire and the ground plane empty for sizes that suit the frequency.", wraplength=250, foreground=G).grid(row=9, column=0, columnspan=2, sticky="w", padx=4, pady=2)
            f = ttk.Frame(L); f.pack(fill=tk.X, pady=(4, 0)); self._buttons(f, (("Calculate", self.on_run), ("Export...", self.on_export), ("Construct in CST", self.on_cst))); self.bind("<Return>", lambda _: self.on_run())
            self.status = tk.StringVar(); ttk.Label(L, textvariable=self.status, wraplength=270, foreground=INK).pack(fill=tk.X, pady=6)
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
            if not t and key in ("wire", "plate"):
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
            v = {k: self.number(k) for k in self.v}; v["hand"] = HANDS.index(self.hand.get())
            if self.helix is not None and v == self.values:
                return self.helix
            self.say("Working..."); h = Helix(**v); s = h.summary(); rows = h.sweep(progress=self.say); self.helix, self.values, self.rows = h, v, rows
            for t, f in (("Model", lambda g: plot_model(g, h)), ("Pattern", lambda g: plot_pattern(g, h)), ("Frequency", lambda g: plot_sweep(g, h, rows))):
                f(self.tab[t][0]); self.tab[t][1].draw_idle()
            self.text.configure(state="normal"); self.text.delete("1.0", "end"); self.text.insert("1.0", report(h, s, rows)); self.text.configure(state="disabled"); self.status.set("Done."); return h

        # -- buttons
        def on_run(self):
            self.attempt(self.run)

        def on_export(self):
            def job():
                h = self.run(); p = filedialog.asksaveasfilename(title="Name for all files", initialfile="helix")
                if p:
                    self.status.set("Written: " + ", ".join(os.path.basename(q) for q in ex.export_all(p, h, self.rows)))
            self.attempt(job)

        def on_cst(self):
            self.attempt(lambda: (lambda h: (ex.construct_in_cst(h, 0.7 * h.freq, 1.3 * h.freq, progress=self.say), self.status.set("The model is open in CST. Check the mesh, then start the solver.")))(self.run()))

    return App()


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Helical antenna designer. Without options the window opens.", formatter_class=lambda prog: argparse.HelpFormatter(prog, max_help_position=30))
    p.add_argument("--freq", type=float, default=2.4, help="frequency in GHz (2.4)"); p.add_argument("--turns", type=int, default=8, help="number of turns, 3 to 20 (8)"); p.add_argument("--left", action="store_true", help="left-hand circular instead of right-hand"); p.add_argument("--wire", type=float, help="wire diameter in mm (0.012 wavelengths)")
    p.add_argument("--pitch", type=float, default=13.0, help="pitch angle in degrees, 10 to 16 (13)"); p.add_argument("--plate", type=float, help="diameter of the ground plane in mm (0.8 wavelengths)"); p.add_argument("--cup", type=float, default=0.0, help="height of a rim around the ground plane in mm (0)")
    p.add_argument("--out", metavar="NAME", help="writes all files with this name"); p.add_argument("--png", metavar="FILE", help="saves the pictures: FILE_model.png ..."); p.add_argument("--cst", action="store_true", help="builds the model in CST (Windows)")
    argv = sys.argv[1:] if argv is None else argv; q = p.parse_args(argv)
    if not argv:
        make_window().mainloop(); return 0
    try:
        h = Helix(q.freq, q.turns, q.wire, q.pitch, int(q.left), q.plate, q.cup); rows = h.sweep(); print(report(h, h.summary(), rows))
        if q.out:
            print("Written: " + ", ".join(ex.export_all(q.out, h, rows)))
        if q.png:
            import matplotlib
            matplotlib.use("Agg")
            from matplotlib.figure import Figure
            base, end = os.path.splitext(q.png)
            for name, draw in (("model", lambda g: plot_model(g, h)), ("pattern", lambda g: plot_pattern(g, h)), ("frequency", lambda g: plot_sweep(g, h, rows))):
                fig = Figure(figsize=(10, 5.2), dpi=130); draw(fig); fig.savefig(f"{base}_{name}{end or '.png'}")
        if q.cst:
            ex.construct_in_cst(h, 0.7 * h.freq, 1.3 * h.freq, progress=print)
    except (DesignError, RuntimeError, OSError) as e:
        print(f"Not done: {e}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
