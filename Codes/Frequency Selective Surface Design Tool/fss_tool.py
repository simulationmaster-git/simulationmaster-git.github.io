#!/usr/bin/env python3
"""
fss_tool.py - frequency selective surfaces: window and command line.

    python fss_tool.py                                                                 opens the window
    python fss_tool.py --freq 10 --shape loop --theta 30 --out loop                    sizes, results and all files
    python fss_tool.py --freq 20 --band pass --shape ring --layers 2 --foam 1.05 --png ring.png
    python fss_tool.py --freq 12 --shape jerusalem --p 6 --other 4 --height 0.25
    python fss_tool.py -h                                                              all options

Needs numpy and matplotlib.  The window also needs Tkinter.
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from typing import List, Optional

import numpy as np

import fss_export as ex
from fss import BOARDS, LATTICES, SHAPES, STRIPS, Band, Board, Design, DesignError, axial, decibel

INK, A, B, G = "#17262E", "#1C6E8C", "#C8641B", "#7A8A93"
TITLE = "Frequency selective surface designer"
KINDS = {"block": "Blocks it: pieces of metal", "pass": "Passes it: holes in metal"}
LAYERS = {1: "One", 2: "Two, mirrored"}
NAMES = {"loop": "square loops", "ring": "rings", "cross": "crosses", "jerusalem": "Jerusalem crosses", "tripole": "tripoles", "patch": "squares", "disc": "round pieces"}


# --------------------------------------------------------------------------- #
# report
# --------------------------------------------------------------------------- #
def _mm(v: float) -> str:
    return f"{v:.4g} mm" if v >= 10 else f"{v:.3f}".rstrip("0").rstrip(".") + " mm"


def _span(d: Design, b: Optional[Band]) -> str:
    if not b:
        return "none"
    n = 2 if d.freq < 30 else 1; return f"{b.lo:.{n}f}" + " to " + (f"{b.hi:.{n}f}" if b.hi else "the second beam") + f" ({b.mid:.{n}f})" if b.lo else f"up to {b.hi:.{n}f} ({b.mid:.{n}f})" if b.hi else f"({b.mid:.{n}f})"


def _name(d: Design) -> str:
    return ("round holes" if d.shape == "disc" else "square holes" if d.shape == "patch" else f"slots in the shape of {NAMES[d.shape]}") if d.holes else NAMES[d.shape] + " of metal"


def report(d: Design, other: Optional[float] = None) -> str:
    s = d.summary(); at = f"at {d.theta:g} deg" if d.theta else "straight ahead"; where = f" and {d.theta:g} deg" if d.theta else ", straight ahead"; row = lambda name, text: f"  {name:<23}{text}"
    L = [f"Frequency selective surface for {d.freq:g} GHz: {_name(d)}, {LATTICES[d.lattice].lower()} lattice", "", "What to build", row("distance", f"{_mm(d.p)} from middle to middle ({d.p / d.lam:.2f} wavelengths)"), row("size", _mm(d.d))]
    if d.shape in STRIPS:
        L.append(row(f"width of the {'slots' if d.holes else 'strips'}", _mm(d.w)))
    L += [row("between neighbours", _mm(s["gap"]))] + [row(name, f"{b.h:g} mm, dielectric constant {b.eps:g}") for name, bs in (("board behind", d.back), ("board in front", d.front)) for b in bs]
    if d.layers == 2:
        L.append(row("second layer", f"the same panel turned over, top edge down, {_mm(d.gap)} behind" + (f", dielectric constant {d.foam:g} between them" if d.foam > 1 else "")))
    L += ["", f"Band that {'passes with less than 3 dB more loss than at its best' if d.holes else 'is blocked by more than 10 dB'}, in GHz (in brackets: {'the middle' if d.layers == 2 and d.holes else 'the best frequency'})", row("", f"{'TE':<30}TM")]
    for t in sorted({0.0, 30.0, 45.0, 60.0, float(d.theta)}):
        name = f"{t:g} deg" if t else "straight ahead"
        if d.second_beam(t) <= d.freq:
            L.append(row(name, f"a second beam appears below {d.freq:g} GHz"))
        else:
            a, b = d.found(t); L.append(row(name, f"{_span(d, a):<30}{_span(d, b)}"))
    pair = lambda v: f"{v[0] + 0.0:.2f} dB TE, {v[1] + 0.0:.2f} dB TM" if d.theta or d._two() else f"{v[1] + 0.0:.2f} dB"
    L += ["", f"At {d.freq:g} GHz{where}", row("passes", pair(s["through"])), row("reflected", pair(s["back"])), row("lost in the boards", f"{100 * max(s['lost']) + 0.0:.1f} %"), row("circular wave", f"axial ratio {s['circular']:.2f} dB {'behind the surface' if d.holes else 'after the reflection'}")]
    if other:
        T, R = d.surface.solve(other, d.theta, d.phi); L += ["", f"At {other:g} GHz{where}"] + ([f"  a second beam appears from {s['second']:.4g} GHz on"] if other >= s["second"] else []) + [row(name, pair([float(decibel(M[i, i])) for i in (0, 1)])) for name, M in (("passes", T), ("reflected", R))] + [row("circular wave", f"axial ratio {axial(T):.2f} dB behind the surface, {axial(R):.2f} dB after the reflection")]
    return "\n".join(L + ["", f"{'Second beam':<25}from {s['second']:.4g} GHz on {at}" + (f", {s['ahead']:.4g} GHz straight ahead" if d.theta else ""), f"{'Copper 0.02 mm wider':<25}on every edge moves the band by {s['tolerance'] + 0.0:+.1f} %"]) + "\n"


# --------------------------------------------------------------------------- #
# pictures
# --------------------------------------------------------------------------- #
def _clean(ax):
    for q in ("top", "right"):
        ax.spines[q].set_visible(False)
    ax.grid(True, lw=0.5, color="#DDE3E6"); ax.set_axisbelow(True)


def plot_pattern(fig, d: Design, other=None) -> None:
    """A part of the surface seen from the front, and a section through it"""
    from matplotlib.patches import Circle, PathPatch, Rectangle
    from matplotlib.path import Path
    fig.clear(); p = d.p; row = p if d.lattice == "square" else p * math.sqrt(3) / 2; o = d.surface.shape.outline(); W, H = 2.05 * p, 1.75 * p; copper, board = "#D9833F", "#DCE8DD"
    ax = fig.add_axes([0.02, 0.03, 0.50, 0.87]); area = Rectangle((-W, -H), 2 * W, 2 * H, facecolor=copper if d.holes else board, edgecolor="none"); ax.add_patch(area)
    for j in range(-3, 4):
        for i in range(-4, 5):
            at = (i * p + (0 if d.lattice == "square" else (j % 2) * p / 2), j * row)
            for k, q in enumerate(o):
                c = (copper, board)[(k + d.holes) % 2]; v = ex.moved(q, at); art = Circle(v[:2], v[2], facecolor=c, edgecolor="none") if isinstance(v, tuple) else PathPatch(Path(v + v[:1]), facecolor=c, edgecolor="none"); ax.add_patch(art); art.set_clip_path(area)
    line = dict(arrowstyle="<->", color=INK, lw=1.1, shrinkA=0, shrinkB=0); lo, hi = (-d.d / 2, d.d / 2) if d.shape != "tripole" else (0, d.d / 2)
    for a, b, y, t in ((0, p, H + 0.12 * p, _mm(p)), (lo, hi, -H - 0.12 * p, _mm(d.d) if lo else f"half of {_mm(d.d)}")):
        ax.annotate("", (a, y), (b, y), arrowprops=line); ax.text((a + b) / 2, y + math.copysign(0.13 * p, y), t, ha="center", va="center", fontsize=9, color=INK)
        for x in (a, b):
            ax.plot([x, x], [0, y + math.copysign(0.05 * p, y)], color=INK, lw=0.8, ls=(0, (4, 3)))
    ax.set_xlim(-W, W); ax.set_ylim(-H - 0.36 * p, H + 0.36 * p); ax.set_aspect("equal"); ax.axis("off"); ax.set_title("Seen from the front" + (f", {'slots' if d.holes else 'strips'} {_mm(d.w)} wide" if d.w else ""), fontsize=11)
    ax = fig.add_axes([0.56, 0.05, 0.42, 0.85]); L = [(n.replace("_back", ""), e, b - a) for n, e, a, b in ex.layers(d)]                   # from the front to the back
    if d.layers == 2 and d.foam <= 1:
        L.insert(len(L) // 2, ("air", 1.0, d.gap))
    most = max([t for n, _, t in L if n != "copper"] or [1.0]); high = [0.045 if n == "copper" else 0.07 + 0.33 * t / most / (1 + 0.5 * (len(L) > 4)) for n, _, t in L]; y, below = 0.0, 1.0
    for (name, eps, t), h in zip(L, high):
        y -= h
        if name == "copper":
            for i in range(7 if d.holes else 6):
                l, r = (max(0, i - 0.27) / 6, min(6, i + 0.27) / 6) if d.holes else ((i + 0.06) / 6, (i + 0.94) / 6); ax.add_patch(Rectangle((l, y), r - l, h, facecolor=copper, edgecolor="none"))
        elif name != "air":
            ax.add_patch(Rectangle((0, y), 1, h, facecolor="#F1EFE8" if name == "foam" else "#7FA3A0" if name.startswith("cover") else "#8FB59A", edgecolor="none"))
        m = y + h / 2; at = min(m, below - 0.075); below = at; ax.plot([1.01, 1.05, 1.07], [m, at, at], color=G, lw=0.8); ax.text(1.09, at, "copper" if name == "copper" else f"air {t:g} mm" if name == "air" else f"{'foam' if name == 'foam' else 'board'} {t:g} mm, {eps:g}", fontsize=9, va="center", color=INK)
    ax.annotate("", (0.5, 0.02), (0.5, 0.2), arrowprops=dict(arrowstyle="->", color=INK, lw=1.4)); ax.text(0.53, 0.12, "wave", fontsize=9, color=INK, va="center"); ax.set_xlim(0, 1.75); ax.set_ylim(min(-0.85, y - 0.05, below - 0.05), 0.24); ax.axis("off"); ax.set_title("Section, not to scale", fontsize=11, loc="left")


def _marks(ax, d: Design, other, level) -> None:
    ax.axhline(level, color=INK, lw=0.8, ls=":")
    for f, c in ((d.freq, INK), (other, G)):
        if f:
            ax.axvline(f, color=c, lw=0.8, ls=(0, (5, 4)))


def plot_frequency(fig, d: Design, other=None) -> None:
    fig.clear(); t = d.theta or 45.0; axes = [fig.add_subplot(1, 2, i + 1) for i in (0, 1)]; level = -3 if d.holes else -10
    f, T, R = d.curve(0.0); ax = axes[0]; ax.plot(f, decibel(T[:, 1, 1]), color=A, lw=2, label="passes"); ax.plot(f, decibel(R[:, 1, 1]), color=B, lw=1.8, ls="--", label="is reflected"); ax.set_title("Straight ahead" + (", field along the direction" if d._two(0.0) else ""), fontsize=11)
    ax = axes[1]
    if d.second_beam(t) > d.freq:
        f, T, _ = d.curve(t); ax.plot(f, decibel(T[:, 0, 0]), color=A, lw=2, label="passes, TE"); ax.plot(f, decibel(T[:, 1, 1]), color=B, lw=1.8, ls="--", label="passes, TM")
    ax.set_title(f"At {t:g} deg", fontsize=11)
    for ax in axes:
        _clean(ax); _marks(ax, d, other, level); ax.set_ylim(-40, 1); ax.set_xlim(0.3 * d.freq, 2 * d.freq); ax.set_xlabel("frequency (GHz)"); ax.set_ylabel("dB"); ax.legend(frameon=False, fontsize=8.5, loc="lower right")
    fig.tight_layout()


def plot_angle(fig, d: Design, other=None) -> None:
    fig.clear(); axes = [fig.add_subplot(1, 2, i + 1) for i in (0, 1)]; S = np.array(d.angles(step=2.5)); ax = axes[0]; ax.plot(S[:, 0], S[:, 1], color=A, lw=2, label="TE"); ax.plot(S[:, 0], S[:, 2], color=B, lw=2, ls="--", label="TM"); ax.set_title(f"What passes at {d.freq:g} GHz", fontsize=11); ax.set_ylabel("dB"); low = float(S[:, 1:3].min()); ax.set_ylim(*((min(-3, 1.1 * low), 0.1) if d.holes else (-50, 0)))
    ax = axes[1]; ax.plot(S[:, 0], S[:, 5 if d.holes else 6], color=A, lw=2, label=f"{d.freq:g} GHz, {'behind the surface' if d.holes else 'after the reflection'}")
    if other and other < d.second_beam(0.0):
        Q = np.array(d.angles(other, step=2.5)); ax.plot(Q[:, 0], Q[:, 6 if d.holes else 5], color=B, lw=2, ls="--", label=f"{other:g} GHz, {'after the reflection' if d.holes else 'behind the surface'}")
    ax.set_title("Axial ratio of a circular wave", fontsize=11); ax.set_ylabel("dB"); ax.set_ylim(0, 6)
    for ax in axes:
        _clean(ax); ax.set_xlim(0, 75); ax.set_xticks(range(0, 76, 15)); ax.set_xlabel("angle from straight ahead (deg)"); ax.legend(frameon=False, fontsize=8.5)
    fig.tight_layout()


PICTURES = (("Pattern", plot_pattern), ("Frequency", plot_frequency), ("Angle", plot_angle))


# --------------------------------------------------------------------------- #
# window
# --------------------------------------------------------------------------- #
def make_window():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    from matplotlib.figure import Figure

    GROUPS = (("Band", [("Frequency (GHz)", "freq", "10")]), ("Pattern (empty sizes are worked out)", [("Distance (mm)", "p", ""), ("Size (mm)", "d", ""), ("Width of the strips or slots (mm)", "w", "")]),
              ("Board behind the metal (empty thickness: none)", [("Dielectric constant", "eps", "3.55"), ("Loss tangent", "tan", "0.0027"), ("Thickness (mm)", "h", "0.508")]), ("Board in front of it (empty thickness: none)", [("Dielectric constant", "eps2", "3.55"), ("Loss tangent", "tan2", "0.0027"), ("Thickness (mm)", "h2", "")]),
              ("Layers", [("Distance (mm), empty: 1/4 wave", "gap", ""), ("Dielectric constant between them", "foam", "1")]), ("Wave", [("Angle from straight ahead (deg)", "theta", "30"), ("Direction (deg)", "phi", "0"), ("Also show (GHz)", "other", "")]), ("Panel for the drawing", [("Width (mm)", "width", "200"), ("Height (mm)", "height", "200")]))
    ALL = [r for _, rows in GROUPS for r in rows]; EMPTY = ("p", "d", "w", "h", "h2", "gap", "other")

    class App(tk.Tk):
        def __init__(self):
            super().__init__(); self.title(TITLE); self.geometry("1320x920"); self.minsize(1080, 820); self.v = {}; self.design = None; self.values = None
            L = ttk.Frame(self, padding=6); L.pack(side=tk.LEFT, fill=tk.Y); R = ttk.Frame(self, padding=(0, 6, 6, 6)); R.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            self.kind, self.shape, self.lattice, self.layers, self.board = (tk.StringVar(value=t) for t in (KINDS["block"], SHAPES["loop"], LATTICES["square"], LAYERS[1], "RO4003C"))
            lists = {0: [("This band", self.kind, KINDS.values(), 26)], 1: [("Shape", self.shape, SHAPES.values(), 16), ("Lattice", self.lattice, LATTICES.values(), 16)], 2: [("Material", self.board, list(BOARDS) + ["Other"], 16)], 4: [("Layers", self.layers, LAYERS.values(), 16)]}
            for i, (title, rows) in enumerate(GROUPS):
                box = ttk.LabelFrame(L, text=title); box.pack(fill=tk.X, pady=2); box.columnconfigure(1, weight=1); n = 0
                if i == 0:
                    n = self._entries(box, rows, n)
                for text, var, names, wide in lists.get(i, []):
                    ttk.Label(box, text=text).grid(row=n, column=0, sticky="w", padx=(4, 6), pady=1); c = ttk.Combobox(box, textvariable=var, values=list(names), state="readonly", width=wide); c.grid(row=n, column=1, sticky="ew", padx=(0, 4), pady=1); n += 1
                    if var is self.board:
                        c.bind("<<ComboboxSelected>>", self.on_board)
                if i:
                    self._entries(box, rows, n)
            f = ttk.Frame(L); f.pack(fill=tk.X, pady=(4, 0))
            for i, (t, c) in enumerate((("Calculate", self.on_run), ("Export...", self.on_export), ("Construct in CST", self.on_cst))):
                f.columnconfigure(i, weight=1); ttk.Button(f, text=t, command=c).grid(row=0, column=i, sticky="ew", padx=2)
            self.bind("<Return>", lambda _: self.on_run()); self.status = tk.StringVar(); ttk.Label(L, textvariable=self.status, wraplength=330, foreground=INK).pack(fill=tk.X, pady=5)
            f = ttk.Frame(R); f.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0)); self.text = tk.Text(f, height=25, wrap="none", font="TkFixedFont", relief="flat", bg="white", fg=INK); y = ttk.Scrollbar(f, command=self.text.yview); self.text.configure(yscrollcommand=y.set, state="disabled"); y.pack(side=tk.RIGHT, fill=tk.Y); self.text.pack(fill=tk.X, expand=True)
            self.nb = ttk.Notebook(R); self.nb.pack(fill=tk.BOTH, expand=True); self.tab = {}
            for t, _ in PICTURES:
                f = ttk.Frame(self.nb); self.nb.add(f, text=t); fig = Figure(figsize=(9.4, 3.9), dpi=100); cv = FigureCanvasTkAgg(fig, f); NavigationToolbar2Tk(cv, f, pack_toolbar=False).pack(side=tk.BOTTOM, fill=tk.X); cv.get_tk_widget().pack(fill=tk.BOTH, expand=True); self.tab[t] = (fig, cv)
            self.protocol("WM_DELETE_WINDOW", self.destroy); self.after(50, self.on_run)

        def _entries(self, box, rows, n):
            for text, key, value in rows:
                ttk.Label(box, text=text).grid(row=n, column=0, sticky="w", padx=(4, 6), pady=1); self.v[key] = tk.StringVar(value=value); ttk.Entry(box, textvariable=self.v[key], width=10).grid(row=n, column=1, sticky="ew", padx=(0, 4), pady=1); n += 1
            return n

        def on_board(self, _=None):
            """A board from the list brings its own figures"""
            if self.board.get() in BOARDS:
                for k, q in zip(("eps", "tan"), BOARDS[self.board.get()]):
                    self.v[k].set(f"{q:g}")

        def number(self, key):
            name = next(t for t, k, _ in ALL if k == key).split(" (")[0].split(",")[0]; t = self.v[key].get().strip()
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
            """Works the surface out again if a field has changed"""
            key = lambda names, name: next(k for k, t in names.items() if t == name); v = {k: self.number(k) for k in self.v}; v.update(kind=key(KINDS, self.kind.get()), shape=key(SHAPES, self.shape.get()), lattice=key(LATTICES, self.lattice.get()), layers=key(LAYERS, self.layers.get())); same = {k: q for k, q in v.items() if k not in ("width", "height")}
            self.panel = (v["width"], v["height"])
            if self.design is not None and same == self.values:
                return self.design
            self.say("Working..."); d = Design(v["freq"], v["shape"], v["kind"] == "pass", v["lattice"], v["p"], v["d"], v["w"] if v["shape"] in STRIPS else None, boards(v["eps"], v["tan"], v["h"]), boards(v["eps2"], v["tan2"], v["h2"]), v["layers"], v["gap"], v["foam"], v["theta"], v["phi"]); check_other(v["other"]); text = report(d, v["other"])
            for t, draw in PICTURES:
                draw(self.tab[t][0], d, v["other"]); self.tab[t][1].draw_idle()
            self.design, self.values = d, same; self.text.configure(state="normal"); self.text.delete("1.0", "end"); self.text.insert("1.0", text); self.text.configure(state="disabled"); self.status.set("Done."); return d

        # -- buttons
        def on_run(self):
            self.attempt(self.run)

        def on_export(self):
            def job():
                d = self.run(); q = filedialog.asksaveasfilename(title="Name for all files", initialfile="fss")
                if q:
                    self.status.set("Written: " + ", ".join(os.path.basename(n) for n in ex.export_all(q, d, *self.panel)))
            self.attempt(job)

        def on_cst(self):
            self.attempt(lambda: (ex.construct_in_cst(self.run(), progress=self.say), self.status.set("The model is open in CST. Check the mesh, then start the solver.")))

    return App()


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def boards(eps: float, tan: float, h: Optional[float]) -> List[Board]:
    return [Board(eps, tan, h)] if h else []


def check_other(f: Optional[float]) -> None:
    if f is not None and not 0.1 <= f <= 200:
        raise DesignError("The other frequency must be 0.1 to 200 GHz.")


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Designer for frequency selective surfaces. Without options the window opens.", formatter_class=lambda prog: argparse.HelpFormatter(prog, max_help_position=30))
    p.add_argument("--freq", type=float, default=10, help="frequency in GHz (10)"); p.add_argument("--band", choices=list(KINDS), default="block", help="block: pieces of metal block it.  pass: holes in metal pass it (block)"); p.add_argument("--shape", choices=list(SHAPES), default="loop", help="shape of the pieces or holes (loop)"); p.add_argument("--lattice", choices=list(LATTICES), default="square", help="(square)")
    p.add_argument("--p", type=float, help="from middle to middle in mm (worked out)"); p.add_argument("--d", type=float, help="size of a piece or hole in mm (worked out)"); p.add_argument("--w", type=float, help="width of the strips or slots in mm (8 %% of the size)")
    p.add_argument("--board", choices=list(BOARDS), default="RO4003C", help="board behind the metal (RO4003C)"); p.add_argument("--eps", type=float, help="dielectric constant, if it is another board"); p.add_argument("--tan", type=float, help="its loss tangent"); p.add_argument("--height", type=float, default=0.508, help="its thickness in mm, 0: no board (0.508)"); p.add_argument("--cover", type=float, nargs=3, metavar=("EPS", "TAN", "H"), help="a board in front of the metal too")
    p.add_argument("--layers", type=int, choices=(1, 2), default=1, help="2: a second, mirrored panel (1)"); p.add_argument("--gap", type=float, help="its distance in mm (a quarter of a wave)"); p.add_argument("--foam", type=float, default=1.0, help="dielectric constant between the panels (1)")
    p.add_argument("--theta", type=float, default=0, help="angle of the wave from straight ahead in degrees, 0 to 75 (0)"); p.add_argument("--phi", type=float, default=0, help="its direction in degrees, 0: along the rows (0)"); p.add_argument("--other", type=float, help="another frequency to show, in GHz"); p.add_argument("--panel", type=float, nargs=2, default=(200, 200), metavar=("W", "H"), help="size of the panel in the files, in mm (200 200)")
    p.add_argument("--out", metavar="NAME", help="writes all files with this name"); p.add_argument("--png", metavar="FILE", help="saves the pictures: FILE_pattern.png ..."); p.add_argument("--cst", action="store_true", help="builds one cell in CST (Windows)")
    argv = sys.argv[1:] if argv is None else argv; q = p.parse_args(argv)
    if not argv:
        make_window().mainloop(); return 0
    try:
        eps, tan = BOARDS[q.board]; check_other(q.other)
        d = Design(q.freq, q.shape, q.band == "pass", q.lattice, q.p, q.d, q.w if q.shape in STRIPS else None, boards(q.eps or eps, tan if q.tan is None else q.tan, q.height), boards(*q.cover) if q.cover else [], q.layers, q.gap, q.foam, q.theta, q.phi); print(report(d, q.other))
        if q.out:
            print("Written: " + ", ".join(ex.export_all(q.out, d, *q.panel)))
        if q.png:
            import matplotlib
            matplotlib.use("Agg")
            from matplotlib.figure import Figure
            base, end = os.path.splitext(q.png)
            for name, draw in PICTURES:
                fig = Figure(figsize=(10.5, 4.6), dpi=130); draw(fig, d, q.other); fig.savefig(f"{base}_{name.lower()}{end or '.png'}")
        if q.cst:
            ex.construct_in_cst(d, progress=print)
    except (DesignError, RuntimeError, OSError) as e:
        print(f"Not done: {e}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
