"""
wg_filter_tk.py
===============
Window for the waveguide filter design tool.  The calculations are in wg_filter_core.py.

Run it on its own:      python wg_filter_tk.py
Use it as a tab:        from wg_filter_tk import WaveguideFilterFrame
                        notebook.add(WaveguideFilterFrame(notebook), text="Waveguide Filter")

Needs numpy, scipy and matplotlib, plus ezdxf for the DXF drawing.  Keep wg_filter_core.py and
wg_mode_matching.py in the same folder.

The theory, the references and what the model leaves out are described in wg_filter_core.py.
Design aid only, provided "as is" without warranty.
"""
from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, font, ttk

import numpy as np
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
from matplotlib.patches import Polygon, Rectangle

import wg_filter_core as core

BLUE, GOLD, GREY, GREEN, RED = "#2148a8", "#b5791a", "#6b7280", "#1b7a3d", "#b3261e"
MASK = dict(facecolor="#d9dde6", edgecolor="#aab2c4", hatch="///", linewidth=0.0, zorder=0)


class WaveguideFilterFrame(ttk.Frame):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.design = None
        self.tol = None
        self._q: queue.Queue = queue.Queue()
        self._busy = False
        self._build_vars()
        self._build_ui()
        self._sync_fields()

    # ------------------------------------------------------------ variables
    # key: (label, start value, unit)
    FIELDS = {
        "f1": ("Lower edge", "9.5", "GHz"), "f2": ("Upper edge", "10.5", "GHz"),
        "rl": ("Return loss", "20", "dB"), "margin": ("Design margin", "1", "dB"),
        "slo": ("Below", "8.8", "GHz"), "rlo": ("Rejection", "40", "dB"),
        "shi": ("Above", "11.2", "GHz"), "rhi": ("Rejection", "40", "dB"),
        "a": ("Inside width", "22.86", "mm"), "b": ("Inside height", "10.16", "mm"),
        "t": ("Iris thickness", "1", "mm"), "r": ("Cutter radius", "1.5", "mm"),
        "step": ("Round sizes to", "0.01", "mm"), "q": ("Achieved Q", "70", "% of theory"),
        "tol_d": ("Openings \u00b1", "0.02", "mm"), "tol_l": ("Lengths \u00b1", "0.02", "mm"),
    }

    def _build_vars(self):
        self.v = {k: tk.StringVar(value=start) for k, (_, start, _) in self.FIELDS.items()}
        self.use_lo, self.use_hi = tk.BooleanVar(value=True), tk.BooleanVar(value=True)
        self.wg = tk.StringVar(value="Auto")
        self.order = tk.StringVar(value="Auto")
        self.mat = tk.StringVar(value=next(iter(core.MATERIALS)))
        for name, var in [*self.v.items(), *((None, x) for x in (self.use_lo, self.use_hi, self.wg, self.order, self.mat))]:
            if name not in ("tol_d", "tol_l"):
                var.trace_add("write", lambda *_: self._inputs_changed())

    # ------------------------------------------------------------------ UI
    def _group(self, parent, title):
        g = ttk.LabelFrame(parent, text=title, padding=(8, 4))
        g.pack(fill="x", padx=8, pady=4)
        g.columnconfigure(0, weight=1)
        return g

    def _entry(self, parent, row, key):
        label, _, unit = self.FIELDS[key]
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=1)
        e = ttk.Entry(parent, textvariable=self.v[key], width=8, justify="right")
        e.grid(row=row, column=1, sticky="e", padx=4, pady=1)
        e.bind("<Return>", lambda _e: self.run_design())
        ttk.Label(parent, text=unit).grid(row=row, column=2, sticky="w")
        return e

    def _combo(self, parent, row, label, var, values):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=1)
        c = ttk.Combobox(parent, textvariable=var, state="readonly", width=15, values=values)
        c.grid(row=row, column=1, columnspan=2, sticky="e", pady=1)
        return c

    def _build_ui(self):
        base = font.nametofont("TkDefaultFont")
        self.big, self.bold = base.copy(), base.copy()
        self.big.configure(size=max(15, int(abs(base.cget("size")) * 1.6)), weight="bold")
        self.bold.configure(size=max(11, abs(base.cget("size"))), weight="bold")
        left = ttk.Frame(self)
        left.pack(side="left", fill="y")
        right = ttk.Frame(self)
        right.pack(side="left", fill="both", expand=True)

        # ---- inputs
        g = self._group(left, "Passband")
        for i, k in enumerate(("f1", "f2", "rl", "margin")):
            self._entry(g, i, k)
        g = self._group(left, "Stopbands")
        ttk.Checkbutton(g, text="Lower stopband", variable=self.use_lo, command=self._sync_fields).grid(
            row=0, column=0, columnspan=3, sticky="w")
        self.lo_fields = [self._entry(g, 1, "slo"), self._entry(g, 2, "rlo")]
        ttk.Checkbutton(g, text="Upper stopband", variable=self.use_hi, command=self._sync_fields).grid(
            row=3, column=0, columnspan=3, sticky="w")
        self.hi_fields = [self._entry(g, 4, "shi"), self._entry(g, 5, "rhi")]
        g = self._group(left, "Waveguide")
        c = self._combo(g, 0, "Size", self.wg, ["Auto", "Custom", *core.WR_TABLE])
        c.bind("<<ComboboxSelected>>", lambda _e: self._sync_fields())
        self.ab_fields = [self._entry(g, 1, "a"), self._entry(g, 2, "b")]
        self._combo(g, 3, "Cavities", self.order, ["Auto", *map(str, range(2, 16))])
        g = self._group(left, "Workshop")
        for i, k in enumerate(("t", "r", "step")):
            self._entry(g, i, k)
        self._combo(g, 3, "Material", self.mat, list(core.MATERIALS))
        self._entry(g, 4, "q")

        bf = ttk.Frame(left, padding=(8, 4))
        bf.pack(fill="x")
        bf.columnconfigure((0, 1), weight=1, uniform="b")
        self.btn_design = ttk.Button(bf, text="Design filter", command=self.run_design)
        self.btn_design.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4), ipady=4)
        ttk.Button(bf, text="Open\u2026", command=self.open_file).grid(row=1, column=0, sticky="ew", padx=(0, 2))
        self.btn_save = ttk.Button(bf, text="Save\u2026", command=self.export_json)
        self.btn_save.grid(row=1, column=1, sticky="ew", padx=(2, 0))
        self.btn_export = ttk.Menubutton(bf, text="Export")
        self.btn_export.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        menu = tk.Menu(self.btn_export, tearoff=False)
        for label, cmd in (("Report (.txt)", self.export_text), ("Dimensions (.csv)", self.export_csv),
                           ("Drawing of the air region (.dxf)", self.export_dxf),
                           ("3D model of the air region (.stl)", self.export_stl),
                           ("S-parameters (.s2p)", self.export_touchstone),
                           ("CST Studio Suite macro (.bas)", self.export_cst)):
            menu.add_command(label=label, command=cmd)
        self.btn_export["menu"] = menu
        self.status = ttk.Label(left, text="", foreground=GREY, wraplength=230, padding=(8, 2))
        self.status.pack(fill="x")

        # ---- verdict and key figures
        head = ttk.Frame(right, padding=(12, 8, 12, 4))
        head.pack(fill="x")
        self.verdict = ttk.Label(head, text="Enter your spec and press Design filter.", font=self.big)
        self.verdict.pack(fill="x")
        self.detail = ttk.Label(head, text="", justify="left", wraplength=900)
        self.detail.pack(fill="x")
        head.bind("<Configure>", lambda e: self.detail.configure(wraplength=max(300, e.width - 30)))
        self.figures = ttk.Frame(head)
        self.figures.pack(fill="x", pady=(6, 0))
        self.numbers = {}
        for i, name in enumerate(("Return loss", "Rejection", "Insertion loss", "Next passband", "Cavities", "Length")):
            self.figures.columnconfigure(i, weight=1)
            ttk.Label(self.figures, text=name, foreground=GREY).grid(row=0, column=i, sticky="w")
            self.numbers[name] = ttk.Label(self.figures, text="\u2013", font=self.bold)
            self.numbers[name].grid(row=1, column=i, sticky="w")

        # ---- tabs
        self.tabs = ttk.Notebook(right)
        self.tabs.pack(fill="both", expand=True, padx=8, pady=8)
        self.plots = {}
        self.ax_resp = self._plot_tab("Response")
        self.ax_loss, self.ax_delay = self._plot_tab("Loss and delay", 2)
        self.ax_wide = self._plot_tab("Wide band")
        self._build_dimensions_tab()
        self._build_tolerance_tab()
        tab = ttk.Frame(self.tabs)
        self.tabs.add(tab, text="Report")
        self.summary = tk.Text(tab, wrap="word", font="TkFixedFont", padx=10, pady=8, relief="flat")
        sb = ttk.Scrollbar(tab, orient="vertical", command=self.summary.yview)
        self.summary.configure(yscrollcommand=sb.set, state="disabled")
        sb.pack(side="right", fill="y")
        self.summary.pack(side="left", fill="both", expand=True)

    def _figure(self, parent, name, rows=1, toolbar=True):
        fig = Figure(figsize=(8, 5), layout="constrained")
        axes = fig.subplots(rows, 1)
        canvas = FigureCanvasTkAgg(fig, master=parent)
        if toolbar:
            bar = NavigationToolbar2Tk(canvas, parent, pack_toolbar=False)
            bar.update()
            bar.pack(side="bottom", fill="x")
        canvas.get_tk_widget().pack(fill="both", expand=True)
        self.plots[name] = canvas
        for ax in np.atleast_1d(axes):
            ax.set_axis_off()
        return axes

    def _plot_tab(self, name, rows=1):
        tab = ttk.Frame(self.tabs)
        self.tabs.add(tab, text=name)
        return self._figure(tab, name, rows)

    def _build_dimensions_tab(self):
        tab = ttk.Frame(self.tabs)
        self.tabs.add(tab, text="Dimensions")
        box = ttk.Frame(tab)
        box.pack(fill="both", expand=True)
        self.ax_geo = self._figure(box, "Dimensions", toolbar=False)
        mid = ttk.Frame(tab)
        mid.pack(fill="both", expand=True)
        cols = {"item": "", "size": "Opening or length", "web": "Web on each side", "pos": "Centre position"}
        self.tree = ttk.Treeview(mid, columns=list(cols), show="headings", height=9)
        for c, h in cols.items():
            self.tree.heading(c, text=h + (" (mm)" if h else ""), anchor="w" if c == "item" else "e")
            self.tree.column(c, width=130, anchor="w" if c == "item" else "e")
        self.tree.tag_configure("iris", background="#eef1f8")
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)

    def _build_tolerance_tab(self):
        tab = ttk.Frame(self.tabs)
        self.tabs.add(tab, text="Tolerance")
        bar = ttk.Frame(tab, padding=(8, 6))
        bar.pack(fill="x")
        for i, k in enumerate(("tol_d", "tol_l")):
            label, _, unit = self.FIELDS[k]
            ttk.Label(bar, text=label).grid(row=0, column=3 * i, sticky="w")
            e = ttk.Entry(bar, textvariable=self.v[k], width=7, justify="right")
            e.grid(row=0, column=3 * i + 1, padx=4)
            e.bind("<Return>", lambda _e: self.run_tolerance())
            ttk.Label(bar, text=unit).grid(row=0, column=3 * i + 2, padx=(0, 16))
        self.btn_tol = ttk.Button(bar, text="Test 300 filters", command=self.run_tolerance)
        self.btn_tol.grid(row=0, column=6)
        self.tol_text = ttk.Label(tab, text="See how many filters still meet the spec when every cut is slightly off.",
                                  padding=(8, 0, 8, 4), justify="left", wraplength=800)
        self.tol_text.pack(fill="x")
        self.ax_tol = self._figure(tab, "Tolerance")

    def _sync_fields(self):
        for on, items in ((self.use_lo.get(), self.lo_fields), (self.use_hi.get(), self.hi_fields),
                          (self.wg.get() == "Custom", self.ab_fields)):
            for e in items:
                e.configure(state="normal" if on else "disabled")
        self._show_buttons()

    def _show_buttons(self):
        for b, on in ((self.btn_design, not self._busy), (self.btn_tol, not self._busy and self.design is not None),
                      (self.btn_save, self.design is not None), (self.btn_export, self.design is not None)):
            b.state(["!disabled" if on else "disabled"])

    def _inputs_changed(self):
        if self.design is not None and not self._busy:
            self.status.configure(text="The inputs have changed. Press Design filter to update.", foreground=GOLD)

    # ------------------------------------------------------------ helpers
    def _f(self, key):
        try:
            return float(self.v[key].get().strip().replace(",", "."))
        except ValueError:
            raise ValueError(f"Enter a number for \u201c{self.FIELDS[key][0]}\u201d.") from None

    def _spec(self):
        lo, hi = self.use_lo.get(), self.use_hi.get()
        custom = self.wg.get() == "Custom"
        return core.FilterSpec(
            f1_ghz=self._f("f1"), f2_ghz=self._f("f2"), rl_db=self._f("rl"), margin_db=self._f("margin"),
            stop_lo_ghz=self._f("slo") if lo else None, stop_lo_rej_db=self._f("rlo") if lo else None,
            stop_hi_ghz=self._f("shi") if hi else None, stop_hi_rej_db=self._f("rhi") if hi else None,
            order=0 if self.order.get() == "Auto" else int(self.order.get()), waveguide=self.wg.get(),
            a_mm=self._f("a") if custom else 0.0, b_mm=self._f("b") if custom else 0.0,
            iris_t_mm=self._f("t"), corner_r_mm=self._f("r"), round_mm=self._f("step"), q_factor=self._f("q") / 100,
            sigma=core.MATERIALS[self.mat.get()], expansion_ppm=core.EXPANSION[self.mat.get()])

    def _fill_inputs(self, s):
        def put(key, value):
            self.v[key].set(f"{value:g}")
        for key, value in (("f1", s.f1_ghz), ("f2", s.f2_ghz), ("rl", s.rl_db), ("margin", s.margin_db),
                           ("t", s.iris_t_mm), ("r", s.corner_r_mm), ("step", s.round_mm), ("q", s.q_factor * 100)):
            put(key, value)
        self.use_lo.set(bool(s.stop_lo_ghz and s.stop_lo_rej_db))
        self.use_hi.set(bool(s.stop_hi_ghz and s.stop_hi_rej_db))
        for on, f, rej, fk, rk in ((self.use_lo.get(), s.stop_lo_ghz, s.stop_lo_rej_db, "slo", "rlo"),
                                   (self.use_hi.get(), s.stop_hi_ghz, s.stop_hi_rej_db, "shi", "rhi")):
            if on:
                put(fk, f)
                put(rk, rej)
        self.wg.set(s.waveguide)
        if s.waveguide == "Custom":
            put("a", s.a_mm)
            put("b", s.b_mm)
        self.order.set(str(s.order) if s.order else "Auto")
        self.mat.set(next((m for m, v in core.MATERIALS.items() if v == s.sigma), self.mat.get()))
        self._sync_fields()

    def _problem(self, text):
        self.status.configure(text=text, foreground=RED)

    def _run_async(self, work, done, msg):
        """Run `work()` in a thread; call `done(result)` on the Tk thread when finished."""
        if self._busy:
            return
        self._busy = True
        self.status.configure(text=msg, foreground=GREY)
        self._show_buttons()

        def runner():
            try:
                self._q.put(("ok", work()))
            except Exception as exc:  # noqa: BLE001
                self._q.put(("err", exc))

        threading.Thread(target=runner, daemon=True).start()
        self.after(80, lambda: self._poll(done))

    def _poll(self, done):
        try:
            kind, payload = self._q.get_nowait()
        except queue.Empty:
            self.after(80, lambda: self._poll(done))
            return
        self._busy = False
        if kind == "err":
            self._problem(str(payload) if isinstance(payload, ValueError) else f"The calculation stopped: {payload}")
        else:
            self.status.configure(text="")
            done(payload)
        self._show_buttons()

    # ------------------------------------------------------------ actions
    def run_design(self):
        try:
            spec = self._spec()
        except ValueError as exc:
            self._problem(str(exc))
            return

        def done(design):
            self.design, self.tol = design, None
            self._refresh()
        self._run_async(lambda: core.design_filter(spec), done, "Designing the filter\u2026")

    def run_tolerance(self):
        if self.design is None:
            return
        try:
            td, tl = self._f("tol_d"), self._f("tol_l")
        except ValueError as exc:
            self._problem(str(exc))
            return
        design = self.design

        def done(tol):
            self.tol = tol
            self._plot_tol()
            rl = design.spec.rl_db
            self.tol_text.configure(text=(
                f"{100 * tol['yield_spec']:.0f} % of the filters keep {rl:g} dB return loss. "
                f"95 % keep at least {tol['p05_rl']:.1f} dB. This covers random cutting errors only, "
                f"without tuning screws."))
        self._run_async(lambda: core.tolerance_analysis(design, td, tl), done, "Testing 300 filters\u2026")

    # -------------------------------------------------------------- results
    def _refresh(self):
        d, c, s = self.design, self.design.check, self.design.spec
        self.verdict.configure(text="The filter meets the spec." if d.ok else "The filter does not meet the spec.",
                               foreground=GREEN if d.ok else RED)
        notes = c["messages"] + d.warnings
        if d.stop_hi_holds_ghz and d.stop_hi_holds_ghz > s.stop_hi_ghz:
            notes.append(f"Upper stopband: {core.rejection_note(d)}.")
        self.detail.configure(text="\n".join(notes))
        rej = [f"{c[k]:.0f}" for k in ("lo_rej_db", "hi_rej_db") if k in c]
        for name, text in {
                "Return loss": f"{c['worst_rl_db']:.1f} dB", "Rejection": " / ".join(rej) + " dB" if rej else "\u2013",
                "Insertion loss": f"{d.est_il_db:.2f} to {d.il_max_db:.2f} dB",
                "Next passband": f"{d.spurious_ghz:.2f} GHz" if d.spurious_ghz else f"above {d.spurious_searched_ghz:.0f} GHz",
                "Cavities": f"{d.order} in {d.wg_name}", "Length": f"{d.total_length_mm:.1f} mm"}.items():
            self.numbers[name].configure(text=text)
        self._plot_response()
        self._plot_loss()
        self._plot_wide()
        self._plot_geometry()
        self._plot_tol()
        self._fill_table()
        self.summary.configure(state="normal")
        self.summary.delete("1.0", "end")
        self.summary.insert("end", core.report(d))
        self.summary.configure(state="disabled")

    @staticmethod
    def _axes(ax, xlabel, ylabel):
        ax.set_axis_on()
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.grid(True, color="#e3e7ef", linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)

    def _masks(self, ax, f_lo, f_hi, floor):
        """Shade everything the response must stay out of."""
        s = self.design.spec
        ax.add_patch(Rectangle((s.f1_ghz, -s.rl_db), s.f2_ghz - s.f1_ghz, s.rl_db, facecolor="#f3e6cf", zorder=0))
        if s.stop_lo_ghz and s.stop_lo_rej_db:
            ax.add_patch(Rectangle((f_lo, -s.stop_lo_rej_db), s.stop_lo_ghz - f_lo, s.stop_lo_rej_db, **MASK))
        if s.stop_hi_ghz and s.stop_hi_rej_db:
            ax.add_patch(Rectangle((s.stop_hi_ghz, -s.stop_hi_rej_db), f_hi - s.stop_hi_ghz, s.stop_hi_rej_db, **MASK))
        ax.set_ylim(floor, 0)
        ax.set_xlim(f_lo, f_hi)

    def _plot_response(self):
        d, s, ax = self.design, self.design.spec, self.ax_resp
        ax.clear()
        lo, hi = core._analysis_range(s, d.fc_ghz * 1e9, (s.f2_ghz - s.f1_ghz) * 1e9)
        f = np.linspace(lo, hi, 1201)
        s11, s21 = core.design_sparams(d, f)
        ax.plot(f / 1e9, core._db(s21), color=BLUE, label="Transmission S21")
        ax.plot(f / 1e9, core._db(s11), color=GOLD, label="Reflection S11")
        floor = -max(80, (s.stop_lo_rej_db or 0) + 20, (s.stop_hi_rej_db or 0) + 20)
        self._axes(ax, "Frequency (GHz)", "dB")
        self._masks(ax, lo / 1e9, hi / 1e9, floor)
        ax.legend(loc="lower right", frameon=True)
        ax.set_title("Hatched: S21 must stay below. Tinted: S11 must stay below.", fontsize=9, color=GREY)
        self.plots["Response"].draw_idle()

    def _plot_loss(self):
        d, s = self.design, self.design.spec
        bw = s.f2_ghz - s.f1_ghz
        f = np.linspace(s.f1_ghz - 0.1 * bw, s.f2_ghz + 0.1 * bw, 601) * 1e9
        inside = (f >= s.f1_ghz * 1e9) & (f <= s.f2_ghz * 1e9)
        loss = -core._db(core.design_sparams(d, f, lossy=True)[1])
        delay = core.group_delay_ns(d, f)
        for ax, y, label in ((self.ax_loss, loss, "Insertion loss (dB)"), (self.ax_delay, delay, "Group delay (ns)")):
            ax.clear()
            ax.axvspan(s.f1_ghz, s.f2_ghz, color="#eef1f8", zorder=0)
            ax.plot(f / 1e9, y, color=BLUE)
            self._axes(ax, "Frequency (GHz)", label)
            ax.set_xlim(f[0] / 1e9, f[-1] / 1e9)
            ax.set_ylim(0, 1.35 * y[inside].max())
        self.ax_loss.set_title(f"Estimated with Q = {d.q_used:.0f}. Shaded: passband.", fontsize=9, color=GREY)
        self.plots["Loss and delay"].draw_idle()

    def _plot_wide(self):
        d, s, ax = self.design, self.design.spec, self.ax_wide
        ax.clear()
        lo, hi = core.usable_range_ghz(d)
        f = np.unique(np.concatenate([np.linspace(lo, hi, 2000), np.linspace(s.f1_ghz, s.f2_ghz, 300)]))
        ax.plot(f, core._db(core.design_sparams(d, f * 1e9)[1]), color=BLUE)
        self._axes(ax, "Frequency (GHz)", "Transmission S21 (dB)")
        self._masks(ax, lo, hi, -120)
        ax.axvline(2 * d.fc_ghz, color=GREY, linewidth=1, linestyle=":")
        ax.text(2 * d.fc_ghz, -118, " TE20 can travel above this line", color=GREY, fontsize=9, va="bottom")
        ax.set_title(f"The next passband starts at about {d.spurious_ghz:.2f} GHz." if d.spurious_ghz
                     else f"No other passband up to {d.spurious_searched_ghz:.1f} GHz.", fontsize=9, color=GREY)
        self.plots["Wide band"].draw_idle()

    def _plot_tol(self):
        ax = self.ax_tol
        ax.clear()
        if self.tol is None:
            ax.set_axis_off()
            self.tol_text.configure(text="See how many filters still meet the spec when every cut is slightly off.")
        else:
            s, t = self.design.spec, self.tol
            f = t["freqs_ghz"]
            for i, c in enumerate(t["curves_db"]):
                ax.plot(f, c, color=GOLD, alpha=0.25, linewidth=0.8, label="Filters with cutting errors" if not i else None)
            ax.plot(f, core._db(core.design_sparams(self.design, f * 1e9)[0]), color=BLUE, linewidth=1.8, label="As designed")
            self._axes(ax, "Frequency (GHz)", "Reflection S11 (dB)")
            ax.add_patch(Rectangle((s.f1_ghz, -s.rl_db), s.f2_ghz - s.f1_ghz, s.rl_db, facecolor="#f3e6cf", zorder=0))
            ax.set_xlim(f[0], f[-1])
            ax.set_ylim(-45, 0)
            legend = ax.legend(loc="lower right")
            for line in legend.get_lines():
                line.set_alpha(1)
        self.plots["Tolerance"].draw_idle()

    def _plot_geometry(self):
        d, ax = self.design, self.ax_geo
        ax.clear()
        top = core.half_outline_points(d)
        a, wall = d.a_mm, 0.14 * d.a_mm
        x0, x1 = top[0][0], top[-1][0]
        ax.add_patch(Rectangle((x0, -a / 2 - wall), x1 - x0, a + 2 * wall, facecolor="#e2b65c", edgecolor="#6d4c10"))
        ax.add_patch(Polygon(top + [(x, -y) for x, y in reversed(top)], facecolor="white", edgecolor="#6d4c10"))
        xs, _ = core.geometry(d)
        small = 8 if d.order <= 9 else 7
        for i, x in enumerate(xs):
            ax.text(x, a / 2 + 1.5 * wall, f"d{i}\n{d.d_mm[i]:.2f}", ha="center", va="bottom", fontsize=small)
        for j in range(d.order):
            ax.text((xs[j] + xs[j + 1]) / 2, -a / 2 - 1.5 * wall, f"L{j + 1}\n{d.L_face_mm[j]:.2f}",
                    ha="center", va="top", fontsize=small)
        ax.set_xlim(x0 - 1, x1 + 1)
        ax.set_ylim(-1.35 * a, 1.35 * a)
        ax.set_aspect("equal")
        ax.set_axis_off()
        ax.set_title("Seen from above, in mm. d: opening of an iris. L: distance between iris faces.",
                     fontsize=9, color=GREY)
        self.plots["Dimensions"].draw_idle()

    def _fill_table(self):
        self.tree.delete(*self.tree.get_children())
        for row in core.production_rows(self.design):
            if "opening_d_mm" in row:
                self.tree.insert("", "end", tags=("iris",), values=(
                    row["item"], f"{row['opening_d_mm']:.3f}", f"{row['web_width_mm']:.3f}", f"{row['centre_pos_mm']:.3f}"))
            else:
                self.tree.insert("", "end", values=(row["item"], f"{row['length_face_to_face_mm']:.3f}", "", ""))

    # ------------------------------------------------------------ files
    def open_file(self):
        p = filedialog.askopenfilename(filetypes=[("Filter design", "*.json"), ("All files", "*.*")])
        if not p:
            return
        try:
            spec = core.load_spec(p)
        except Exception as exc:  # noqa: BLE001
            self._problem(str(exc) if type(exc) is ValueError else "This file does not contain a filter design.")
            return
        self._fill_inputs(spec)
        self.run_design()

    def _export(self, writer, ext, kind):
        if self.design is None:
            return
        p = filedialog.asksaveasfilename(defaultextension=ext, initialfile="waveguide_filter" + ext,
                                         filetypes=[(kind, "*" + ext)])
        if not p:
            return
        try:
            writer(self.design, p)
        except ImportError:
            self._problem("The DXF drawing needs one more package. Run: pip install ezdxf")
        except OSError as exc:
            self._problem(f"The file could not be saved: {exc.strerror}")
        else:
            self.status.configure(text=f"Saved {p.replace(chr(92), '/').rsplit('/', 1)[-1]}", foreground=GREY)

    def export_json(self):
        self._export(core.to_json, ".json", "Filter design")

    def export_text(self):
        self._export(core.to_text, ".txt", "Text")

    def export_csv(self):
        self._export(core.to_csv, ".csv", "CSV")

    def export_dxf(self):
        self._export(core.to_dxf, ".dxf", "DXF")

    def export_stl(self):
        self._export(core.to_stl, ".stl", "STL")

    def export_touchstone(self):
        self._export(core.to_touchstone, ".s2p", "Touchstone")

    def export_cst(self):
        self._export(core.to_cst_macro, ".bas", "CST macro")


def main():
    root = tk.Tk()
    root.title("Waveguide filter design tool")
    if sys.platform.startswith("linux"):
        ttk.Style(root).theme_use("clam")        # the default Linux theme looks dated
    height = min(860, root.winfo_screenheight() - 90)
    root.geometry(f"{min(1280, root.winfo_screenwidth() - 40)}x{height}")
    root.minsize(1000, 700)
    frame = WaveguideFilterFrame(root)
    frame.pack(fill="both", expand=True)
    root.after(200, frame.run_design)            # start with a worked example
    root.mainloop()


if __name__ == "__main__":
    main()
