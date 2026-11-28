"""
CST Studio Suite export for the corrugated horn ("Construct" button).

The MATLAB tool called the CST-MATLAB-API (github.com/simos421/CST-MATLAB-API).
Two ways to drive CST from Python are provided:

  backend="com"     Native: talks to CST through COM with pywin32 (Windows, CST installed).
                    Replays exactly the COM calls that the API's Cst* functions make.
                    No MATLAB needed.     pip install pywin32

  backend="matlab"  Runs the original API from MATLAB via the MATLAB Engine for Python,
                    after addpath(genpath(CST_MATLAB_API_PATH)), like line 748 of the
                    original tool.  Needs MATLAB + `pip install matlabengine`.

NOTE ON ROUNDING: the API's Cstcylinder.m wraps every radius and z-position in int2str(),
i.e. the MATLAB tool built CST models with all dimensions rounded to whole millimetres
(the pitch is only ~3 mm!).  backend="com" uses full precision by default; pass
legacy_int_rounding=True to reproduce the old behaviour.  backend="matlab" always rounds,
because that is what Cstcylinder.m does.

!! The COM backend has NOT been run against a real CST installation here.  The geometry
!! it sends is verified against the original MATLAB code; the COM call sequence is a
!! transcription of the API's .m files.
"""
from __future__ import annotations

import math
from typing import List, Sequence, Tuple

from corrugated_horn import HornDesign, HornParams

# Location of the CST-MATLAB-API (line 748 of the original Corr_Antn_Desg_Tool.m).
CST_MATLAB_API_PATH = (
    r"C:\Users\sinam\My Drive\Hobbies\CST\cst-matlab"
    r"\CST-MATLAB-API-master\CST-MATLAB-API-master"
)

MATERIAL = "Copper (annealed)"
COMPONENT = "component1"

Call = Tuple[str, str, tuple]  # (COM object name on mws, method, args)


# --------------------------------------------------------------------------- #
# number formatting
# --------------------------------------------------------------------------- #
def num2str(x: float) -> str:
    return f"{float(x):.12g}"


def int2str(x: float) -> str:
    """MATLAB int2str: round half away from zero."""
    x = float(x)
    return str(int(math.copysign(math.floor(abs(x) + 0.5), x)))


# --------------------------------------------------------------------------- #
# the call list (transcribed from the API's .m files)
# --------------------------------------------------------------------------- #
def _setup_calls(fmin: float, fmax: float) -> List[Call]:
    c: List[Call] = []
    # CstDefaultUnits
    for m, v in [("Geometry", "mm"), ("Frequency", "GHz"), ("Time", "ns"),
                 ("TemperatureUnit", "Kelvin"), ("Voltage", "V"), ("Current", "A"),
                 ("Resistance", "Ohm"), ("Conductance", "S"),
                 ("Capacitance", "PikoF"), ("Inductance", "NanoH")]:
        c.append(("Units", m, (v,)))
    # CstDefineFrequencyRange
    c += [("Solver", "FrequencyRange", (num2str(fmin), num2str(fmax))),
          ("MeshSettings", "SetMeshType", ("Hex",)),
          ("MeshSettings", "Set", ("Version", "1%")),
          ("Mesh", "MeshType", ("PBA",))]
    # CstMeshInitiator
    c += [("FDSolver", "ExtrudeOpenBC", ("True",)),
          ("Mesh", "FPBAAvoidNonRegUnite", ("True",)),
          ("Mesh", "ConsiderSpaceForLowerMeshLimit", ("False",)),
          ("Mesh", "MinimumStepNumber", ("5",)),
          ("MeshSettings", "SetMeshType", ("Hex",)),
          ("MeshSettings", "Set", ("RatioLimitGeometry", "20")),
          ("MeshSettings", "SetMeshType", ("HexTLM",)),
          ("MeshSettings", "Set", ("RatioLimitGeometry", "20")),
          ("PostProcess1D", "ActivateOperation", ("vswr", "true")),
          ("PostProcess1D", "ActivateOperation", ("yz-matrices", "true"))]
    # CstDefineOpenBoundary (all six faces 'expanded open', min frequency = fmin)
    for face in ("Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax"):
        c.append(("Boundary", face, ("expanded open",)))
    for ax in ("X", "Y", "Z"):
        c.append(("Boundary", f"{ax}symmetry", ("none",)))
    for face in ("Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax"):
        c.append(("Boundary", f"{face}Thermal", ("isothermal",)))
    for ax in ("X", "Y", "Z"):
        c.append(("Boundary", f"{ax}symmetryThermal", ("none",)))
    c += [("Boundary", "ApplyInAllDirections", ("False",)),
          ("Boundary", "ApplyInAllDirectionsThermal", ("False",))]
    for face in ("Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax"):
        c += [("Boundary", f"{face}Temperature", ("",)),
              ("Boundary", f"{face}TemperatureType", ("None",))]
    c += [("Boundary", "ReflectionLevel", ("0.0001",)),
          ("Boundary", "MinimumDistanceType", ("Fraction",)),
          ("Boundary", "MinimumDistancePerWavelengthNewMeshEngine", ("4",)),
          ("Boundary", "MinimumDistanceReferenceFrequencyType", ("CenterNMonitors",)),
          ("Boundary", "FrequencyForMinimumDistance", (num2str(fmin),)),
          ("Boundary", "SetAbsoluteDistance", ("0.0",)),
          ("Plot", "DrawBox", ("True",))]
    # CstDefineBackroundMaterial (all spaces 0)
    c.append(("Background", "ResetBackground", ()))
    for f in ("Xmin", "Xmax", "Ymin", "Ymax", "Zmin", "Zmax"):
        c.append(("Background", f"{f}Space", ("0",)))
    c.append(("Background", "ApplyInAllDirections", ("False",)))
    c += [("Material", "Reset", ())]
    for m, a in [("FrqType", ("all",)), ("Type", ("Normal",)),
                 ("MaterialUnit", ("Frequency", "Hz")), ("MaterialUnit", ("Geometry", "m")),
                 ("MaterialUnit", ("Time", "s")), ("MaterialUnit", ("Temperature", "Kelvin")),
                 ("Epsilon", ("1.0",)), ("Mue", ("1.0",)), ("Sigma", ("0.0",)),
                 ("TanD", ("0.0",)), ("TanDFreq", ("0.0",)), ("TanDGiven", ("False",)),
                 ("TanDModel", ("ConstSigma",)), ("SigmaM", ("0",)), ("TanDM", ("0.0",)),
                 ("TanDMFreq", ("0.0",)), ("TanDMGiven", ("False",)),
                 ("TanDMModel", ("ConstSigma",)), ("DispModelEps", ("None",)),
                 ("DispModelMue", ("None",)), ("Rho", ("0.0",)), ("ThermalType", ("Normal",)),
                 ("ThermalConductivity", ("0.0",)), ("HeatCapacity", ("0.0",)),
                 ("MechanicsType", ("Unused",)), ("Colour", ("0.6", "0.6", "0.6")),
                 ("Wireframe", ("False",)), ("Reflection", ("False",)),
                 ("Allowoutline", ("True",)), ("Transparentoutline", ("False",)),
                 ("Transparency", ("0",)), ("ChangeBackgroundMaterial", ())]:
        c.append(("Material", m, a))
    # CstCopperAnnealedLossy
    c += [("Material", "Reset", ()), ("Material", "Name", (MATERIAL,)),
          ("Material", "FrqType", ("all",)), ("Material", "Type", ("Lossy metal",)),
          ("Material", "SetMaterialUnit", ("GHz", "mm")),
          ("Material", "Epsilon", ("1",)), ("Material", "Mue", ("1.0",)),
          ("Material", "Kappa", ("5.8e+007",)), ("Material", "TanD", ("0",)),
          ("Material", "Rho", ("8930.0",)), ("Material", "ThermalType", ("Normal",)),
          ("Material", "ThermalConductivity", ("401.0",)), ("Material", "HeatCapacity", ("0.39",)),
          ("Material", "MechanicsType", ("Isotropic",)),
          ("Material", "YoungsModulus", ("120",)), ("Material", "PoissonsRatio", ("0.33",)),
          ("Material", "ThermalExpansionRate", ("17",)),
          ("Material", "Colour", ("1", "1", "0")),
          ("Material", "Wireframe", ("False",)), ("Material", "Reflection", ("False",)),
          ("Material", "Allowoutline", ("True",)), ("Material", "Transparentoutline", ("False",)),
          ("Material", "Transparency", ("0",)), ("Material", "Create", ())]
    return c


def build_calls(design: HornDesign, params: HornParams, legacy_int_rounding: bool = False) -> List[Call]:
    """Ordered COM calls for the whole model (setup + cylinders + subtractions)."""
    fmt = int2str if legacy_int_rounding else num2str
    calls = _setup_calls(params.fmin, params.fmax)
    for cy in design.cylinders:                      # Cstcylinder(...)
        calls += [("Cylinder", "Reset", ()),
                  ("Cylinder", "Name", (cy.name,)),
                  ("Cylinder", "component", (COMPONENT,)),
                  ("Cylinder", "Material", (MATERIAL,)),
                  ("Cylinder", "Axis", ("Z",)),
                  ("Cylinder", "OuterRadius", (fmt(cy.outer),)),
                  ("Cylinder", "InnerRadius", (fmt(cy.inner),)),
                  ("Cylinder", "Xcenter", ("0",)),
                  ("Cylinder", "Ycenter", ("0",)),
                  ("Cylinder", "Zrange", (fmt(cy.zmin), fmt(cy.zmax))),
                  ("Cylinder", "Create", ())]
    for base, tool in design.subtractions:           # CstSubtract(...)
        calls.append(("Solid", "Subtract", (base, tool)))
    return calls


# --------------------------------------------------------------------------- #
# backend 1: native COM (pywin32)
# --------------------------------------------------------------------------- #
def _sub_object(parent, name):
    """invoke(mws,'Units') in MATLAB; win32com may expose it as property or method."""
    obj = getattr(parent, name)
    return obj if hasattr(obj, "_oleobj_") else obj()


def run_calls_com(mws, calls: Sequence[Call]) -> None:
    cache = {}
    for obj_name, method, args in calls:
        if method == "Reset" or obj_name not in cache:
            cache[obj_name] = _sub_object(mws, obj_name)
        getattr(cache[obj_name], method)(*args)


def construct_in_cst(design: HornDesign, params: HornParams, backend: str = "com",
                     legacy_int_rounding: bool = False):
    if backend == "matlab":
        return construct_via_matlab(design, params)
    try:
        import win32com.client  # type: ignore
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("pywin32 is required for the native backend (pip install pywin32)") from exc
    cst = win32com.client.Dispatch("CSTStudio.application")
    mws = cst.NewMWS()
    run_calls_com(mws, build_calls(design, params, legacy_int_rounding))
    return mws


# --------------------------------------------------------------------------- #
# backend 2: original CST-MATLAB-API through the MATLAB engine
# --------------------------------------------------------------------------- #
def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def matlab_script(design: HornDesign, params: HornParams, api_path: str = CST_MATLAB_API_PATH) -> str:
    """MATLAB code equivalent to pushbutton2_Callback, calling the real API functions."""
    fmin, fmax = num2str(params.fmin), num2str(params.fmax)
    L = [
        f"addpath(genpath({_q(api_path)}));",
        "cst = actxserver('CSTStudio.application');",
        "mws = cst.invoke('NewMWS');",
        "CstDefaultUnits(mws)",
        f"CstDefineFrequencyRange(mws,{fmin},{fmax})",
        "CstMeshInitiator(mws)",
        f"CstDefineOpenBoundary(mws,{fmin},'expanded open','expanded open','expanded open',"
        "'expanded open','expanded open','expanded open')",
        "CstDefineBackroundMaterial(mws,0,0,0,0,0,0)",
        "CstCopperAnnealedLossy(mws)",
    ]
    for c in design.cylinders:
        L.append(f"Cstcylinder(mws,{_q(c.name)},{_q(COMPONENT)},{_q(MATERIAL)},'Z',"
                 f"{c.outer:.17g},{c.inner:.17g},0,0,[{c.zmin:.17g} {c.zmax:.17g}])")
    for base, tool in design.subtractions:
        L.append(f"CstSubtract(mws,{_q(base)},{_q(tool)})")
    return "\n".join(L) + "\n"


def write_matlab_script(design: HornDesign, params: HornParams, path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(matlab_script(design, params))


def construct_via_matlab(design: HornDesign, params: HornParams):  # pragma: no cover
    try:
        import matlab.engine  # type: ignore
    except ImportError as exc:
        raise RuntimeError("MATLAB Engine for Python is required (pip install matlabengine)") from exc
    eng = matlab.engine.start_matlab()
    for line in matlab_script(design, params).splitlines():
        eng.eval(line, nargout=0)
    return eng
