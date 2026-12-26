#!/usr/bin/env python3
"""
cassegrain_antenna_tool.py - Cassegrain dish: window and command line.

    python cassegrain_antenna_tool.py                                             opens the window
    python cassegrain_antenna_tool.py --freq 14 --diameter 4.5 --out dish         sizes, results and all files
    python cassegrain_antenna_tool.py --freq 30 --diameter 2.4 --angle 25 --taper 14 --png dish.png
    python cassegrain_antenna_tool.py -h                                          all options

Needs numpy and matplotlib.  The window also needs Tkinter.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Dict, List, Optional

import numpy as np

import cassegrain_antenna as ca
import cassegrain_antenna_export as ex
from cassegrain_antenna import Cassegrain, DesignError

INK, A, B, G = "#17262E", "#1C6E8C", "#C8641B", "#7A8A93"
TITLE = "Cassegrain antenna designer"


# --------------------------------------------------------------------------- #
# report
# --------------------------------------------------------------------------- #
def report(c: Cassegrain, e: Dict[str, float], s: Dict[str, object]) -> str:
    loss = lambda k: f"{100 * e[k]:5.1f} %   {10 * math.log10(e[k]) + 0.0:5.2f} dB"; where = f"{c.feed_z:.0f} mm above the vertex of the dish" if c.feed_z >= 0 else f"{-c.feed_z:.0f} mm behind the vertex of the dish"; size = c.D / c.lam
    out = [f"Cassegrain antenna, {c.diameter:g} m at {c.freq:g} GHz ({size:.0f} wavelengths)", "", "Geometry",
           f"  dish                   focal length {c.F:.0f} mm (f/D {c.fd:g}), {c.depth:.0f} mm deep", f"  subreflector           {c.sub:.0f} mm across ({c.sub / c.lam:.1f} wavelengths), {c.sub_depth:.1f} mm deep" + (", best size" if c.auto else ""), f"  its lowest point       {c.sub_z:.0f} mm above the vertex of the dish",
           f"  feed                   {where}, sees the subreflector under +-{c.feed_angle:g} deg", f"  feed horn              at least {c.horn:.0f} mm across", f"  works like             a single dish with f/D {c.M * c.fd:.2f} (magnification {c.M:.2f}, eccentricity {c.ecc:.4f})", "",
           f"Results at {c.freq:g} GHz", f"  gain                   {e['gain']:.1f} dBi", f"  beam width             {e['beamwidth']:.3f} deg", f"  first sidelobe         {e['sidelobe']:.1f} dB at {e['sidelobe_angle']:.2f} deg",
           f"  sidelobe peaks         {math.floor(100 * s['share'] + 1e-9)} % below 29 - 25 log(angle), from {s['first']:.2g} to 20 deg" + (" (ITU-R S.580 asks for 90 %)"), "", "Where the gain goes", f"  past the subreflector  {loss('past_sub')}", f"  past the dish          {loss('past_dish')}", f"  uneven illumination    {loss('illumination')}",
           f"  subreflector in the way{loss('blockage')}", f"  supports               {loss('supports')}", f"  surface errors         {loss('surface')}", f"  together               {loss('total')}"]
    if c.horn_shadow > c.sub:
        out += ["", "The feed horn blocks more of the dish than the subreflector. Choose a larger subreflector or a larger feed angle."]
    if size < 100:
        out += ["", "Edge effects are strong in a dish of less than 100 wavelengths, so the gain can be off by some tenths of a dB."]
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- #
# pictures
# --------------------------------------------------------------------------- #
def _clean(ax):
    for q in ("top", "right"):
        ax.spines[q].set_visible(False)
    ax.grid(True, lw=0.5, color="#DDE3E6"); ax.set_axisbelow(True)


def plot_section(fig, c: Cassegrain) -> None:
    """Cut through the antenna, with rays from the feed.  The dish looks up"""
    fig.clear(); ax = fig.add_axes([0.08, 0.13, 0.89, 0.78]); r = np.linspace(-c.D / 2, c.D / 2, 201); q = np.linspace(-c.sub / 2, c.sub / 2, 81)
    for k in (-1, -0.66, -0.33, 0.33, 0.66, 1):
        x, z = np.array(c.ray(abs(k) * c.feed_angle * 0.995)).T; ax.plot(math.copysign(1, k) * x, z, color=B, lw=0.9)
    ax.plot(r, c.dish_profile(r)[0], color=A, lw=3, solid_capstyle="round"); ax.plot(q, c.sub_profile(q)[0], color=A, lw=3, solid_capstyle="round"); h, l = c.horn / 2, 2.2 * c.horn; ax.fill([h, h / 3, -h / 3, -h], [c.feed_z, c.feed_z - l, c.feed_z - l, c.feed_z], color=G); ax.plot([0], [c.F], "+", color=INK)
    ax.annotate("focus of the dish", (0, c.F), xytext=(6, 6), textcoords="offset points", fontsize=8, color=INK); ax.annotate("feed", (h, c.feed_z - l / 2), xytext=(6, -3), textcoords="offset points", fontsize=8, color=INK); ax.set_aspect("equal"); ax.set_ylim(-0.04 * c.F, 1.12 * c.F); _clean(ax); ax.set_xlabel("radius (mm)"); ax.set_ylabel("height above the vertex (mm)"); ax.set_title(f"Dish {c.diameter:g} m, subreflector {c.sub:.0f} mm", fontsize=11)


def plot_beam(fig, c: Cassegrain) -> None:
    fig.clear(); ax = fig.add_subplot(111); w = 57.3 / (c.D / c.lam); t = np.linspace(-10 * w, 10 * w, 1201); f = c._pattern(abs(t)); d = lambda v: 10 * np.log10(np.maximum(abs(v) ** 2, 1e-9)); g = d(f[0]); ax.plot(t, g, color=A, lw=1.8, label="co-polar"); ax.plot(t, d(f[1]), color=B, lw=1.1, ls="--", label="cross-polar"); ax.set_ylim(g.max() - 60, g.max() + 3); ax.set_xlim(t[0], t[-1])
    _clean(ax); ax.set_xlabel("angle from the axis (deg)"); ax.set_ylabel("gain (dBi)"); ax.legend(frameon=False, fontsize=9); ax.set_title(f"Main beam at {c.freq:g} GHz, without supports and surface errors", fontsize=11); fig.tight_layout()


def plot_sidelobes(fig, c: Cassegrain, s: Dict[str, object]) -> None:
    fig.clear(); ax = fig.add_subplot(111); t = np.linspace(0, ca.WIDE, int(ca.WIDE * c.D / c.lam / 57.3 * 6)); ax.plot(t, c.gain(t), color=A, lw=0.6, alpha=0.55); ax.plot(s["angle"], s["gain"], "o", color=A, ms=2.5, label="sidelobe peaks"); a = np.linspace(s["first"], ca.WIDE, 400); ax.plot(a, ca.itu_line(a), color=B, lw=1.8, label="ITU-R S.580, from 20 deg S.465")
    ax.set_ylim(-35, 45); ax.set_xlim(0, ca.WIDE); _clean(ax); ax.set_xlabel("angle from the axis (deg)"); ax.set_ylabel("gain (dBi)"); ax.legend(frameon=False, fontsize=9); ax.set_title(f"{math.floor(100 * s['share'] + 1e-9)} % of the peaks up to 20 deg are below the line", fontsize=11); fig.tight_layout()


# --------------------------------------------------------------------------- #
# window
# --------------------------------------------------------------------------- #
def make_window():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    from matplotlib.figure import Figure

    DISH = [("Frequency (GHz)", "freq", "14"), ("Dish diameter (m)", "diameter", "4.5"), ("f/D of the dish", "fd", "0.35")]
    FEED = [("Feed angle (deg)", "feed_angle", "25"), ("Edge taper (dB)", "taper", "12"), ("Subreflector (mm)", "sub", "")]
    REAL = [("Surface error (mm rms)", "rms", "0.3"), ("Supports (% of the dish)", "struts", "2")]

    class App(tk.Tk):
        def __init__(self):
            super().__init__(); self.title(TITLE); self.geometry("1240x860"); self.minsize(980, 700); self.v = {}; self.dish = self.values = None
            L = ttk.Frame(self, padding=6); L.pack(side=tk.LEFT, fill=tk.Y); R = ttk.Frame(self, padding=(0, 6, 6, 6)); R.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            self._group(L, "Dish", DISH); box = self._group(L, "Feed and subreflector", FEED); ttk.Label(box, text="Leave the subreflector empty for the best size.", wraplength=250, foreground=G).grid(row=9, column=0, columnspan=2, sticky="w", padx=4, pady=2); self._group(L, "Imperfections", REAL)
            f = ttk.Frame(L); f.pack(fill=tk.X, pady=(4, 0)); self._buttons(f, (("Calculate", self.on_run), ("Export...", self.on_export), ("Construct in CST", self.on_cst))); self.bind("<Return>", lambda _: self.on_run())
            self.status = tk.StringVar(); ttk.Label(L, textvariable=self.status, wraplength=270, foreground=INK).pack(fill=tk.X, pady=6)
            f = ttk.Frame(R); f.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0)); self.text = tk.Text(f, height=20, wrap="none", font="TkFixedFont", relief="flat", bg="white", fg=INK); y = ttk.Scrollbar(f, command=self.text.yview); self.text.configure(yscrollcommand=y.set, state="disabled"); y.pack(side=tk.RIGHT, fill=tk.Y); self.text.pack(fill=tk.X, expand=True)
            self.nb = ttk.Notebook(R); self.nb.pack(fill=tk.BOTH, expand=True); self.tab = {}
            for t in ("Section", "Main beam", "Sidelobes"):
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
            name = next(t for t, k, _ in DISH + FEED + REAL if k == key).split(" (")[0]; t = self.v[key].get().strip()
            if not t and key == "sub":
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
            v = {k: self.number(k) for k in self.v}
            if self.dish is not None and v == self.values:
                return self.dish
            self.say("Working..."); c = Cassegrain(**v); e = c.solve(); s = c.sidelobes(); self.dish, self.values = c, v
            for t, f in (("Section", lambda g: plot_section(g, c)), ("Main beam", lambda g: plot_beam(g, c)), ("Sidelobes", lambda g: plot_sidelobes(g, c, s))):
                f(self.tab[t][0]); self.tab[t][1].draw_idle()
            self.text.configure(state="normal"); self.text.delete("1.0", "end"); self.text.insert("1.0", report(c, e, s)); self.text.configure(state="disabled"); self.status.set("Done."); return c

        # -- buttons
        def on_run(self):
            self.attempt(self.run)

        def on_export(self):
            def job():
                c = self.run(); p = filedialog.asksaveasfilename(title="Name for all files", initialfile="cassegrain")
                if p:
                    self.status.set("Written: " + ", ".join(os.path.basename(q) for q in ex.export_all(p, c)))
            self.attempt(job)

        def on_cst(self):
            self.attempt(lambda: (lambda c: (ex.construct_in_cst(c, 0.95 * c.freq, 1.05 * c.freq, progress=self.say), self.status.set("The model is open in CST. Import the feed file (ending in _feed.ffs) as a far-field source.")))(self.run()))

    return App()


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Cassegrain antenna designer. Without options the window opens.", formatter_class=lambda prog: argparse.HelpFormatter(prog, max_help_position=30))
    p.add_argument("--freq", type=float, default=14.0, help="frequency in GHz (14)"); p.add_argument("--diameter", type=float, default=4.5, help="diameter of the dish in m (4.5)"); p.add_argument("--fd", type=float, default=0.35, help="focal length / diameter of the dish (0.35)"); p.add_argument("--angle", type=float, default=25.0, help="half angle under which the feed sees the subreflector (25 deg)")
    p.add_argument("--taper", type=float, default=12.0, help="how much weaker the feed is at the edge of the subreflector (12 dB)"); p.add_argument("--sub", type=float, help="diameter of the subreflector in mm (the best one)"); p.add_argument("--rms", type=float, default=0.3, help="surface error in mm rms (0.3)"); p.add_argument("--struts", type=float, default=2.0, help="share of the dish that the supports block, in %% (2)")
    p.add_argument("--out", metavar="NAME", help="writes all files with this name"); p.add_argument("--png", metavar="FILE", help="saves the pictures: FILE_section.png ..."); p.add_argument("--cst", action="store_true", help="builds the model in CST (Windows)")
    argv = sys.argv[1:] if argv is None else argv; q = p.parse_args(argv)
    if not argv:
        make_window().mainloop(); return 0
    try:
        c = Cassegrain(q.freq, q.diameter, q.fd, q.angle, q.taper, q.sub, q.rms, q.struts); s = c.sidelobes(); print(report(c, c.solve(), s))
        if q.out:
            print("Written: " + ", ".join(ex.export_all(q.out, c)))
        if q.png:
            import matplotlib
            matplotlib.use("Agg")
            from matplotlib.figure import Figure
            base, end = os.path.splitext(q.png)
            for name, draw in (("section", lambda g: plot_section(g, c)), ("beam", lambda g: plot_beam(g, c)), ("sidelobes", lambda g: plot_sidelobes(g, c, s))):
                fig = Figure(figsize=(10, 5.6), dpi=130); draw(fig); fig.savefig(f"{base}_{name}{end or '.png'}")
        if q.cst:
            ex.construct_in_cst(c, 0.95 * c.freq, 1.05 * c.freq, progress=print)
    except (DesignError, RuntimeError, OSError) as e:
        print(f"Not done: {e}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
