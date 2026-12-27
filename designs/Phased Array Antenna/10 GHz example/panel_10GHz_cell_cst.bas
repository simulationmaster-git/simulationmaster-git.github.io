' One patch of a phased array between periodic walls, written by phased_array_tool.py
' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.
Option Explicit
Dim H As String

Sub Main
  StoreParameter "theta", 0
  StoreParameter "phi", 0
  Step1
  Step2
  Step3
  Step4
  Step5
  Step6
  Step7
  Step8
  Step9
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
  L "Solver.FrequencyRange ""8.5"", ""11.5"""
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
  L "With Material"
  L "     .Reset"
  L "     .Name ""PTFE"""
  L "     .FrqType ""all"""
  L "     .Type ""Normal"""
  L "     .SetMaterialUnit ""GHz"", ""mm"""
  L "     .Epsilon ""2.1"""
  L "     .Mue ""1.0"""
  L "     .TanD ""0.0002"""
  L "     .TanDFreq ""10"""
  L "     .TanDGiven ""True"""
  L "     .TanDModel ""ConstTanD"""
  L "     .Colour ""0.9"", ""0.9"", ""0.9"""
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
  L "     .Zmin ""electric"""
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
  L "     .SetPeriodicBoundaryAnglesDirection ""outward"""
  L "     .UnitCellFitToBoundingBox ""True"""
  L "     .UnitCellDs1 ""15"""
  L "     .UnitCellDs2 ""15"""
  L "     .UnitCellAngle ""90.0"""
  L "End With"
  AddToHistory "boundaries", H
End Sub

Sub Step4
  H = ""
  L "With Brick"
  L "     .Reset"
  L "     .Name ""board"""
  L "     .Component ""cell"""
  L "     .Material ""board"""
  L "     .Xrange ""-7.5"", ""7.5"""
  L "     .Yrange ""-7.5"", ""7.5"""
  L "     .Zrange ""0"", ""1.524"""
  L "     .Create"
  L "End With"
  L "With Cylinder"
  L "     .Reset"
  L "     .Name ""hole"""
  L "     .Component ""cell"""
  L "     .Material ""board"""
  L "     .OuterRadius ""0.3"""
  L "     .InnerRadius ""0"""
  L "     .Axis ""z"""
  L "     .Zrange ""0"", ""1.524"""
  L "     .Xcenter ""1.645294"""
  L "     .Ycenter ""0"""
  L "     .Segments ""0"""
  L "     .Create"
  L "End With"
  L "Solid.Subtract ""cell:board"", ""cell:hole"""
  AddToHistory "board", H
End Sub

Sub Step5
  H = ""
  L "With Brick"
  L "     .Reset"
  L "     .Name ""ground"""
  L "     .Component ""cell"""
  L "     .Material ""Copper (annealed)"""
  L "     .Xrange ""-7.5"", ""7.5"""
  L "     .Yrange ""-7.5"", ""7.5"""
  L "     .Zrange ""-2.01"", ""0"""
  L "     .Create"
  L "End With"
  L "With Cylinder"
  L "     .Reset"
  L "     .Name ""opening"""
  L "     .Component ""cell"""
  L "     .Material ""Copper (annealed)"""
  L "     .OuterRadius ""1.005"""
  L "     .InnerRadius ""0"""
  L "     .Axis ""z"""
  L "     .Zrange ""-2.01"", ""0"""
  L "     .Xcenter ""1.645294"""
  L "     .Ycenter ""0"""
  L "     .Segments ""0"""
  L "     .Create"
  L "End With"
  L "Solid.Subtract ""cell:ground"", ""cell:opening"""
  L "With Cylinder"
  L "     .Reset"
  L "     .Name ""ptfe"""
  L "     .Component ""cell"""
  L "     .Material ""PTFE"""
  L "     .OuterRadius ""1.005"""
  L "     .InnerRadius ""0.3"""
  L "     .Axis ""z"""
  L "     .Zrange ""-2.01"", ""0"""
  L "     .Xcenter ""1.645294"""
  L "     .Ycenter ""0"""
  L "     .Segments ""0"""
  L "     .Create"
  L "End With"
  AddToHistory "ground plane and coax", H
End Sub

Sub Step6
  H = ""
  L "With Brick"
  L "     .Reset"
  L "     .Name ""patch"""
  L "     .Component ""cell"""
  L "     .Material ""Copper (annealed)"""
  L "     .Xrange ""-3.618959"", ""3.618959"""
  L "     .Yrange ""-3.618959"", ""3.618959"""
  L "     .Zrange ""1.524"", ""1.559"""
  L "     .Create"
  L "End With"
  L "With Cylinder"
  L "     .Reset"
  L "     .Name ""pin"""
  L "     .Component ""cell"""
  L "     .Material ""Copper (annealed)"""
  L "     .OuterRadius ""0.3"""
  L "     .InnerRadius ""0"""
  L "     .Axis ""z"""
  L "     .Zrange ""-2.01"", ""1.524"""
  L "     .Xcenter ""1.645294"""
  L "     .Ycenter ""0"""
  L "     .Segments ""0"""
  L "     .Create"
  L "End With"
  AddToHistory "patch and pin", H
End Sub

Sub Step7
  H = ""
  L "With Port"
  L "     .Reset"
  L "     .PortNumber ""1"""
  L "     .Label """""
  L "     .NumberOfModes ""1"""
  L "     .AdjustPolarization ""False"""
  L "     .PolarizationAngle ""0.0"""
  L "     .ReferencePlaneDistance ""0"""
  L "     .TextSize ""50"""
  L "     .Coordinates ""Free"""
  L "     .Orientation ""zmin"""
  L "     .PortOnBound ""False"""
  L "     .ClipPickedPortToBound ""False"""
  L "     .Xrange ""0.6402945"", ""2.650294"""
  L "     .Yrange ""-1.005"", ""1.005"""
  L "     .Zrange ""-2.01"", ""-2.01"""
  L "     .XrangeAdd ""0.0"", ""0.0"""
  L "     .YrangeAdd ""0.0"", ""0.0"""
  L "     .ZrangeAdd ""0.0"", ""0.0"""
  L "     .SingleEnded ""False"""
  L "     .Create"
  L "End With"
  AddToHistory "port", H
End Sub

Sub Step8
  H = ""
  L "With FloquetPort"
  L "     .Reset"
  L "     .SetDialogTheta ""0"""
  L "     .SetDialogPhi ""0"""
  L "     .SetPolarizationIndependentOfScanAnglePhi ""0.0"", ""False"""
  L "     .SetSortCode ""+beta/pw"""
  L "     .SetCustomizedListFlag ""False"""
  L "     .Port ""Zmax"""
  L "     .SetNumberOfModesConsidered ""2"""
  L "     .SetDistanceToReferencePlane ""0.0"""
  L "     .SetUseCircularPolarization ""False"""
  L "End With"
  AddToHistory "wave port above", H
End Sub

Sub Step9
  H = ""
  L "ChangeSolverType ""HF Frequency Domain"""
  AddToHistory "solver", H
End Sub

Sub L(s As String)
  H = H & s & vbLf
End Sub
