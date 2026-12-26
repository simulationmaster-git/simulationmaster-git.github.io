#!/usr/bin/env python3
"""
slotted_waveguide_tool.py - slots in the narrow wall of a waveguide: window and command line.

    python slotted_waveguide_tool.py                                         opens the window
    python slotted_waveguide_tool.py --slots data.txt --out example          model of a slot file, as in the MATLAB version
    python slotted_waveguide_tool.py --design 10 --freq 10 --sidelobes 25 --out array --png array.png
    python slotted_waveguide_tool.py -h                                      all options

Needs numpy and matplotlib.  The window also needs Tkinter.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from typing import List, Optional, Sequence

import numpy as np

import slotted_waveguide as sw
import slotted_waveguide_export as ex
from slotted_waveguide import C0, WAVEGUIDES, Antenna, DesignError, Guide, Slot

INK, A, B, G = "#17262E", "#1C6E8C", "#C8641B", "#7A8A93"
BRASS, SHADE, DARK = "#E3B75F", "#C99B45", "#4A3A1C"
TITLE = "Slotted waveguide designer"


# --------------------------------------------------------------------------- #
# report
# --------------------------------------------------------------------------- #
def report(a: Antenna) -> str:
    g, s, f = a.guide, a.slots, a.freq; lam = C0 / f
    out = [f"Waveguide {g.a:g} x {g.b:g} mm inside, wall {g.wall:g} mm, {g.length:.2f} mm long, {len(s)} slot{'s' if len(s) != 1 else ''}"]
    if lam >= 2 * g.a:
        return out[0] + f"\n\nNo estimates: this waveguide carries no wave at {f:g} GHz, only above {C0 / 2 / g.a:.3g} GHz.\n"
    lg = lam / math.sqrt(1 - (lam / 2 / g.a) ** 2); out.append(f"At {f:g} GHz: wavelength {lam:.2f} mm, in the waveguide {lg:.2f} mm")
    if s:
        r, e = a.excite(f); share = abs(e) ** 2; b = a.band(); left = max(0.0, 1 - abs(r) ** 2)
        at = np.sort([q.position for q in s]); rough = len(s) > 1 and bool(np.any(abs(np.diff(at) / (lg / 2) - 1) > 0.1))
        out += ["", "Estimates" + (" (rough: the slots are not half a guide wavelength apart)" if rough else ""), f"  radiated power         {100 * left:.1f} % (S11 {round(20 * math.log10(max(abs(r), 1e-3)))} dB)", "  S11 below -10 dB       " + (f"{b[0]:.3f} to {b[1]:.3f} GHz ({100 * (b[1] - b[0]) / f:.1f} %)" if b else "not at this frequency")]
        if left > 0.001:
            d = a.summary()
            out += [f"  gain                   {d['gain']:.1f} dBi" + (f" at {d['angle']:.1f} deg" if abs(d["angle"]) > 0.3 else ""), f"  beam width             {d['beamwidth']:.1f} deg along the waveguide, about {d['across']:.0f} deg across it",
                    f"  sidelobes              {d['sidelobes']:.1f} dB", f"  cross-polar lobes      {d['cross']:.1f} dB at {d['cross_angle']:.0f} deg"]
        out += ["", " slot  position  tilt    depth   width   length inside  at resonance  power", "       mm        deg     mm      mm      mm             mm            %"]
        for i, (q, p) in enumerate(zip(s, share), 1):
            L = g.b / math.cos(math.radians(q.tilt)) + 2 * (q.depth - g.wall); L0 = sw.slot_data(g.a / lam, g.b / lam, g.wall / lam, q.width / lam, q.tilt)[0] * lam
            out.append(f" {i:3d}   {q.position:8.3f}  {q.tilt:6.2f}  {q.depth:6.3f}  {q.width:6.3f}  {L:8.2f}       {L0:8.2f}      {100 * p:5.1f}" if q.depth >= g.wall else f" {i:3d}   {q.position:8.3f}  {q.tilt:6.2f}  {q.depth:6.3f}  {q.width:6.3f}  does not reach the inside of the waveguide")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- #
# pictures
# --------------------------------------------------------------------------- #
def _clean(ax):
    for q in ("top", "right"):
        ax.spines[q].set_visible(False)
    ax.grid(True, lw=0.5, color="#DDE3E6"); ax.set_axisbelow(True)


def plot_model(fig, g: Guide, slots: Sequence[Slot]) -> None:
    """The waveguide seen from the slotted side, and the slotted wall straight from the front"""
    from matplotlib.patches import Polygon
    fig.clear(); X, Y, L = g.a / 2 + g.wall, g.b / 2 + g.wall, g.length; yaw, pitch = math.radians(28), math.radians(24)
    # z runs to the right, x towards the viewer, y upwards
    flat = lambda p: (p[2] * math.cos(yaw) + p[0] * math.sin(yaw), p[1] * math.cos(pitch) - (p[0] * math.cos(yaw) - p[2] * math.sin(yaw)) * math.sin(pitch))
    ax = fig.add_axes([0.02, 0.35, 0.96, 0.56]); draw = lambda pts, c, lw=0.8: ax.add_patch(Polygon([flat(p) for p in pts], closed=True, fc=c, ec=INK, lw=lw, joinstyle="round"))
    draw([(X, -Y, 0), (X, -Y, L), (X, Y, L), (X, Y, 0)], DARK); draw([(X, Y, 0), (X, Y, L), (-X, Y, L), (-X, Y, 0)], DARK)
    order = sorted(slots, key=lambda s: -s.position); top = [(-X, Y, 0), (X, Y, 0)]; last = (0.0, 0.0); side = []
    for s in order:
        z, d, h = L - s.position, Y * math.tan(math.radians(s.tilt)), s.width / 2 / math.cos(math.radians(s.tilt)); xe = X - s.depth
        side.append([(X, -Y, last[0]), (X, -Y, z - d - h), (X, Y, z + d - h), (X, Y, last[1])]); last = (z - d + h, z + d + h); top += [(X, Y, z + d - h), (xe, Y, z + d - h), (xe, Y, z + d + h), (X, Y, z + d + h)]
        if s.depth < g.wall:
            draw([(X, -Y, z - d - h), (X, -Y, z - d + h), (X, Y, z + d + h), (X, Y, z + d - h)], SHADE)
    side.append([(X, -Y, last[0]), (X, -Y, L), (X, Y, L), (X, Y, last[1])]); draw(top + [(X, Y, L), (-X, Y, L)], BRASS)
    for q in side:
        draw(q, SHADE)
    ax.set_aspect("equal"); ax.autoscale_view(); ax.margins(0.03); ax.axis("off"); ax.set_title("open end on the left, closed end on the right", fontsize=10, color=G)
    ax = fig.add_axes([0.05, 0.13, 0.9, 0.19]); ax.add_patch(Polygon([(0, -Y), (L, -Y), (L, Y), (0, Y)], fc=SHADE, ec=INK, lw=0.8))
    for i, s in enumerate(slots, 1):
        z, d, h = s.position, -Y * math.tan(math.radians(s.tilt)), s.width / 2 / math.cos(math.radians(s.tilt)); ax.add_patch(Polygon([(z - d - h, -Y), (z - d + h, -Y), (z + d + h, Y), (z + d - h, Y)], fc=DARK, ec="none"))
        if len(slots) <= 24:
            ax.text(z, 1.25 * Y, str(i), ha="center", va="bottom", fontsize=8, color=INK)
    ax.set_xlim(L * 1.01, -L * 0.01); ax.set_aspect("equal", anchor="N"); ax.set_ylim(-1.15 * Y, 2.4 * Y); ax.set_yticks([]); ax.set_xlabel("slotted wall from the front, distance from the closed end (mm)", fontsize=9)
    for q in ("top", "right", "left"):
        ax.spines[q].set_visible(False)


def _no_estimate(fig, a: Antenna) -> bool:
    if a.slots and C0 / a.freq < 2 * a.guide.a and float(np.sum(abs(a.excite(a.freq)[1]) ** 2)) > 1e-6:
        return False
    fig.text(0.5, 0.5, "No estimate: the slots radiate nothing at this frequency", ha="center"); return True


def plot_match(fig, a: Antenna) -> None:
    fig.clear()
    if _no_estimate(fig, a):
        return
    b = a.band(); f0 = a.freq; span = min(0.12, max(0.03, 2.2 * (max(b[1] - f0, f0 - b[0]) / f0 if b else 0.05))); f = np.linspace(max(f0 * (1 - span), 1.01 * C0 / 2 / a.guide.a), f0 * (1 + span), 241); s = [max(abs(a.excite(q)[0]), 1e-3) for q in f]; gain = [a.pattern([0.0], q)[0][0] for q in f]
    ax = fig.add_subplot(121); ax.plot(f, 20 * np.log10(s), color=A, lw=2); ax.axhline(-10, color=G, lw=0.8, ls="--"); ax.set_ylim(-40, 1); _clean(ax); ax.set_xlabel("frequency (GHz)"); ax.set_ylabel("S11 (dB)")
    ax.set_title(f"Below -10 dB from {b[0]:.2f} to {b[1]:.2f} GHz" if b else "Reflection at the open end", fontsize=11)
    if b:
        ax.axvspan(*b, color=A, alpha=0.1, lw=0)
    ax = fig.add_subplot(122); ax.plot(f, 10 * np.log10(np.maximum(gain, 1e-9)), color=B, lw=2); top = 10 * math.log10(max(max(gain), 1e-9)); ax.set_ylim(top - 15, top + 1.5); _clean(ax); ax.set_xlabel("frequency (GHz)"); ax.set_ylabel("gain straight ahead (dBi)"); ax.set_title("Reflection included", fontsize=11); fig.tight_layout()


def plot_pattern(fig, a: Antenna) -> None:
    fig.clear()
    if _no_estimate(fig, a):
        return
    x = np.linspace(-90, 90, 2401); co, cross = a.pattern(x); top = 10 * math.log10(max(co.max(), cross.max())); ax = fig.add_subplot(111); ax.plot(x, 10 * np.log10(np.maximum(co, 1e-9)), color=A, lw=2, label="field along the waveguide (wanted)")
    ax.plot(x, 10 * np.log10(np.maximum(cross, 1e-9)), color=B, lw=1.3, ls="--", label="field across the waveguide"); ax.set_ylim(top - 45, top + 3); ax.set_xlim(-90, 90); ax.set_xticks(range(-90, 91, 30)); _clean(ax)
    ax.set_xlabel("angle from the front, towards the closed end (deg)"); ax.set_ylabel("gain (dBi)"); ax.legend(frameon=False, loc="upper right", fontsize=9); ax.set_title(f"Pattern along the waveguide at {a.freq:g} GHz", fontsize=11); fig.tight_layout()


# --------------------------------------------------------------------------- #
# window
# --------------------------------------------------------------------------- #
def make_window(first_file: Optional[str] = None):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    from matplotlib.figure import Figure

    GUIDE = [("Broad wall, inside (mm)", "a", "22.86"), ("Narrow wall, inside (mm)", "b", "10.16"), ("Thickness (mm)", "wall", "1"), ("Waveguide length (mm)", "length", "100")]
    DESIGN = [("Frequency (GHz)", "freq", "10"), ("Number of slots", "n", "10"), ("Sidelobes (dB, 0: equal slots)", "side", "20"), ("Slot width (mm, 0: automatic)", "width", "0")]
    CST = [("Lowest frequency (GHz)", "fmin", "9"), ("Highest frequency (GHz)", "fmax", "11")]

    class App(tk.Tk):
        def __init__(self):
            super().__init__(); self.title(TITLE); self.geometry("1280x820"); self.minsize(1000, 680); self.v = {}; self.antenna = None
            L = ttk.Frame(self, padding=6); L.pack(side=tk.LEFT, fill=tk.Y); R = ttk.Frame(self, padding=(0, 6, 6, 6)); R.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            box = self._group(L, "Waveguide", GUIDE, 1); ttk.Label(box, text="Standard size").grid(row=0, column=0, sticky="w", padx=(4, 6)); self.size = tk.StringVar(value="WR-90"); c = ttk.Combobox(box, textvariable=self.size, values=[*WAVEGUIDES, "Other"], state="readonly", width=9); c.grid(row=0, column=1, sticky="ew", padx=(0, 4), pady=1); c.bind("<<ComboboxSelected>>", self.on_size)
            box = ttk.LabelFrame(L, text="Slots: position, tilt, depth, width"); box.pack(fill=tk.BOTH, expand=True, pady=4); f = ttk.Frame(box); f.pack(fill=tk.BOTH, expand=True, padx=4, pady=(2, 0)); self.list = tk.Text(f, width=32, height=11, font="TkFixedFont", undo=True, fg=INK); y = ttk.Scrollbar(f, command=self.list.yview); self.list.configure(yscrollcommand=y.set); y.pack(side=tk.RIGHT, fill=tk.Y); self.list.pack(fill=tk.BOTH, expand=True)
            f = ttk.Frame(box); f.pack(fill=tk.X, padx=2, pady=2); self._buttons(f, (("Get element data...", self.on_file), ("Save element data...", self.on_save)))
            box = self._group(L, "Find the slots for me", DESIGN); f = ttk.Frame(box); f.grid(row=9, column=0, columnspan=2, sticky="ew", padx=2, pady=2); self._buttons(f, (("Design slots", self.on_design),))
            self._group(L, "Range in CST", CST); f = ttk.Frame(L); f.pack(fill=tk.X, pady=(4, 0)); self._buttons(f, (("Preview", self.on_preview), ("Export...", self.on_export), ("Construct in CST", self.on_cst)))
            self.status = tk.StringVar(); ttk.Label(L, textvariable=self.status, wraplength=270, foreground=INK).pack(fill=tk.X, pady=6)
            f = ttk.Frame(R); f.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0)); self.text = tk.Text(f, height=16, wrap="none", font="TkFixedFont", relief="flat", bg="white", fg=INK); y = ttk.Scrollbar(f, command=self.text.yview); self.text.configure(yscrollcommand=y.set, state="disabled"); y.pack(side=tk.RIGHT, fill=tk.Y); self.text.pack(fill=tk.X, expand=True)
            self.nb = ttk.Notebook(R); self.nb.pack(fill=tk.BOTH, expand=True); self.tab = {}
            for t in ("Model", "Match", "Pattern"):
                f = ttk.Frame(self.nb); self.nb.add(f, text=t); fig = Figure(figsize=(9, 4.6), dpi=100); cv = FigureCanvasTkAgg(fig, f); NavigationToolbar2Tk(cv, f, pack_toolbar=False).pack(side=tk.BOTTOM, fill=tk.X); cv.get_tk_widget().pack(fill=tk.BOTH, expand=True); self.tab[t] = (fig, cv)
            self.protocol("WM_DELETE_WINDOW", self.destroy); start = first_file or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.txt")
            if os.path.exists(start):
                self.open_file(start)

        def _group(self, parent, title, rows, first=0):
            box = ttk.LabelFrame(parent, text=title); box.pack(fill=tk.X, pady=4); box.columnconfigure(1, weight=1)
            for i, (text, key, value) in enumerate(rows, first):
                ttk.Label(box, text=text).grid(row=i, column=0, sticky="w", padx=(4, 6), pady=1); self.v[key] = tk.StringVar(value=value); ttk.Entry(box, textvariable=self.v[key], width=10).grid(row=i, column=1, sticky="ew", padx=(0, 4), pady=1)
            return box

        def _buttons(self, box, items):
            for i, (t, c) in enumerate(items):
                box.columnconfigure(i, weight=1); ttk.Button(box, text=t, command=c).grid(row=0, column=i, sticky="ew", padx=2)

        # -- values
        def number(self, key):
            name = next(t for t, k, _ in GUIDE + DESIGN + CST if k == key).split(" (")[0]; t = self.v[key].get().strip()
            try:
                v = float(t.replace(",", "."))
                if math.isfinite(v):
                    return v
            except ValueError:
                pass
            raise DesignError(f"{name}: '{t}' is not a number.")

        def guide(self):
            return Guide(*(self.number(k) for k in ("a", "b", "wall", "length")))

        def slots(self):
            return sw.read_slots(self.list.get("1.0", "end"))

        def put(self, slots):
            self.list.delete("1.0", "end"); self.list.insert("1.0", sw.slot_text(slots))

        def range(self):
            lo, hi = self.number("fmin"), self.number("fmax")
            if not 0 <= lo < hi:
                raise DesignError("Range in CST: the highest frequency must be above the lowest one.")
            return lo, hi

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

        def show(self):
            a = Antenna(self.guide(), self.slots(), self.number("freq")); self.antenna = a
            for t, f in (("Model", lambda g: plot_model(g, a.guide, a.slots)), ("Match", lambda g: plot_match(g, a)), ("Pattern", lambda g: plot_pattern(g, a))):
                f(self.tab[t][0]); self.tab[t][1].draw_idle()
            self.text.configure(state="normal"); self.text.delete("1.0", "end"); self.text.insert("1.0", report(a)); self.text.configure(state="disabled"); return a

        # -- buttons
        def on_size(self, _=None):
            if self.size.get() in WAVEGUIDES:
                a, b, f1, f2 = WAVEGUIDES[self.size.get()]; self.v["a"].set(f"{a:g}"); self.v["b"].set(f"{b:g}"); f = float(f"{(f1 + f2) / 2:.3g}"); self.v["freq"].set(f"{f:g}"); lam = C0 / f; self.v["wall"].set(f"{float(f'{0.035 * lam:.1g}'):g}"); self._cst(f); self.status.set("Press Design slots.")

        def _cst(self, f):
            self.v["fmin"].set(f"{0.9 * f:.4g}"); self.v["fmax"].set(f"{1.1 * f:.4g}")

        def open_file(self, p):
            def job():
                with open(p, encoding="utf-8-sig") as f:
                    s = sw.read_slots(f.read())
                if not s:
                    raise DesignError(f"No slots found in {os.path.basename(p)}.")
                self.put(s); self.show(); self.status.set(f"{len(s)} slots from {os.path.basename(p)}.")
            self.attempt(job)

        def on_file(self):
            p = filedialog.askopenfilename(title="Slot file: position, tilt, depth, width", filetypes=[("Slot file", "*.txt *.csv *.dat"), ("All files", "*.*")])
            if p:
                self.open_file(p)

        def on_save(self):
            def job():
                s = self.slots(); p = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Slot file", "*.txt")])
                if p:
                    ex.write_text(p, sw.slot_text(s)); self.status.set(f"Written: {p}")
            self.attempt(job)

        def on_design(self):
            def job():
                f = self.number("freq"); a = sw.design(f, self.number("n"), self.number("side"), self.number("a"), self.number("b"), self.number("wall"), self.number("width") or None)
                self.v["length"].set(f"{a.guide.length:.2f}"); self.put(a.slots); self._cst(f); self.show(); self.status.set(f"{len(a.slots)} slots designed for {f:g} GHz.")
            self.attempt(job)

        def on_preview(self):
            self.attempt(lambda: (self.show(), self.status.set("Done.")))

        def on_export(self):
            def job():
                a = self.show(); r = self.range(); p = filedialog.asksaveasfilename(title="Name for all files", initialfile="slotted_waveguide")
                if p:
                    self.status.set("Written: " + ", ".join(os.path.basename(q) for q in ex.export_all(p, a, *r)))
            self.attempt(job)

        def on_cst(self):
            def say(t):
                self.status.set(t); self.update_idletasks()
            self.attempt(lambda: (ex.construct_in_cst(self.guide(), self.slots(), *self.range(), progress=say), self.status.set("The model is open in CST. Add a waveguide port at the open end.")))

    return App()


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Slotted waveguide designer. Without options the window opens.", formatter_class=lambda prog: argparse.HelpFormatter(prog, max_help_position=30))
    p.add_argument("--slots", metavar="FILE", help="slot file: position, tilt, depth and width in every line"); p.add_argument("--design", type=int, metavar="N", help="finds N slots for the frequency"); p.add_argument("--freq", type=float, default=10.0, help="frequency in GHz (10)")
    p.add_argument("--sidelobes", type=float, default=0.0, help="sidelobe level in dB for --design, 0: equal slots"); p.add_argument("--width", type=float, help="slot width in mm for --design"); p.add_argument("--guide", choices=list(WAVEGUIDES), default="WR-90", help="standard waveguide (WR-90)")
    p.add_argument("--a", type=float, help="broad wall, inside (mm)"); p.add_argument("--b", type=float, help="narrow wall, inside (mm)"); p.add_argument("--wall", type=float, default=1.0, help="wall thickness (1 mm)"); p.add_argument("--length", type=float, help="length for --slots (100 mm)")
    p.add_argument("--fmin", type=float, help="lowest frequency in CST (GHz)"); p.add_argument("--fmax", type=float, help="highest frequency in CST (GHz)"); p.add_argument("--out", metavar="NAME", help="writes all files with this name"); p.add_argument("--png", metavar="FILE", help="saves the pictures: FILE_model.png ..."); p.add_argument("--cst", action="store_true", help="builds the model in CST (Windows)")
    argv = sys.argv[1:] if argv is None else argv; q = p.parse_args(argv)
    if not argv:
        make_window().mainloop(); return 0
    try:
        a, b = q.a or WAVEGUIDES[q.guide][0], q.b or WAVEGUIDES[q.guide][1]
        if q.design:
            antenna = sw.design(q.freq, q.design, q.sidelobes, a, b, q.wall, q.width)
        elif q.slots:
            with open(q.slots, encoding="utf-8-sig") as f:
                antenna = Antenna(Guide(a, b, q.wall, q.length or 100.0), sw.read_slots(f.read()), q.freq)
        else:
            p.error("give --slots FILE or --design N")
        print(report(antenna)); r = (q.fmin or 0.9 * q.freq, q.fmax or 1.1 * q.freq)
        if q.out:
            print("Written: " + ", ".join(ex.export_all(q.out, antenna, *r)))
        if q.png:
            import matplotlib
            matplotlib.use("Agg")
            from matplotlib.figure import Figure
            base, end = os.path.splitext(q.png)
            for name, draw in (("model", lambda g: plot_model(g, antenna.guide, antenna.slots)), ("match", lambda g: plot_match(g, antenna)), ("pattern", lambda g: plot_pattern(g, antenna))):
                fig = Figure(figsize=(10, 5.2), dpi=130); draw(fig); fig.savefig(f"{base}_{name}{end or '.png'}")
        if q.cst:
            ex.construct_in_cst(antenna.guide, antenna.slots, *r, progress=print)
    except (DesignError, RuntimeError, OSError) as e:
        print(f"Not done: {e}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
