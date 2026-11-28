"""
Corrugated Antenna Design Tool - Python port of Corr_Antn_Desg_Tool.m / .fig (MATLAB GUIDE).

    python corr_antn_desg_tool.py                 # open the GUI
    python corr_antn_desg_tool.py --png horn.png  # headless: render the default design

Requires: numpy, matplotlib (tkinter ships with Python).  CST export additionally
needs pywin32 + CST Studio (Windows), or MATLAB - see cst_export.py.
"""
from __future__ import annotations

import argparse
import dataclasses
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from corrugated_horn import HORN_PROFILES, MC_TYPES, HornDesign, HornParams, design_horn

# (label, HornParams field, caster) in the order they appear in the GUIDE figure
FIELDS = [
    ("Minimum Frequency (GHz)", "fmin", float),
    ("Maximum Frequency (GHz)", "fmax", float),
    ("Output Radius Coefficient", "ao_coeff", float),
    ("Pitch", "pitch_div", float),
    ("Pitch to Width (p/w) Ratio", "delta", float),
    ("sigma", "sigma", float),
    ("Input Waveguide Length (mm)", "wgl", float),
    ("Number of Corrugations", "n_corr", int),
    ("Number of Mode Converters", "n_mc", int),
    ("Ring Loaded MC delta", "delta2", float),
    ("Variable p/w slot MC delta", "delta_min", float),
]


def plot_profile(ax, design: HornDesign, params: HornParams) -> None:
    """Same plot as the MATLAB 'Preview' button."""
    ax.clear()
    ax.plot(design.lent, design.rad, linewidth=2)
    ax.set_xlim(-params.wgl - 10, params.n_corr * design.p + 10)
    ax.set_xlabel("Dimension in z Direction (mm)", fontsize=12)
    ax.set_ylabel("Dimension in y Direction (mm)", fontsize=12)
    ax.set_title("Complete Corrugated Horn Profile", fontsize=14)
    ax.grid(True)
    ax.set_aspect("equal", adjustable="datalim")


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Corr_Antn_Desg_Tool")
        self.geometry("1250x700")
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib.figure import Figure

        self.params = HornParams()
        self.design: HornDesign | None = None

        left = ttk.Frame(self, padding=10)
        left.pack(side=tk.LEFT, fill=tk.Y)

        self.vars: dict[str, tk.StringVar] = {}
        for row, (label, field, _) in enumerate(FIELDS):
            ttk.Label(left, text=label).grid(row=row, column=0, sticky="w", pady=2)
            var = tk.StringVar(value=str(getattr(self.params, field)))
            ttk.Entry(left, textvariable=var, width=10).grid(row=row, column=1, padx=6, pady=2)
            self.vars[field] = var

        r = len(FIELDS)
        ttk.Label(left, text="Horn Profile").grid(row=r, column=0, columnspan=2, sticky="w", pady=(12, 0))
        self.profile = ttk.Combobox(left, values=HORN_PROFILES, state="readonly", width=28)
        self.profile.current(0)
        self.profile.grid(row=r + 1, column=0, columnspan=2, sticky="we")

        ttk.Label(left, text="Mode Converter Type").grid(row=r + 2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.mc = ttk.Combobox(left, values=MC_TYPES, state="readonly", width=28)
        self.mc.current(0)
        self.mc.grid(row=r + 3, column=0, columnspan=2, sticky="we")

        btns = ttk.Frame(left)
        btns.grid(row=r + 4, column=0, columnspan=2, pady=16, sticky="we")
        ttk.Button(btns, text="Preview", command=self.on_preview).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Construct (CST)", command=self.on_construct).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Export MATLAB script...", command=self.on_export_script).pack(fill=tk.X, pady=2)
        self.backend = ttk.Combobox(btns, values=["Native (pywin32)", "MATLAB API"], state="readonly")
        self.backend.current(0)
        self.backend.pack(fill=tk.X, pady=(8, 2))
        self.legacy = tk.BooleanVar(value=False)
        ttk.Checkbutton(btns, text="Round dimensions to whole mm\n(original MATLAB behaviour)",
                        variable=self.legacy).pack(anchor="w")

        self.fig = Figure(figsize=(8, 5), dpi=100)
        self.ax = self.fig.add_subplot(111)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self)
        self.canvas.get_tk_widget().pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

    # -- helpers ---------------------------------------------------------------
    def read_params(self) -> HornParams:
        values = {}
        for label, field, cast in FIELDS:
            text = self.vars[field].get().strip()
            try:
                values[field] = cast(float(text)) if cast is int else cast(text)
            except ValueError:
                raise ValueError(f"'{label}': '{text}' is not a valid number") from None
        return HornParams(profile=self.profile.get(), mc_type=self.mc.get(), **values)

    def compute(self) -> bool:
        try:
            self.params = self.read_params()
            self.design = design_horn(self.params)
            return True
        except Exception as exc:  # show any input/geometry problem to the user
            messagebox.showerror("Invalid input", str(exc))
            return False

    # -- callbacks (pushbutton1/2 in the MATLAB code) -----------------------------
    def on_preview(self) -> None:
        if self.compute():
            plot_profile(self.ax, self.design, self.params)
            self.canvas.draw()

    def on_construct(self) -> None:
        if not self.compute():
            return
        try:
            from cst_export import construct_in_cst
            construct_in_cst(self.design, self.params,
                             backend="matlab" if self.backend.current() == 1 else "com",
                             legacy_int_rounding=self.legacy.get())
        except Exception as exc:
            messagebox.showerror("CST", f"Could not build the model in CST:\n{exc}")

    def on_export_script(self) -> None:
        if not self.compute():
            return
        path = filedialog.asksaveasfilename(defaultextension=".m", filetypes=[("MATLAB script", "*.m")])
        if path:
            from cst_export import write_matlab_script
            write_matlab_script(self.design, self.params, path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--png", help="render the default design to this PNG and exit (no GUI)")
    ap.add_argument("--profile", default="Linear", choices=HORN_PROFILES)
    ap.add_argument("--mc", default="Variable Slot Depth", choices=MC_TYPES)
    args = ap.parse_args()

    if args.png:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        prm = dataclasses.replace(HornParams(), profile=args.profile, mc_type=args.mc)
        des = design_horn(prm)
        fig, ax = plt.subplots(figsize=(11, 5))
        plot_profile(ax, des, prm)
        fig.savefig(args.png, dpi=130, bbox_inches="tight")
        return
    App().mainloop()


if __name__ == "__main__":
    main()
