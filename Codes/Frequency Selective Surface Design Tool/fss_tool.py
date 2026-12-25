#!/usr/bin/env python3
"""
FSS Unit Cell Simulator  (tkinter + numpy + matplotlib)

Solvers
  * Circuit : analytic equivalent circuit (ring, square loop, patch, grid only)
  * MoM     : periodic Method of Moments, pixel rooftop basis, Floquet-mode
              spectral Green's function. Thin PEC screen at the air/substrate
              interface of a slab (eps_r, tan_d, h) with air on both sides.
Lattices : square, triangular (modelled as a 1 x sqrt(3) rectangular supercell
           holding two elements, so every shape works on both lattices)
Run      : python fss_tool.py        (pip install numpy matplotlib)
"""
import numpy as np

C0 = 299.792458            # speed of light in mm*GHz
SQ3 = np.sqrt(3.0)

ELEMENTS = {
    "ring": "Circular ring", "loop": "Square loop", "patch": "Square patch",
    "cpatch": "Circular patch", "crossdip": "Cross dipole",
    "jcross": "Jerusalem cross", "tripole": "Tripole",
    "grid": "Square aperture", "capert": "Circular aperture",
    "crossslot": "Cross slot"}
APERTURE = {"grid", "capert", "crossslot"}      # metal = complement of shape
CIRCUIT_OK = {"ring", "loop", "patch", "grid"}


# --------------------------------------------------------------- geometry
def shape(el, X, Y, d, w):
    r = np.hypot(X, Y); ax, ay = np.abs(X), np.abs(Y)
    if el == "ring":
        return (r <= d / 2) & (r >= d / 2 - w)
    if el == "loop":
        m = np.maximum(ax, ay); return (m <= d / 2) & (m >= d / 2 - w)
    if el in ("patch", "grid"):
        return np.maximum(ax, ay) <= d / 2
    if el in ("cpatch", "capert"):
        return r <= d / 2
    cross = ((ax <= d / 2) & (ay <= w / 2)) | ((ay <= d / 2) & (ax <= w / 2))
    if el in ("crossdip", "crossslot"):
        return cross
    if el == "jcross":
        c = d / 2
        caps = (((ax >= d / 2 - w) & (ax <= d / 2) & (ay <= c / 2)) |
                ((ay >= d / 2 - w) & (ay <= d / 2) & (ax <= c / 2)))
        return cross | caps
    if el == "tripole":
        m = np.zeros(X.shape, bool)
        for a in (0, 2 * np.pi / 3, 4 * np.pi / 3):
            u = X * np.cos(a) + Y * np.sin(a)
            v = -X * np.sin(a) + Y * np.cos(a)
            m |= (u >= -w / 2) & (u <= d / 2) & (np.abs(v) <= w / 2)
        return m
    raise ValueError(el)


def cell_geometry(lat, p):
    if lat == "tri":
        return p, p * SQ3, [(0, 0), (p / 2, p * SQ3 / 2)]
    return p, p, [(0, 0)]


def grating_onset(lat, p, th_deg):
    """Lowest frequency [GHz] with a grating lobe, for incidence in the x-z plane."""
    s = abs(np.sin(np.radians(th_deg)))
    if lat == "tri":
        return C0 / p * (4 / 3) / (s + np.sqrt(s * s + 4 / 3 * (1 - s * s)))
    return C0 / (p * (1 + s))


def make_mask(el, lat, p, d, w, N):
    """Boolean metal mask [Nx, Ny] of the (super)cell, pixel centres at (i+.5)dx."""
    Lx, Ly, sites = cell_geometry(lat, p)
    Nx = N + N % 2
    Ny = Nx if lat != "tri" else int(round(Nx * SQ3 / 2)) * 2
    dx, dy = Lx / Nx, Ly / Ny
    X, Y = np.meshgrid((np.arange(Nx) + .5) * dx, (np.arange(Ny) + .5) * dy,
                       indexing="ij")
    m = np.zeros((Nx, Ny), bool)
    for sx, sy in sites:
        for ox in (-Lx, 0, Lx):
            for oy in (-Ly, 0, Ly):
                m |= shape(el, X - sx - ox, Y - sy - oy, d, w)
    if el in APERTURE:
        m = ~m
    if not m.any():
        raise ValueError("Element is smaller than one pixel - increase size or pixels.")
    return m


# ------------------------------------------------------- circuit solver
def _F(p, w, lam, th):
    w = min(max(w, 1e-3), .98 * p)
    b = np.sin(np.pi * w / (2 * p)); b2 = b * b
    sp = p / lam; ct, st = np.cos(th), np.sin(th)
    rd = lambda s: max(1 + s * 2 * sp * st - (sp * ct) ** 2, .02)
    Ap = 1 / np.sqrt(rd(1)) - 1; Am = 1 / np.sqrt(rd(-1)) - 1
    n = .5 * (1 - b2) ** 2 * ((1 - b2 / 4) * (Ap + Am) + 4 * b2 * Ap * Am)
    dn = (1 - b2 / 4) + b2 * (1 + b2 / 2 - b2 * b2 / 8) * (Ap + Am) + 2 * b2 ** 3 * Ap * Am
    return sp * (-np.log(b) + n / dn)


def circuit_sparams(el, lat, p, d, w, er, h, th_deg, pol, freqs):
    th = np.radians(th_deg); pe = p * .9306 if lat == "tri" else p
    ee = 1 + (er - 1) / 2 * (1 - np.exp(-2 * h / p)); g = max(p - d, .02)
    s21 = np.zeros(len(freqs), complex); s11 = np.zeros(len(freqs), complex)
    for i, f in enumerate(freqs):
        lam = C0 / f
        if el in ("ring", "loop"):
            ds = np.pi * (d - w) / 4 if el == "ring" else d
            XL = ds / pe * _F(pe, 2 * w, lam, th)
            BC = 4 * ds / pe * _F(pe, g, lam, th) * ee
            y = -1 / ((XL - 1 / BC) or 1e-9)
        elif el == "patch":
            y = 4 * d / pe * _F(pe, g, lam, th) * ee
        else:
            y = -1 / (_F(pe, g, lam, th) or 1e-9)
        y *= 1 / np.cos(th) if pol == "TE" else np.cos(th)
        s21[i] = 2 / (2 + 1j * y); s11[i] = -1j * y / (2 + 1j * y)
    return s21, s11


# ------------------------------------------------------------ MoM solver
def _kz(k2, kt2):
    kz = np.sqrt(np.asarray(k2 - kt2, dtype=complex))
    kz = np.where(kz.imag > 0, -kz, kz)
    return np.where(np.abs(kz) < 1e-9, 1e-9 - 1e-9j, kz)


def layers(k0, kt2, eps, h):
    """Per polarisation: (Z_air, Z_down, Z_total, slab transfer denominator)."""
    kza = _kz(k0 * k0, kt2); out = {}
    for pol in ("TE", "TM"):
        Za = k0 / kza if pol == "TE" else kza / k0
        if h > 0 and abs(eps - 1) > 1e-12:
            kzd = _kz(k0 * k0 * eps, kt2)
            Zd = k0 / kzd if pol == "TE" else kzd / (k0 * eps)
            t = np.tan(kzd * h)
            Zdn = Zd * (Za + 1j * Zd * t) / (Zd + 1j * Za * t)
            den = np.cos(kzd * h) + 1j * (Zd / Za) * np.sin(kzd * h)
        else:
            Zdn = Za; den = 1 + 0 * Za
        out[pol] = (Za, Zdn, Za * Zdn / (Za + Zdn), den)
    return out


class MoM:
    def __init__(self, el, lat, p, d, w, N=32, M=16):
        self.Lx, self.Ly, _ = cell_geometry(lat, p)
        self.mask = make_mask(el, lat, p, d, w, N)
        Nx, Ny = self.mask.shape; self.dx, self.dy = self.Lx / Nx, self.Ly / Ny
        m = self.mask
        ix, jx = np.nonzero(m & np.roll(m, -1, 0))     # x-directed faces
        iy, jy = np.nonzero(m & np.roll(m, -1, 1))     # y-directed faces
        self.nx, self.ny = len(ix), len(iy)
        self.ix, self.jx, self.iy, self.jy = ix, jx, iy, jy
        self.xf = np.r_[(ix + 1) * self.dx, (iy + .5) * self.dx]
        self.yf = np.r_[(jx + .5) * self.dy, (jy + 1) * self.dy]
        self.isx = np.r_[np.ones(self.nx, bool), np.zeros(self.ny, bool)]
        self.M = M; self.A = self.Lx * self.Ly
        self.n = self.nx + self.ny

    def _amp(self, kx, ky):
        sx = np.sinc(kx * self.dx / (2 * np.pi)); sy = np.sinc(ky * self.dy / (2 * np.pi))
        ex = np.exp(1j * np.outer(self.xf, kx)); ey = np.exp(1j * np.outer(self.yf, ky))
        isx = self.isx[:, None]
        a = np.where(isx, sx[None, :] ** 2, sx[None, :]) * ex
        b = np.where(isx, sy[None, :], sy[None, :] ** 2) * ey
        return self.dx * self.dy * a[:, :, None] * b[:, None, :]

    def solve(self, f, th_deg=0., pol="TE", er=1., tand=0., h=0., current=False):
        k0 = 2 * np.pi * f / C0; M = self.M; eps = er * (1 - 1j * tand)
        kx0 = k0 * np.sin(np.radians(th_deg))
        # the triangular supercell is longer in y, so it needs more modes there to resolve the pixels
        My = int(np.ceil(M * self.Ly / self.Lx - 1e-9))
        kx = kx0 + 2 * np.pi * np.arange(-M, M + 1) / self.Lx
        ky = 2 * np.pi * np.arange(-My, My + 1) / self.Ly
        KX, KY = np.meshgrid(kx, ky, indexing="ij"); KX = KX.ravel(); KY = KY.ravel()
        kt2 = KX ** 2 + KY ** 2; kt = np.sqrt(kt2); ok = kt > 1e-12
        sk = np.where(ok, kt, 1)
        tmx = np.where(ok, KX / sk, 1.); tmy = np.where(ok, KY / sk, 0.)
        tex, tey = -tmy, tmx
        amp = self._amp(kx, ky).reshape(self.n, -1)
        isx = self.isx[:, None]
        PM = amp * np.where(isx, tmx[None, :], tmy[None, :])
        PE = amp * np.where(isx, tex[None, :], tey[None, :])
        L = layers(k0, kt2, eps, h)
        Z = ((PM.conj() * L["TM"][2][None, :]) @ PM.T +
             (PE.conj() * L["TE"][2][None, :]) @ PE.T) / self.A
        i0 = M * (2 * My + 1) + My
        a0 = amp[:, i0]
        L0 = layers(k0, kx0 ** 2, eps, h)
        Za, Zdn, Zt, den = L0[pol]
        E0 = 2 * Zdn / (Zdn + Za); G0 = (Zdn - Za) / (Zdn + Za)
        d_p = np.where(self.isx, 1., 0.) if pol == "TM" else np.where(self.isx, 0., 1.)
        V = a0.conj() * d_p * E0
        I = np.linalg.solve(Z, V)
        Jx = np.sum(I[self.isx] * a0[self.isx]) / self.A
        Jy = np.sum(I[~self.isx] * a0[~self.isx]) / self.A
        Es = {"TM": -L0["TM"][2] * Jx, "TE": -L0["TE"][2] * Jy}
        q = "TM" if pol == "TE" else "TE"
        R = G0 + Es[pol]; Rx = Es[q]
        T = (E0 + Es[pol]) / L0[pol][3]; Tx = Es[q] / L0[q][3]
        out = dict(S11=R, S21=T, S11x=Rx, S21x=Tx,
                   Yp=(1 / L0[pol][0]).real, Yq=(1 / L0[q][0]).real)
        if current:
            Nx, Ny = self.mask.shape
            fx = np.zeros((Nx, Ny), complex); fy = np.zeros((Nx, Ny), complex)
            fx[self.ix, self.jx] = I[:self.nx]; fy[self.iy, self.jy] = I[self.nx:]
            jx_ = .5 * (fx + np.roll(fx, 1, 0)); jy_ = .5 * (fy + np.roll(fy, 1, 1))
            out["J"] = np.hypot(np.abs(jx_), np.abs(jy_))
        return out

    def sweep(self, freqs, th, pol, er, tand, h, cb=None):
        s21 = np.zeros(len(freqs), complex); s11 = np.zeros(len(freqs), complex)
        pwr = np.zeros(len(freqs))
        for i, f in enumerate(freqs):
            r = self.solve(f, th, pol, er, tand, h)
            s21[i], s11[i] = r["S21"], r["S11"]
            pwr[i] = (abs(r["S21"]) ** 2 + abs(r["S11"]) ** 2 +
                      (abs(r["S21x"]) ** 2 + abs(r["S11x"]) ** 2) * r["Yq"] / r["Yp"])
            if cb: cb(i + 1, len(freqs))
        return s21, s11, pwr


# --------------------------------------------------------------- metrics
def db(x): return 20 * np.log10(np.maximum(np.abs(x), 1e-3))


def metrics(f, s21, p, lat, th_deg):
    a = db(s21); mi = int(np.argmin(a)); N = len(f); res = {}
    res["Min |S21|"] = f"{a[mi]:.1f} dB @ {f[mi]:.2f} GHz"
    if a[mi] < -10:
        lo = hi = mi
        while lo > 0 and a[lo - 1] < -10: lo -= 1
        while hi < N - 1 and a[hi + 1] < -10: hi += 1
        res["-10 dB band"] = f"{f[lo]:.2f} - {f[hi]:.2f} GHz (BW {f[hi]-f[lo]:.2f})"
        if 0 < mi < N - 1 and lo > 0 and hi < N - 1:
            res["Centre / frac. BW"] = f"{(f[lo]+f[hi])/2:.2f} GHz / {(f[hi]-f[lo])/((f[lo]+f[hi])/2)*100:.1f} %"
    else:
        res["-10 dB band"] = "none"
    c3 = np.nonzero(a < -3)[0]
    res["First -3 dB"] = f"{f[c3[0]]:.2f} GHz" if len(c3) else "none"
    res["Grating-lobe onset"] = f"{grating_onset(lat, p, th_deg):.2f} GHz"
    return res


# ------------------------------------------------------- cell drawing
def centred(a):
    """Shift an [Nx,Ny] array by half a cell so element 0 sits mid-cell."""
    return np.roll(a, (a.shape[0] // 2, a.shape[1] // 2), (0, 1))


def draw_cell(ax, el, lat, p, d, w, N):
    """3x3 tiling of the (super)cell; metal gold, dielectric dark. Returns note."""
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Rectangle, Polygon
    m = make_mask(el, lat, p, d, w, N); Lx, Ly, _ = cell_geometry(lat, p)
    Nx, Ny = m.shape; dx, dy = Lx / Nx, Ly / Ny
    ax.clear()
    ax.imshow(np.tile(centred(m), (3, 3)).T, origin="lower", interpolation="nearest",
              cmap=ListedColormap(["#2b3340", "#d9ab3e"]), vmin=0, vmax=1,
              extent=[0, 3 * Lx, 0, 3 * Ly])
    ax.add_patch(Rectangle((Lx, Ly), Lx, Ly, fill=False, ec="#4fc3f7", ls="--", lw=1.2))
    if lat == "tri":
        c = (1.5 * Lx, 1.5 * Ly); r = p / SQ3
        ax.add_patch(Polygon([(c[0] + r * np.cos(np.pi / 6 + k * np.pi / 3),
                               c[1] + r * np.sin(np.pi / 6 + k * np.pi / 3)) for k in range(6)],
                             closed=True, fill=False, ec="#ff7043", lw=1.5))
    ax.set_title(f"{'Supercell (dashed, 2 elem) + hex cell (orange)' if lat == 'tri' else 'Unit cell (dashed)'}"
                 f" - mesh {Nx}x{Ny}", fontsize=8)
    ax.set_xlabel("mm", fontsize=8); ax.tick_params(labelsize=7)
    wpx = w / min(dx, dy)
    return f"Strip width = {wpx:.1f} pixels - increase pixels/period (N)" if (
        el not in ("patch", "cpatch", "grid", "capert") and wpx < 2) else ""


# ------------------------------------------------------------------- GUI
def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    import matplotlib
    matplotlib.use("TkAgg")
    import matplotlib.patches
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk

    PARAMS = [("p", "Period p [mm]", 10), ("d", "Element size d [mm]", 8),
              ("w", "Strip width w [mm]", 0.8), ("er", "Substrate eps_r", 1.0),
              ("tand", "Loss tangent", 0.0), ("h", "Substrate h [mm]", 0.0),
              ("th", "Incidence theta [deg]", 0), ("f1", "Start f [GHz]", 1),
              ("f2", "Stop f [GHz]", 25), ("nf", "Freq points", 41),
              ("N", "MoM pixels / period", 32), ("M", "Floquet modes +/-M (>=N/2)", 16)]

    class App:
        def __init__(s, root):
            s.root = root; root.title("FSS Unit Cell Simulator"); s.mom = None; s.res = None
            lf = ttk.Frame(root, padding=8); lf.grid(row=0, column=0, sticky="ns")
            def combo(label, values, default):
                ttk.Label(lf, text=label).pack(anchor="w")
                v = tk.StringVar(value=default)
                cb = ttk.Combobox(lf, textvariable=v, values=values, state="readonly")
                cb.pack(fill="x", pady=(0, 4)); s.combos.append((label, cb))
                return v
            s.combos = []
            s.el = combo("Element", [f"{k}: {v}" for k, v in ELEMENTS.items()], "loop: Square loop")
            s.lat = combo("Lattice", ["Square", "Triangular"], "Square")
            s.solver = combo("Solver", ["MoM", "Circuit", "Both"], "MoM")
            s.pol = combo("Polarisation", ["TE", "TM"], "TE")
            s.pm = combo("Plot", ["|S| dB", "S21 phase"], "|S| dB")
            s.v = {}
            for k, lab, dv in PARAMS:
                r = ttk.Frame(lf); r.pack(fill="x", pady=1)
                ttk.Label(r, text=lab, width=24).pack(side="left")
                s.v[k] = tk.StringVar(value=str(dv)); e = ttk.Entry(r, textvariable=s.v[k], width=8); e.pack(side="right")
                if k in ("p", "d", "w", "N"):
                    e.bind("<Return>", s.update_view); e.bind("<FocusOut>", s.update_view)
            for label, cb in s.combos:
                if label in ("Element", "Lattice"): cb.bind("<<ComboboxSelected>>", s.update_view)
            ttk.Button(lf, text="Update view", command=s.update_view).pack(fill="x", pady=(8, 2))
            ttk.Button(lf, text="Simulate", command=s.simulate).pack(fill="x", pady=2)
            r = ttk.Frame(lf); r.pack(fill="x")
            ttk.Label(r, text="Current @ f [GHz]", width=24).pack(side="left")
            s.fc = tk.StringVar(value=""); ttk.Entry(r, textvariable=s.fc, width=8).pack(side="right")
            ttk.Button(lf, text="Show current density", command=s.show_current).pack(fill="x", pady=2)
            ttk.Button(lf, text="Export CSV", command=s.export).pack(fill="x", pady=2)
            s.status = tk.StringVar(value="Ready"); ttk.Label(lf, textvariable=s.status, wraplength=250).pack(anchor="w", pady=4)
            s.info = tk.Text(lf, width=34, height=8, font=("Consolas", 9)); s.info.pack(fill="x")
            rf = ttk.Frame(root); rf.grid(row=0, column=1, sticky="nsew")
            root.columnconfigure(1, weight=1); root.rowconfigure(0, weight=1)
            s.fig = Figure(figsize=(10, 6.2), dpi=100)
            gs = s.fig.add_gridspec(2, 2, width_ratios=[1, 1.5])
            s.axg = s.fig.add_subplot(gs[0, 0]); s.axc = s.fig.add_subplot(gs[1, 0]); s.axs = s.fig.add_subplot(gs[:, 1])
            s.cv = FigureCanvasTkAgg(s.fig, rf); s.cv.get_tk_widget().pack(fill="both", expand=True)
            NavigationToolbar2Tk(s.cv, rf)
            s.simulate()

        def prm(s):
            o = {k: float(s.v[k].get()) for k, _, _ in PARAMS}
            o["nf"] = int(o["nf"]); o["N"] = int(o["N"]); o["M"] = int(o["M"])
            o["el"] = s.el.get().split(":")[0]; o["lat"] = "tri" if s.lat.get() == "Triangular" else "sq"
            o["pol"] = s.pol.get()
            o["d"] = min(o["d"], o["p"] * .98); o["w"] = min(o["w"], o["d"] / 2)
            return o

        def draw_geo(s, o):
            return draw_cell(s.axg, o["el"], o["lat"], o["p"], o["d"], o["w"], max(o["N"], 16))

        def update_view(s, *_):
            if not hasattr(s, "cv"): return
            try:
                o = s.prm(); warn = s.draw_geo(o); s.cv.draw()
                s.status.set(warn or "View updated (geometry only)")
            except Exception as e:
                s.status.set(f"View error: {e}")

        def simulate(s):
            try:
                o = s.prm(); s.o = o
                if o["f2"] <= o["f1"]: raise ValueError("Stop f must exceed start f")
                f = np.linspace(o["f1"], o["f2"], max(o["nf"], 2)); mode = s.solver.get()
                s.draw_geo(o); s.res = {"f": f}
                if mode in ("Circuit", "Both"):
                    if o["el"] in CIRCUIT_OK:
                        s.res["circ"] = circuit_sparams(o["el"], o["lat"], o["p"], o["d"], o["w"], o["er"], o["h"], o["th"], o["pol"], f)
                    elif mode == "Circuit":
                        raise ValueError("No circuit model for this element - use MoM")
                if mode in ("MoM", "Both"):
                    s.status.set("Building MoM mesh..."); s.root.update()
                    s.mom = MoM(o["el"], o["lat"], o["p"], o["d"], o["w"], o["N"], o["M"])
                    def cb(i, n): s.status.set(f"MoM {i}/{n}  ({s.mom.n} unknowns)"); s.root.update()
                    a, b, pw = s.mom.sweep(f, o["th"], o["pol"], o["er"], o["tand"], o["h"], cb)
                    s.res["mom"] = (a, b); s.res["pw"] = pw
                s.plot(); s.axc.clear(); s.axc.set_title("Current density (press button)", fontsize=9); s.cv.draw()
                msg = "Done"
                if "pw" in s.res and o["tand"] == 0:
                    ok = f < grating_onset(o["lat"], o["p"], o["th"]) * .98
                    if ok.any(): msg += f" | max power-balance error {np.max(np.abs(1 - s.res['pw'][ok])):.1e}"
                if "mom" in s.res and o["M"] < o["N"] / 2.2:
                    msg += " | WARNING: M too small for N, MoM under-converged (use M >= N/2)"
                s.status.set(msg)
            except Exception as e:
                messagebox.showerror("Error", str(e)); s.status.set("Error")

        def plot(s):
            o, f, ax = s.o, s.res["f"], s.axs; ax.clear(); ph = s.pm.get() == "S21 phase"
            for key, ls, lab in (("mom", "-", "MoM"), ("circ", "--", "Circuit")):
                if key not in s.res: continue
                a, b = s.res[key]
                if ph: ax.plot(f, np.degrees(np.unwrap(np.angle(a))), ls, label=f"S21 {lab}")
                else:
                    ax.plot(f, db(a), ls, color="C0", label=f"S21 {lab}"); ax.plot(f, db(b), ls, color="C1", label=f"S11 {lab}")
            fgl = grating_onset(o["lat"], o["p"], o["th"])
            if fgl < f[-1]: ax.axvspan(max(fgl, f[0]), f[-1], color="grey", alpha=.15, label="grating lobes")
            ax.set_xlabel("Frequency [GHz]"); ax.set_ylabel("deg" if ph else "dB"); ax.grid(alpha=.3)
            if not ph: ax.set_ylim(-40, 2)
            ax.legend(fontsize=8); ax.set_title(f"{ELEMENTS[o['el']]}, {s.lat.get()} lattice, {o['pol']}, theta={o['th']:.0f} deg", fontsize=10)
            key = "mom" if "mom" in s.res else "circ"
            s.info.delete("1.0", "end")
            for k, v in metrics(f, s.res[key][0], o["p"], o["lat"], o["th"]).items(): s.info.insert("end", f"{k}:\n  {v}\n")
            a = db(s.res[key][0]); s.fc.set(f"{f[int(np.argmin(a))]:.2f}")
            s.fig.tight_layout(); s.cv.draw()

        def show_current(s):
            if s.mom is None: return messagebox.showinfo("Current", "Run the MoM solver first")
            o = s.o; r = s.mom.solve(float(s.fc.get()), o["th"], o["pol"], o["er"], o["tand"], o["h"], current=True)
            J = r["J"]; s.axc.clear()
            s.axc.imshow(centred(J).T, origin="lower", cmap="inferno", extent=[0, s.mom.Lx, 0, s.mom.Ly])
            s.axc.set_title(f"|J| at {s.fc.get()} GHz", fontsize=9); s.axc.set_xlabel("mm"); s.axc.tick_params(labelsize=7)
            s.cv.draw()

        def export(s):
            if not s.res: return
            fn = filedialog.asksaveasfilename(defaultextension=".csv")
            if not fn: return
            cols = ["f_GHz"]; data = [s.res["f"]]
            for key in ("mom", "circ"):
                if key in s.res:
                    a, b = s.res[key]; cols += [f"S21_dB_{key}", f"S21_phase_deg_{key}", f"S11_dB_{key}"]
                    data += [db(a), np.degrees(np.angle(a)), db(b)]
            np.savetxt(fn, np.column_stack(data), delimiter=",", header=",".join(cols), comments="")

    root = tk.Tk(); App(root); root.mainloop()


if __name__ == "__main__":
    run_gui()
