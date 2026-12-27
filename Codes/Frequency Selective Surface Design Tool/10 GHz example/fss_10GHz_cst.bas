' One cell of a frequency selective surface between periodic walls, written by fss_tool.py
' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.
Option Explicit
Dim H As String

Sub Main
  StoreParameter "theta", 30
  StoreParameter "phi", 0
  Step1
  Step2
  Step3
  Step4
  Step5
  Step6
  Step7
End Sub

Sub Step1
  H = ""
  L "With Units"
  L "     .Geometry ""mm"""
  L "     .Frequency ""GHz"""
  L "     .Time ""ns"""
  L "     .TemperatureUnit ""Kelvin"""
  L "     .Voltage ""V"""
  L "     .Current ""A"""
  L "     .Resistance ""Ohm"""
  L "     .Conductance ""S"""
  L "     .Capacitance ""PikoF"""
  L "     .Inductance ""NanoH"""
  L "End With"
  L "Solver.FrequencyRange ""3"", ""20"""
  AddToHistory "units and frequency", H
End Sub

Sub Step2
  H = ""
  L "With Material"
  L "     .Reset"
  L "     .Name ""Copper (annealed)"""
  L "     .FrqType ""all"""
  L "     .Type ""Lossy metal"""
  L "     .SetMaterialUnit ""GHz"", ""mm"""
  L "     .Mue ""1.0"""
  L "     .Kappa ""5.8e+007"""
  L "     .Colour ""1"", ""0.7"", ""0.4"""
  L "     .Create"
  L "End With"
  L "With Material"
  L "     .Reset"
  L "     .Name ""board"""
  L "     .FrqType ""all"""
  L "     .Type ""Normal"""
  L "     .SetMaterialUnit ""GHz"", ""mm"""
  L "     .Epsilon ""3.55"""
  L "     .Mue ""1.0"""
  L "     .TanD ""0.0027"""
  L "     .TanDFreq ""10"""
  L "     .TanDGiven ""True"""
  L "     .TanDModel ""ConstTanD"""
  L "     .Colour ""0.45"", ""0.65"", ""0.5"""
  L "     .Create"
  L "End With"
  AddToHistory "materials", H
End Sub

Sub Step3
  H = ""
  L "With Boundary"
  L "     .Xmin ""unit cell"""
  L "     .Xmax ""unit cell"""
  L "     .Ymin ""unit cell"""
  L "     .Ymax ""unit cell"""
  L "     .Zmin ""expanded open"""
  L "     .Zmax ""expanded open"""
  L "     .Xsymmetry ""none"""
  L "     .Ysymmetry ""none"""
  L "     .Zsymmetry ""none"""
  L "     .ApplyInAllDirections ""False"""
  L "     .XPeriodicShift ""0.0"""
  L "     .YPeriodicShift ""0.0"""
  L "     .ZPeriodicShift ""0.0"""
  L "     .PeriodicUseConstantAngles ""True"""
  L "     .SetPeriodicBoundaryAngles ""theta"", ""phi"""
  L "     .SetPeriodicBoundaryAnglesDirection ""inward"""
  L "     .UnitCellFitToBoundingBox ""False"""
  L "     .UnitCellDs1 ""7.083"""
  L "     .UnitCellDs2 ""7.083"""
  L "     .UnitCellAngle ""90.0"""
  L "End With"
  AddToHistory "boundaries", H
End Sub

Sub Step4
  H = ""
  L "With Brick"
  L "     .Reset"
  L "     .Name ""board"""
  L "     .Component ""fss"""
  L "     .Material ""board"""
  L "     .Xrange ""-3.5415"", ""3.5415"""
  L "     .Yrange ""-3.5415"", ""3.5415"""
  L "     .Zrange ""-0.508"", ""0"""
  L "     .Create"
  L "End With"
  AddToHistory "board", H
End Sub

Sub Step5
  H = ""
  L "With Extrude"
  L "     .Reset"
  L "     .Name ""part0_0"""
  L "     .Component ""fss"""
  L "     .Material ""Copper (annealed)"""
  L "     .Mode ""Pointlist"""
  L "     .Height ""0.035"""
  L "     .Twist ""0"""
  L "     .Taper ""0"""
  L "     .Origin ""0"", ""0"", ""0"""
  L "     .Uvector ""1"", ""0"", ""0"""
  L "     .Vvector ""0"", ""1"", ""0"""
  L "     .Point ""-3.187"", ""-3.187"""
  L "     .LineTo ""3.187"", ""-3.187"""
  L "     .LineTo ""3.187"", ""3.187"""
  L "     .LineTo ""-3.187"", ""3.187"""
  L "     .LineTo ""-3.187"", ""-3.187"""
  L "     .Create"
  L "End With"
  L "With Extrude"
  L "     .Reset"
  L "     .Name ""part0_1"""
  L "     .Component ""fss"""
  L "     .Material ""Copper (annealed)"""
  L "     .Mode ""Pointlist"""
  L "     .Height ""0.035"""
  L "     .Twist ""0"""
  L "     .Taper ""0"""
  L "     .Origin ""0"", ""0"", ""0"""
  L "     .Uvector ""1"", ""0"", ""0"""
  L "     .Vvector ""0"", ""1"", ""0"""
  L "     .Point ""-2.677"", ""-2.677"""
  L "     .LineTo ""2.677"", ""-2.677"""
  L "     .LineTo ""2.677"", ""2.677"""
  L "     .LineTo ""-2.677"", ""2.677"""
  L "     .LineTo ""-2.677"", ""-2.677"""
  L "     .Create"
  L "End With"
  L "Solid.Subtract ""fss:part0_0"", ""fss:part0_1"""
  L "Solid.Rename ""fss:part0_0"", ""copper"""
  AddToHistory "copper", H
End Sub

Sub Step6
  H = ""
  L "With FloquetPort"
  L "     .Reset"
  L "     .SetDialogTheta ""0"""
  L "     .SetDialogPhi ""0"""
  L "     .SetPolarizationIndependentOfScanAnglePhi ""0.0"", ""False"""
  L "     .SetSortCode ""+beta/pw"""
  L "     .SetCustomizedListFlag ""False"""
  L "     .Port ""Zmin"""
  L "     .SetNumberOfModesConsidered ""2"""
  L "     .SetDistanceToReferencePlane ""0.0"""
  L "     .SetUseCircularPolarization ""False"""
  L "     .Port ""Zmax"""
  L "     .SetNumberOfModesConsidered ""2"""
  L "     .SetDistanceToReferencePlane ""0.0"""
  L "     .SetUseCircularPolarization ""False"""
  L "End With"
  AddToHistory "wave ports", H
End Sub

Sub Step7
  H = ""
  L "ChangeSolverType ""HF Frequency Domain"""
  AddToHistory "solver", H
End Sub

Sub L(s As String)
  H = H & s & vbLf
End Sub
