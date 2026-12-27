#!/usr/bin/env python3
"""
phased_array_tool.py - flat panel phased array of patch antennas: window and command line.

    python phased_array_tool.py                                                        opens the window
    python phased_array_tool.py --freq 10 --nx 8 --ny 8 --theta 30 --out panel         sizes, results and all files
    python phased_array_tool.py --freq 28 --nx 16 --ny 16 --side 25 --bits 4 --png panel.png
    python phased_array_tool.py -h                                                     all options

Needs numpy and matplotlib.  The window also needs Tkinter.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Dict, List, Optional

import numpy as np

import phased_array as pa
import phased_array_export as ex
from phased_array import BOARDS, TAPERS, DesignError, Panel, band

INK, A, B, G = "#17262E", "#1C6E8C", "#C8641B", "#7A8A93"
TITLE = "Phased array designer"
SIDES = {0: "All patches alike", **{v: f"Side lobes {v} dB down" for v in TAPERS if v}}
STEPS = {0: "No steps", **{v: f"{v} bits ({360 / 2 ** v:g} deg)" for v in range(2, 7)}}


# --------------------------------------------------------------------------- #
# report
# --------------------------------------------------------------------------- #
def _deg(v: Optional[float]) -> str:
    return f"{v:.1f} deg" if v is not None else "reaches the horizon"


def report(p: Panel, s: Dict[str, float], rows) -> str:
    e = p.element; b = band(rows, p.freq); f = lambda v: f"{v:.2f}"; side = f"{s['side']:.1f} dB below the beam, {s['side_theta']:.0f} deg from straight ahead" if s["side"] is not None else "none"
    span = "not at this frequency" if not b else (f(b[0]) if b[0] else f"<{f(rows[0][0])}") + " to " + (f(b[1]) if b[1] else f">{f(rows[-1][0])}") + " GHz"
    return "\n".join([f"Phased array for {p.freq:g} GHz, {p.nx} x {p.ny} patches", "", "What to build", f"  board                 {p.nx * p.step:.4g} x {p.ny * p.step:.4g} mm, {p.h:g} mm thick, dielectric constant {p.eps:g}", f"  patches               {e.side:.2f} x {e.side:.2f} mm, one every {p.step:g} mm ({p.step / p.lam:.2f} wavelengths)",
                      f"  feed pin              {e.pin:.1f} mm thick, {e.feed:.2f} mm from the middle of the patch, along the row", f"  opening around it     {e.pin * pa.HOLE:.2f} mm in the ground plane", "", f"Beam {p.theta:g} deg from straight ahead, direction {p.phi:g} deg", f"  phase steps           {s['step_x'] + 0.0:.1f} deg from patch to patch, {s['step_y'] + 0.0:.1f} deg from row to row",
                      f"  gain                  {s['gain']:.1f} dBi ({s['ahead'] - s['gain'] + 0.0:.1f} dB less than straight ahead)", f"  beam width            {_deg(s['width'])} in the plane of steering, {_deg(s['across'])} across it", f"  strongest other lobe  {side}", f"  S11 of a patch        {s['s11']:.0f} dB with all patches on", f"  no second beam        up to {s['grating']:.0f} deg in this direction" if s["grating"] < 75 else "  no second beam        at any angle up to 75 deg in this direction",
                      f"  G/T                   {s['gt']:.1f} dB/K", f"  EIRP                  {s['eirp']:.1f} dBW", f"  dish of the same gain {s['dish'] / 1000:.2f} m", "", f"S11 below -10 dB straight ahead: {span}"]) + "\n"


# --------------------------------------------------------------------------- #
# pictures
# --------------------------------------------------------------------------- #
def _clean(ax):
    for q in ("top", "right"):
        ax.spines[q].set_visible(False)
    ax.grid(True, lw=0.5, color="#DDE3E6"); ax.set_axisbelow(True)


def plot_model(fig, p: Panel) -> None:
    """The panel at an angle, and a section through one patch"""
    from matplotlib.collections import PolyCollection
    from matplotlib.patches import Rectangle
    fig.clear(); W, H, r, R, below = ex.sizes(p); s, f = p.element.side / 2, p.element.feed; a, b = math.radians(-32), math.radians(50); right = np.array([math.cos(a), math.sin(a), 0]); up = np.array([-math.sin(a) * math.sin(b), math.cos(a) * math.sin(b), math.cos(b)]); flat = lambda q: np.stack([q @ right, q @ up], -1)
    ax = fig.add_axes([0.01, 0.02, 0.52, 0.90]); box = lambda x0, x1, y0, y1, z: np.array([[(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]], float); z0 = -max(p.h, 0.02 * W); faces = [(np.array([[(-W, -H, z0), (W, -H, z0), (W, -H, p.h), (-W, -H, p.h)]], float), "#567A63"), (np.array([[(-W, -H, z0), (-W, H, z0), (-W, H, p.h), (-W, -H, p.h)]], float), "#4A6B56"), (box(-W, W, -H, H, p.h), "#7FA88C")]
    for q, c in faces:
        ax.add_collection(PolyCollection(flat(q), facecolors=c, edgecolors=c, linewidths=0.5))
    P = ex.places(p); ax.add_collection(PolyCollection(np.concatenate([flat(box(x - s, x + s, y - s, y + s, p.h)) for x, y in P]), facecolors="#D9833F", edgecolors="#B5642A", linewidths=0.4)); t = np.arange(12) / 12 * 2 * math.pi
    ax.add_collection(PolyCollection([flat(np.stack([x + f + r * np.cos(t), y + r * np.sin(t), 0 * t + p.h], 1)) for x, y in P], facecolors="#7A3A12")); ax.set_aspect("equal"); ax.autoscale_view(); ax.axis("off"); ax.set_title(f"{p.nx} x {p.ny} patches, {2 * W:.4g} x {2 * H:.4g} mm", fontsize=11)
    ax = fig.add_axes([0.57, 0.14, 0.41, 0.72]); k = p.step / 2; foil = 0.05 * p.step / 3; q = 0.42 * p.step
    for x, y, w, h, c in ((-k, 0, 2 * k, p.h, "#7FA88C"), (-k, -foil, k + f - R, foil, "#8F9BB0"), (f + R, -foil, k - f - R, foil, "#8F9BB0"), (-s, p.h, 2 * s, foil, "#D9833F"), (f - R, -q, 2 * R, q, "#F1EFE8"), (f - R - foil, -q, foil, q, "#8F9BB0"), (f + R, -q, foil, q, "#8F9BB0"), (f - r, -q, 2 * r, q + p.h, "#D9833F")):
        ax.add_patch(Rectangle((x, y), w, h, facecolor=c, edgecolor="none"))
    top = p.h + 0.16 * p.step
    ax.annotate("", (-s, top), (s, top), arrowprops=dict(arrowstyle="<->", color=INK, lw=0.9)); ax.text(0, top + 0.02 * p.step, f"patch {2 * s:.2f} mm", ha="center", va="bottom", fontsize=9, color=INK)
    for x in (0, f):
        ax.plot([x, x], [-0.62 * p.step, -0.45 * p.step] if x else [-0.62 * p.step, p.h], color=INK, lw=0.7, ls=(0, (4, 3)))
    ax.annotate(f"{f:.2f} mm", (f, -0.58 * p.step), (f + 0.08 * p.step, -0.58 * p.step), va="center", fontsize=9, color=INK); ax.text(-k, -0.16 * p.step, f"board {p.h:g} mm", fontsize=9, color=INK); ax.text(f + R + 0.05 * p.step, -0.25 * p.step, "coaxial line", fontsize=9, color=INK, va="center")
    ax.set_xlim(-k, k); ax.set_ylim(-0.68 * p.step, top + 0.14 * p.step); ax.set_aspect("equal"); ax.axis("off"); ax.set_title("Section through one patch", fontsize=11)


def plot_beam(fig, p: Panel) -> None:
    fig.clear(); db = lambda v: 10 * np.log10(np.maximum(v, 1e-9)); t = np.arange(-90, 90.25, 0.25); top = float(db(p.gain_uv(*pa.direction(p.theta, p.phi)))); ax = fig.add_axes([0.08, 0.14, 0.47, 0.76]); ax.plot(t, db(p.cut(t)), color=A, lw=2, label="plane of steering, from straight ahead"); ax.plot(t, db(p.cut(t, True)), color=B, lw=1.6, ls="--", label="across it, from the beam")
    ax.set_ylim(top - 45, top + 9); ax.set_xlim(-90, 90); ax.set_xticks(range(-90, 91, 30)); _clean(ax); ax.set_xlabel("angle (deg)"); ax.set_ylabel("gain (dBi)"); ax.legend(frameon=False, fontsize=8.5, loc="upper left"); ax.set_title(f"Beam at {p.theta:g} deg", fontsize=11)
    ax = fig.add_axes([0.585, 0.12, 0.32, 0.78]); n = 241; M = db(p.sky_map(n)); q = np.linspace(-1, 1, n); U, V = np.meshgrid(q, q, indexing="ij"); M = np.where(np.hypot(U, V) < 1, np.maximum(M, top - 40), np.nan); im = ax.pcolormesh(U, V, M, cmap="Blues", vmin=top - 40, vmax=top, shading="nearest", rasterized=True)
    for a in (30, 60, 90):
        ax.plot(math.sin(math.radians(a)) * np.cos(np.linspace(0, 2 * math.pi, 181)), math.sin(math.radians(a)) * np.sin(np.linspace(0, 2 * math.pi, 181)), color=G, lw=0.8); ax.text(0, -math.sin(math.radians(a)) + 0.02, f"{a}°", fontsize=8, ha="center", va="bottom", color=INK)
    ax.set_aspect("equal"); ax.axis("off"); ax.set_title("The whole sky, panel seen from the front", fontsize=11); fig.colorbar(im, ax=ax, fraction=0.045, pad=0.03, label="gain (dBi)")


def plot_steering(fig, p: Panel, rows) -> None:
    fig.clear(); S = np.array(p.scan()); axes = [fig.add_subplot(1, 3, i + 1) for i in range(3)]
    for ax, cols, name in ((axes[0], (1, 2), "gain (dBi)"), (axes[1], (3, 4), "S11 of a patch (dB)")):
        ax.plot(S[:, 0], S[:, cols[0]], color=A, lw=2, label="along the rows"); ax.plot(S[:, 0], S[:, cols[1]], color=B, lw=2, ls="--", label="across the rows"); _clean(ax); ax.set_xlim(0, 75); ax.set_xticks(range(0, 76, 15)); ax.set_xlabel("steering angle (deg)"); ax.set_title(name, fontsize=11); ax.legend(frameon=False, fontsize=8.5)
    axes[0].set_ylim(S[0, 1] - 15, S[0, 1] + 1.5); axes[1].set_ylim(-30, 0); ax = axes[2]; ax.plot([q[0] for q in rows], [q[1] for q in rows], color=A, lw=2); _clean(ax); ax.set_ylim(-30, 0); ax.set_xlim(rows[0][0], rows[-1][0]); ax.axhline(-10, color=INK, lw=0.8, ls=":"); ax.set_xlabel("frequency (GHz)"); ax.set_title("S11 straight ahead (dB)", fontsize=11); fig.tight_layout()


def plot_phases(fig, p: Panel) -> None:
    fig.clear(); ax = fig.add_axes([0.04, 0.05, 0.92, 0.85]); T = p.phase.T; ax.imshow(T, origin="lower", cmap="twilight", vmin=0, vmax=360, aspect="equal"); ax.set_xticks([]); ax.set_yticks([]); ax.set_title("Phase of every patch in degrees (0 to 360), seen from the front, rows from left to right", fontsize=11)
    if max(p.nx, p.ny) <= 16:
        for j in range(p.ny):
            for i in range(p.nx):
                ax.text(i, j, f"{T[j, i]:.0f}", ha="center", va="center", fontsize=9 if max(p.nx, p.ny) <= 10 else 7, color="white" if 60 < T[j, i] < 300 else INK)
    for q in ax.spines.values():
        q.set_visible(False)


PICTURES = (("Model", lambda g, p, rows: plot_model(g, p)), ("Beam", lambda g, p, rows: plot_beam(g, p)), ("Steering", plot_steering), ("Phases", lambda g, p, rows: plot_phases(g, p)))


# --------------------------------------------------------------------------- #
# window
# --------------------------------------------------------------------------- #
def make_window():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    from matplotlib.figure import Figure

    PANEL = [("Frequency (GHz)", "freq", "10"), ("Patches in a row", "nx", "8"), ("Rows", "ny", "8"), ("Distance of the patches (mm)", "step", "15")]
    BOARD = [("Dielectric constant", "eps", "3.55"), ("Loss tangent", "tan", "0.0027"), ("Thickness (mm)", "h", "1.524")]
    BEAM = [("Angle from straight ahead (deg)", "theta", "30"), ("Direction (deg)", "phi", "0")]
    RADIO = [("Noise figure (dB)", "noise", "2"), ("Power per patch (dBm)", "power", "20")]
    ALL = PANEL + BOARD + BEAM + RADIO

    class App(tk.Tk):
        def __init__(self):
            super().__init__(); self.title(TITLE); self.geometry("1280x880"); self.minsize(1040, 760); self.v = {}; self.panel = None
            L = ttk.Frame(self, padding=6); L.pack(side=tk.LEFT, fill=tk.Y); R = ttk.Frame(self, padding=(0, 6, 6, 6)); R.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            box = self._group(L, "Panel", PANEL); ttk.Label(box, text="Leave distance or thickness empty for ones that suit the frequency.", wraplength=270, foreground=G).grid(row=9, column=0, columnspan=2, sticky="w", padx=4, pady=2)
            box = self._group(L, "Board", BOARD); self.board = tk.StringVar(value="RO4003C"); c = ttk.Combobox(box, textvariable=self.board, values=list(BOARDS) + ["Other"], state="readonly"); c.grid(row=9, column=0, columnspan=2, sticky="ew", padx=4, pady=3); c.bind("<<ComboboxSelected>>", self.on_board)
            box = self._group(L, "Beam", BEAM); self.side, self.bits = tk.StringVar(value=SIDES[0]), tk.StringVar(value=STEPS[0])
            for i, (text, var, names) in enumerate((("Amplitudes", self.side, SIDES), ("Phase shifters", self.bits, STEPS))):
                ttk.Label(box, text=text).grid(row=7 + i, column=0, sticky="w", padx=(4, 6), pady=1); ttk.Combobox(box, textvariable=var, values=list(names.values()), state="readonly", width=20).grid(row=7 + i, column=1, sticky="ew", padx=(0, 4), pady=1)
            self._group(L, "Receiver and transmitter", RADIO)
            f = ttk.Frame(L); f.pack(fill=tk.X, pady=(4, 0)); self._buttons(f, (("Calculate", self.on_run), ("Export...", self.on_export), ("Construct in CST", self.on_cst))); self.bind("<Return>", lambda _: self.on_run())
            self.status = tk.StringVar(); ttk.Label(L, textvariable=self.status, wraplength=290, foreground=INK).pack(fill=tk.X, pady=6)
            f = ttk.Frame(R); f.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0)); self.text = tk.Text(f, height=21, wrap="none", font="TkFixedFont", relief="flat", bg="white", fg=INK); y = ttk.Scrollbar(f, command=self.text.yview); self.text.configure(yscrollcommand=y.set, state="disabled"); y.pack(side=tk.RIGHT, fill=tk.Y); self.text.pack(fill=tk.X, expand=True)
            self.nb = ttk.Notebook(R); self.nb.pack(fill=tk.BOTH, expand=True); self.tab = {}
            for t, _ in PICTURES:
                f = ttk.Frame(self.nb); self.nb.add(f, text=t); fig = Figure(figsize=(9.4, 4.2), dpi=100); cv = FigureCanvasTkAgg(fig, f); NavigationToolbar2Tk(cv, f, pack_toolbar=False).pack(side=tk.BOTTOM, fill=tk.X); cv.get_tk_widget().pack(fill=tk.BOTH, expand=True); self.tab[t] = (fig, cv)
            self.protocol("WM_DELETE_WINDOW", self.destroy); self.after(50, self.on_run)

        def _group(self, parent, title, rows):
            box = ttk.LabelFrame(parent, text=title); box.pack(fill=tk.X, pady=4); box.columnconfigure(1, weight=1)
            for i, (text, key, value) in enumerate(rows):
                ttk.Label(box, text=text).grid(row=i, column=0, sticky="w", padx=(4, 6), pady=1); self.v[key] = tk.StringVar(value=value); ttk.Entry(box, textvariable=self.v[key], width=10).grid(row=i, column=1, sticky="ew", padx=(0, 4), pady=1)
            return box

        def _buttons(self, box, items):
            for i, (t, c) in enumerate(items):
                box.columnconfigure(i, weight=1); ttk.Button(box, text=t, command=c).grid(row=0, column=i, sticky="ew", padx=2)

        def on_board(self, _=None):
            """A board from the list brings its own figures and a usual thickness"""
            if self.board.get() in BOARDS:
                eps, tan, _ = BOARDS[self.board.get()]; self.v["eps"].set(f"{eps:g}"); self.v["tan"].set(f"{tan:g}")
                try:
                    self.v["h"].set(f"{pa.usual_board(self.number('freq'), self.board.get()):g}")
                except DesignError:
                    pass

        def number(self, key):
            name = next(t for t, k, _ in ALL if k == key).split(" (")[0]; t = self.v[key].get().strip()
            if not t and key in ("step", "h"):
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
            """Works the panel out again if a field has changed"""
            key = lambda names, name: next(k for k, t in names.items() if t == name); v = {k: self.number(k) for k in self.v}; v["side"], v["bits"] = key(SIDES, self.side.get()), key(STEPS, self.bits.get())
            if self.panel is not None and v == self.values:
                return self.panel
            self.say("Working..."); beam = ("theta", "phi"); same = self.panel is not None and all(v[k] == self.values[k] for k in v if k not in beam)
            p = self.panel.steer(v["theta"], v["phi"]) if same else Panel(**v); s = p.summary(); self.rows = self.rows if same else p.sweep(); self.panel, self.values = p, v
            for t, draw in PICTURES:
                draw(self.tab[t][0], p, self.rows); self.tab[t][1].draw_idle()
            self.text.configure(state="normal"); self.text.delete("1.0", "end"); self.text.insert("1.0", report(p, s, self.rows)); self.text.configure(state="disabled"); self.status.set("Done."); return p

        # -- buttons
        def on_run(self):
            self.attempt(self.run)

        def on_export(self):
            def job():
                p = self.run(); q = filedialog.asksaveasfilename(title="Name for all files", initialfile="panel")
                if q:
                    self.status.set("Written: " + ", ".join(os.path.basename(n) for n in ex.export_all(q, p)))
            self.attempt(job)

        def on_cst(self):
            self.attempt(lambda: (ex.construct_in_cst(self.run(), progress=self.say), self.status.set("The model is open in CST. Check the mesh, then start the solver.")))

    return App()


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Phased array designer. Without options the window opens.", formatter_class=lambda prog: argparse.HelpFormatter(prog, max_help_position=30))
    p.add_argument("--freq", type=float, default=10, help="frequency in GHz (10)"); p.add_argument("--nx", type=int, default=8, help="patches in a row (8)"); p.add_argument("--ny", type=int, default=8, help="rows (8)"); p.add_argument("--step", type=float, help="from patch to patch in mm (half a wavelength)")
    p.add_argument("--board", choices=list(BOARDS), default="RO4003C", help="board material (RO4003C)"); p.add_argument("--eps", type=float, help="dielectric constant, if it is another board"); p.add_argument("--tan", type=float, help="its loss tangent"); p.add_argument("--height", type=float, help="thickness of the board in mm (suits the frequency)")
    p.add_argument("--theta", type=float, default=0, help="beam: angle from straight ahead in degrees, 0 to 75 (0)"); p.add_argument("--phi", type=float, default=0, help="beam: direction in degrees, 0 along the rows (0)"); p.add_argument("--side", type=int, default=0, choices=TAPERS, help="side lobes in dB below the beam, 0: all patches alike (0)"); p.add_argument("--bits", type=int, default=0, choices=(0, 2, 3, 4, 5, 6), help="bits of the phase shifters, 0: no steps (0)")
    p.add_argument("--noise", type=float, default=2, help="noise figure in dB (2)"); p.add_argument("--power", type=float, default=20, help="transmit power of the strongest patch in dBm (20)")
    p.add_argument("--out", metavar="NAME", help="writes all files with this name"); p.add_argument("--png", metavar="FILE", help="saves the pictures: FILE_model.png ..."); p.add_argument("--cst", action="store_true", help="builds the panel in CST (Windows)")
    argv = sys.argv[1:] if argv is None else argv; q = p.parse_args(argv)
    if not argv:
        make_window().mainloop(); return 0
    try:
        eps, tan, _ = BOARDS[q.board]; h = q.height or (pa.usual_board(q.freq, q.board) if q.freq > 0 else None)
        d = Panel(q.freq, q.nx, q.ny, q.step, eps if q.eps is None else q.eps, tan if q.tan is None else q.tan, h, q.side, q.bits, q.noise, q.power, theta=q.theta, phi=q.phi); rows = d.sweep(); print(report(d, d.summary(), rows))
        if q.out:
            print("Written: " + ", ".join(ex.export_all(q.out, d)))
        if q.png:
            import matplotlib
            matplotlib.use("Agg")
            from matplotlib.figure import Figure
            base, end = os.path.splitext(q.png)
            for name, draw in PICTURES:
                fig = Figure(figsize=(10.5, 4.9), dpi=130); draw(fig, d, rows); fig.savefig(f"{base}_{name.lower()}{end or '.png'}")
        if q.cst:
            ex.construct_in_cst(d, progress=print)
    except (DesignError, RuntimeError, OSError) as e:
        print(f"Not done: {e}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
