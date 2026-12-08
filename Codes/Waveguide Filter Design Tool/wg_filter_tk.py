"""
wg_filter_tk.py
===============
Tkinter "Waveguide Filter" tab for the TICRA-style GUI.

    from wg_filter_tk import WaveguideFilterFrame
    notebook.add(WaveguideFilterFrame(notebook), text="Waveguide Filter")

Standalone test:  python wg_filter_tk.py
Needs: numpy, scipy, matplotlib (and ezdxf for DXF export) + wg_filter_core.py in the same folder.

References
----------
The methods are standard microwave-filter theory; no third-party code was copied.
Equation/page numbers are deliberately not quoted - check them in your own edition.

[1] G. L. Matthaei, L. Young, E. M. T. Jones, "Microwave Filters, Impedance-Matching
    Networks, and Coupling Structures", McGraw-Hill, 1964 (reprint Artech House, 1980).
    - Chebyshev low-pass prototype g-values (ch. 4)
    - Direct-coupled-cavity waveguide filters: guide-wavelength frequency mapping,
      impedance-inverter values K/Z0 and shunt-iris + negative-line equivalent (ch. 8)
[2] N. Marcuvitz (ed.), "Waveguide Handbook", MIT Rad. Lab. Series vol. 10, McGraw-Hill, 1951
    (reprint IET, 1986). Inductive iris (symmetrical window) shunt susceptance; the code
    uses the first-order thin-iris form.  See also R. E. Collin, "Foundations for Microwave
    Engineering", 2nd ed., Wiley/IEEE Press, 2001, for iris/window discontinuities.
[3] S. B. Cohn, "Direct-Coupled-Resonator Filters", Proc. IRE, vol. 45, no. 2, pp. 187-196,
    Feb. 1957. Direct-coupled resonator filter theory; the mid-band dissipation-loss
    estimate sum(g_i)/(FBW*Qu) is the classical result of this line of work.
[4] D. M. Pozar, "Microwave Engineering", 4th ed., Wiley, 2012.
    Rectangular-waveguide TE10 relations (cutoff, guide wavelength), the unloaded Q of a
    TE10l rectangular cavity, surface resistance, and the Chebyshev order/ripple relations.
[5] Standard rectangular waveguide inner dimensions (WR-xx table): EIA RS-261 / IEC 60153-2
    (and MIL-DTL-85); bulk conductivities are typical handbook values - use your supplier's data.

Third-party libraries used: numpy, scipy (least_squares), matplotlib, ezdxf (optional,
DXF export), tkinter (Python standard library).  Check their licences when you publish.

Disclaimer
----------
Design aid only: first-order thin-iris, TE10-only model.  Verify with a full-wave EM
solver and measurement before manufacturing.  Provided "as is" without warranty.
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
from matplotlib.figure import Figure
from matplotlib.patches import Polygon
from matplotlib.transforms import blended_transform_factory
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk

import wg_filter_core as core


class WaveguideFilterFrame(ttk.Frame):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.design = None
        self.tol = None
        self._q: queue.Queue = queue.Queue()
        self._busy = False
        self._build_vars()
        self._build_ui()
        self._on_wg_changed()

    # ------------------------------------------------------------ variables
    def _build_vars(self):
        self.v = {
            "f1": tk.StringVar(value="9.5"), "f2": tk.StringVar(value="10.5"),
            "rl": tk.StringVar(value="20"),
            "slo": tk.StringVar(value="8.8"), "rlo": tk.StringVar(value="40"),
            "shi": tk.StringVar(value="11.2"), "rhi": tk.StringVar(value="40"),
            "a": tk.StringVar(value="22.86"), "b": tk.StringVar(value="10.16"),
            "t": tk.StringVar(value="1.0"), "order": tk.StringVar(value="0"),
            "tol_d": tk.StringVar(value="0.02"), "tol_l": tk.StringVar(value="0.02"),
        }
        self.use_lo = tk.BooleanVar(value=True)
        self.use_hi = tk.BooleanVar(value=True)
        self.opt = tk.BooleanVar(value=True)
        self.wg = tk.StringVar(value="Auto")
        self.mat = tk.StringVar(value=list(core.MATERIALS.keys())[0])

    # ------------------------------------------------------------------ UI
    def _entry(self, parent, row, label, key, unit=""):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=4, pady=1)
        e = ttk.Entry(parent, textvariable=self.v[key], width=9)
        e.grid(row=row, column=1, sticky="e", padx=2, pady=1)
        ttk.Label(parent, text=unit).grid(row=row, column=2, sticky="w")
        return e

    def _build_ui(self):
        pw = ttk.PanedWindow(self, orient="horizontal")
        pw.pack(fill="both", expand=True)

        left = ttk.Frame(pw)
        pw.add(left, weight=0)

        g = ttk.LabelFrame(left, text="Passband")
        g.pack(fill="x", padx=4, pady=3)
        self._entry(g, 0, "Lower edge f1", "f1", "GHz")
        self._entry(g, 1, "Upper edge f2", "f2", "GHz")
        self._entry(g, 2, "Return loss (in band)", "rl", "dB")

        g = ttk.LabelFrame(left, text="Selectivity (skirt slope)")
        g.pack(fill="x", padx=4, pady=3)
        ttk.Checkbutton(g, text="Lower stopband", variable=self.use_lo).grid(row=0, column=0, columnspan=3, sticky="w")
        self._entry(g, 1, "  rejection reached at", "slo", "GHz")
        self._entry(g, 2, "  rejection >=", "rlo", "dB")
        ttk.Checkbutton(g, text="Upper stopband", variable=self.use_hi).grid(row=3, column=0, columnspan=3, sticky="w")
        self._entry(g, 4, "  rejection reached at", "shi", "GHz")
        self._entry(g, 5, "  rejection >=", "rhi", "dB")

        g = ttk.LabelFrame(left, text="Hardware")
        g.pack(fill="x", padx=4, pady=3)
        ttk.Label(g, text="Waveguide").grid(row=0, column=0, sticky="w", padx=4)
        cb = ttk.Combobox(g, textvariable=self.wg, state="readonly", width=9,
                          values=["Auto", "Custom"] + list(core.WR_TABLE.keys()))
        cb.grid(row=0, column=1, sticky="e")
        cb.bind("<<ComboboxSelected>>", lambda _e: self._on_wg_changed())
        self.e_a = self._entry(g, 1, "  custom a", "a", "mm")
        self.e_b = self._entry(g, 2, "  custom b", "b", "mm")
        self._entry(g, 3, "Order (0 = auto)", "order")
        self._entry(g, 4, "Iris thickness", "t", "mm")
        ttk.Label(g, text="Wall material").grid(row=5, column=0, sticky="w", padx=4)
        ttk.Combobox(g, textvariable=self.mat, state="readonly", width=14,
                     values=list(core.MATERIALS.keys())).grid(row=5, column=1, columnspan=2, sticky="e")
        ttk.Checkbutton(g, text="Refine against spec (recommended)", variable=self.opt).grid(
            row=6, column=0, columnspan=3, sticky="w", padx=4)

        g = ttk.LabelFrame(left, text="Manufacturing tolerance study")
        g.pack(fill="x", padx=4, pady=3)
        self._entry(g, 0, "Iris opening  +/-", "tol_d", "mm")
        self._entry(g, 1, "Cavity length +/-", "tol_l", "mm")

        bf = ttk.Frame(left)
        bf.pack(fill="x", padx=4, pady=4)
        self.btn_design = ttk.Button(bf, text="Design filter", command=self.run_design)
        self.btn_tol = ttk.Button(bf, text="Tolerance analysis", command=self.run_tolerance)
        self.btn_design.grid(row=0, column=0, sticky="ew", padx=1, pady=1)
        self.btn_tol.grid(row=0, column=1, sticky="ew", padx=1, pady=1)
        ttk.Button(bf, text="Export CSV", command=self.export_csv).grid(row=1, column=0, sticky="ew", padx=1, pady=1)
        ttk.Button(bf, text="Export DXF", command=self.export_dxf).grid(row=1, column=1, sticky="ew", padx=1, pady=1)
        ttk.Button(bf, text="Export JSON", command=self.export_json).grid(row=2, column=0, columnspan=2, sticky="ew", padx=1, pady=1)
        bf.columnconfigure(0, weight=1)
        bf.columnconfigure(1, weight=1)
        self.status = ttk.Label(left, text="Ready", foreground="gray")
        self.status.pack(anchor="w", padx=6)

        # ---- right side
        right = ttk.PanedWindow(pw, orient="vertical")
        pw.add(right, weight=1)

        top = ttk.Frame(right)
        right.add(top, weight=4)
        self.fig = Figure(figsize=(8, 8), layout="constrained")
        self.ax_resp, self.ax_tol, self.ax_geo = self.fig.subplots(
            3, 1, gridspec_kw={"height_ratios": [4, 3.4, 2.2]})
        self.canvas = FigureCanvasTkAgg(self.fig, master=top)
        NavigationToolbar2Tk(self.canvas, top).update()
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

        mid = ttk.Frame(right)
        right.add(mid, weight=2)
        cols = ("item", "c1", "c2", "c3", "c4")
        self.tree = ttk.Treeview(mid, columns=cols, show="headings", height=8)
        heads = ["Item", "Opening d / Length face-face [mm]", "Web / Length centre-centre [mm]",
                 "Thickness / inner a [mm]", "Position / inner b [mm]"]
        for c, h in zip(cols, heads):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=150, anchor="center")
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        bot = ttk.Frame(right)
        right.add(bot, weight=1)
        self.summary = tk.Text(bot, height=8, wrap="word")
        self.summary.pack(fill="both", expand=True)
        self.summary.configure(state="disabled")

    def _on_wg_changed(self):
        state = "normal" if self.wg.get() == "Custom" else "disabled"
        self.e_a.configure(state=state)
        self.e_b.configure(state=state)

    # ------------------------------------------------------------ helpers
    def _f(self, key):
        return float(self.v[key].get().replace(",", "."))

    def _spec(self):
        lo, hi = self.use_lo.get(), self.use_hi.get()
        return core.FilterSpec(
            f1_ghz=self._f("f1"), f2_ghz=self._f("f2"), rl_db=self._f("rl"),
            stop_lo_ghz=self._f("slo") if lo else None, stop_lo_rej_db=self._f("rlo") if lo else None,
            stop_hi_ghz=self._f("shi") if hi else None, stop_hi_rej_db=self._f("rhi") if hi else None,
            order=int(float(self.v["order"].get())), waveguide=self.wg.get(),
            a_mm=self._f("a"), b_mm=self._f("b"), iris_t_mm=self._f("t"),
            sigma=core.MATERIALS[self.mat.get()], optimize=self.opt.get())

    def _set_summary(self, text, append=False):
        self.summary.configure(state="normal")
        if not append:
            self.summary.delete("1.0", "end")
        self.summary.insert("end", text)
        self.summary.configure(state="disabled")

    def _run_async(self, work, done, msg):
        """Run `work()` in a thread; call `done(result)` on the Tk thread when finished."""
        if self._busy:
            return
        self._busy = True
        self.status.configure(text=msg)
        for b in (self.btn_design, self.btn_tol):
            b.state(["disabled"])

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
        for b in (self.btn_design, self.btn_tol):
            b.state(["!disabled"])
        self.status.configure(text="Ready")
        if kind == "err":
            messagebox.showwarning("Waveguide filter", str(payload))
        else:
            done(payload)

    # ------------------------------------------------------------ actions
    def run_design(self):
        try:
            spec = self._spec()
        except Exception as exc:  # noqa: BLE001
            messagebox.showwarning("Waveguide filter", f"Invalid input: {exc}")
            return

        def done(design):
            self.design = design
            self.tol = None
            self._refresh()

        self._run_async(lambda: core.design_filter(spec), done, "Designing...")

    def run_tolerance(self):
        if self.design is None:
            messagebox.showinfo("Waveguide filter", "Design a filter first.")
            return
        try:
            td, tl = self._f("tol_d"), self._f("tol_l")
        except Exception as exc:  # noqa: BLE001
            messagebox.showwarning("Waveguide filter", f"Invalid input: {exc}")
            return
        design = self.design

        def done(tol):
            self.tol = tol
            self._plot_tol()
            self.canvas.draw_idle()
            self._set_summary(
                f"\n\nTolerance study (+/-{td:.3f} mm irises, +/-{tl:.3f} mm cavities, {len(tol['worst_rl'])} trials)\n"
                f"  median worst in-band RL {tol['median_rl']:.1f} dB, 5th percentile {tol['p05_rl']:.1f} dB\n"
                f"  yield >= {design.spec.rl_db:.0f} dB: {100*tol['yield_spec']:.0f} %,  "
                f">= 15 dB: {100*tol['yield_15dB']:.0f} %,  >= 10 dB: {100*tol['yield_10dB']:.0f} %\n"
                f"  (machined-feature tolerance only; tuning screws are not modelled)", append=True)

        self._run_async(lambda: core.tolerance_analysis(design, td, tl), done, "Running Monte-Carlo...")

    # -------------------------------------------------------------- plots
    def _refresh(self):
        self._plot_response()
        self._plot_tol()
        self._plot_geometry()
        self.canvas.draw_idle()
        self._fill_table()
        self._fill_summary()

    def _plot_response(self):
        d, s = self.design, self.design.spec
        ax = self.ax_resp
        ax.clear()
        fc = d.fc_ghz * 1e9
        bw = (s.f2_ghz - s.f1_ghz) * 1e9
        lo, hi = core._analysis_range(s, fc, bw)
        F = np.linspace(max(1.02 * fc, lo - 0.5 * bw), min(1.98 * fc, hi + 0.5 * bw), 1201)
        s11, s21 = core.design_sparams(d, F)
        ax.plot(F / 1e9, core._db(s21), label="S21")
        ax.plot(F / 1e9, core._db(s11), label="S11")
        ax.axvspan(s.f1_ghz, s.f2_ghz, color="g", alpha=0.08)
        ax.hlines(-s.rl_db, s.f1_ghz, s.f2_ghz, colors="r", linestyles="--", lw=1)
        if s.stop_lo_ghz and s.stop_lo_rej_db:
            ax.hlines(-s.stop_lo_rej_db, F[0] / 1e9, s.stop_lo_ghz, colors="r", linestyles="--", lw=1)
        if s.stop_hi_ghz and s.stop_hi_rej_db:
            ax.hlines(-s.stop_hi_rej_db, s.stop_hi_ghz, F[-1] / 1e9, colors="r", linestyles="--", lw=1)
        ax.set_ylim(-max(80, (s.stop_lo_rej_db or 0) + 20, (s.stop_hi_rej_db or 0) + 20), 2)
        ax.set_xlabel("Frequency [GHz]")
        ax.set_ylabel("[dB]")
        ax.set_title(f"{d.wg_name}  order {d.order}  (dashed = spec masks, lossless model)")
        ax.grid(True, alpha=0.3)
        ax.legend(loc="lower right", fontsize=8)

    def _plot_tol(self):
        ax = self.ax_tol
        ax.clear()
        s = self.design.spec
        if self.tol is None:
            ax.text(0.5, 0.5, "Press 'Tolerance analysis' for the Monte-Carlo S11 spread",
                    ha="center", va="center", transform=ax.transAxes, color="gray")
            ax.set_xticks([])
            ax.set_yticks([])
            return
        t = self.tol
        for c in t["curves_db"]:
            ax.plot(t["freqs_ghz"], c, color="tab:orange", alpha=0.25, lw=0.8)
        ax.plot(t["freqs_ghz"], core._db(core.design_sparams(self.design, t["freqs_ghz"] * 1e9)[0]),
                color="k", lw=1.2, label="nominal S11")
        ax.axvspan(s.f1_ghz, s.f2_ghz, color="g", alpha=0.08)
        ax.axhline(-s.rl_db, color="r", ls="--", lw=1)
        ax.set_ylim(-40, 0)
        ax.set_xlabel("Frequency [GHz]")
        ax.set_ylabel("S11 [dB]")
        ax.set_title("Manufacturing tolerance: S11 of random samples")
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=8, loc="lower right")

    def _plot_geometry(self):
        d = self.design
        ax = self.ax_geo
        ax.clear()
        xs, stub = core.geometry(d)
        a, t = d.a_mm, d.t_mm
        x_min, x_max = -stub, xs[-1] + stub
        half = a / 2 + 3
        for sgn in (1, -1):
            ax.add_patch(Polygon([(x_min, sgn * a / 2), (x_max, sgn * a / 2),
                                  (x_max, sgn * half), (x_min, sgn * half)], color="0.35"))
        # labels: x in data units, y in axes fraction -> they can never leave the axes
        tr = blended_transform_factory(ax.transData, ax.transAxes)
        for i, xc in enumerate(xs):
            dh = d.d_mm[i] / 2
            for sgn in (1, -1):
                ax.add_patch(Polygon([(xc - t / 2, sgn * dh), (xc + t / 2, sgn * dh),
                                      (xc + t / 2, sgn * a / 2), (xc - t / 2, sgn * a / 2)], color="0.35"))
            ax.text(xc, 0.98, f"d{i}\n{d.d_mm[i]:.2f}", transform=tr, ha="center", va="top", fontsize=7)
        for j in range(d.order):
            xm = 0.5 * (xs[j] + xs[j + 1])
            ax.text(xm, 0.02, f"L{j + 1}\n{d.L_face_mm[j]:.2f}", transform=tr, ha="center", va="bottom", fontsize=7)
        ax.set_xlim(x_min - 2, x_max + 2)
        ax.set_ylim(-(a / 2 + 0.62 * a), a / 2 + 0.62 * a)   # head-room for the labels
        ax.set_aspect("auto")
        ax.set_title("H-plane top view (positions to scale along the axis; mm; L = face-to-face cavity length)", fontsize=9)
        ax.set_xlabel("[mm]")
        ax.set_yticks([])

    # ------------------------------------------------------- table / text
    def _fill_table(self):
        self.tree.delete(*self.tree.get_children())
        for row in core.production_rows(self.design):
            if row["item"].startswith("Iris"):
                vals = (row["item"], f"{row['opening_d_mm']:.3f}", f"{row['web_width_mm']:.3f}",
                        f"{row['thickness_mm']:.3f}", f"{row['centre_pos_mm']:.3f}")
            else:
                vals = (row["item"], f"{row['length_face_to_face_mm']:.3f}",
                        f"{row['length_centre_to_centre_mm']:.3f}",
                        f"{row['inner_a_mm']:.3f}", f"{row['inner_b_mm']:.3f}")
            self.tree.insert("", "end", values=vals)

    def _fill_summary(self):
        d = self.design
        lines = [
            f"Guide {d.wg_name}: a = {d.a_mm:.3f} mm, b = {d.b_mm:.3f} mm   (fc = {d.fc_ghz:.3f} GHz)",
            f"Centre f0 = {d.f0_ghz:.4f} GHz   lambda_g0 = {d.lam_g0_mm:.3f} mm   FBW = {100*d.fbw:.2f} %",
            f"Chebyshev order {d.order}   refined: {'yes' if d.optimized else 'no'}",
            f"Overall length (outer iris faces) {d.total_length_mm:.2f} mm  (+ flanges / port sections)",
            f"Estimated unloaded Q ~ {d.q_unloaded:.0f}   mid-band insertion loss ~ {d.est_il_db:.2f} dB (smooth walls)",
            f"Check: worst in-band RL {d.check.get('worst_rl_db', float('nan')):.1f} dB"
            + (f", low rejection {d.check['lo_rej_db']:.1f} dB" if 'lo_rej_db' in d.check else "")
            + (f", high rejection {d.check['hi_rej_db']:.1f} dB" if 'hi_rej_db' in d.check else ""),
        ]
        lines += ["WARNING: " + w for w in d.warnings]
        lines.append("NOTE: first-order thin-iris model. Verify and tune with a full-wave solver before cutting metal.")
        self._set_summary("\n".join(lines))

    # ------------------------------------------------------------ export
    def _need_design(self):
        if self.design is None:
            messagebox.showinfo("Waveguide filter", "Design a filter first.")
            return False
        return True

    def export_csv(self):
        if self._need_design():
            p = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="waveguide_filter.csv",
                                             filetypes=[("CSV", "*.csv")])
            if p:
                core.to_csv(self.design, p)

    def export_json(self):
        if self._need_design():
            p = filedialog.asksaveasfilename(defaultextension=".json", initialfile="waveguide_filter.json",
                                             filetypes=[("JSON", "*.json")])
            if p:
                core.to_json(self.design, p)

    def export_dxf(self):
        if self._need_design():
            p = filedialog.asksaveasfilename(defaultextension=".dxf", initialfile="waveguide_filter.dxf",
                                             filetypes=[("DXF", "*.dxf")])
            if p:
                try:
                    core.to_dxf(self.design, p)
                except ImportError:
                    messagebox.showwarning("DXF", "DXF export needs the 'ezdxf' package:  pip install ezdxf")


if __name__ == "__main__":
    root = tk.Tk()
    root.title("Waveguide filter designer")
    root.geometry("1350x900")
    WaveguideFilterFrame(root).pack(fill="both", expand=True)
    root.mainloop()
