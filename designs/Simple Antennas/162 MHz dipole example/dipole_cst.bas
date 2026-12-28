' Dipole antenna, written by simple_antennas_tool.py
' Open a new, empty Microwave Studio project, then open this file in the VBA macro editor and run it.
Option Explicit
Dim H As String

Sub Main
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
  L "     .Frequency ""MHz"""
  L "     .Time ""ns"""
  L "     .TemperatureUnit ""Kelvin"""
  L "     .Voltage ""V"""
  L "     .Current ""A"""
  L "     .Resistance ""Ohm"""
  L "     .Conductance ""S"""
  L "     .Capacitance ""PikoF"""
  L "     .Inductance ""NanoH"""
  L "End With"
  L "Solver.FrequencyRange ""121.5"", ""202.5"""
  AddToHistory "units and frequency", H
End Sub

Sub Step2
  H = ""
  L "With Boundary"
  L "     .Xmin ""expanded open"""
  L "     .Xmax ""expanded open"""
  L "     .Ymin ""expanded open"""
  L "     .Ymax ""expanded open"""
  L "     .Zmin ""expanded open"""
  L "     .Zmax ""expanded open"""
  L "     .Xsymmetry ""none"""
  L "     .Ysymmetry ""none"""
  L "     .Zsymmetry ""none"""
  L "     .ApplyInAllDirections ""False"""
  L "End With"
  AddToHistory "boundaries", H
End Sub

Sub Step3
  H = ""
  L "With Background"
  L "     .ResetBackground"
  L "     .XminSpace ""0.0"""
  L "     .XmaxSpace ""0.0"""
  L "     .YminSpace ""0.0"""
  L "     .YmaxSpace ""0.0"""
  L "     .ZminSpace ""0.0"""
  L "     .ZmaxSpace ""0.0"""
  L "     .ApplyInAllDirections ""False"""
  L "End With"
  L "With Material"
  L "     .Reset"
  L "     .FrqType ""all"""
  L "     .Type ""Normal"""
  L "     .MaterialUnit ""Frequency"", ""Hz"""
  L "     .MaterialUnit ""Geometry"", ""m"""
  L "     .MaterialUnit ""Time"", ""s"""
  L "     .MaterialUnit ""Temperature"", ""Kelvin"""
  L "     .Epsilon ""1.0"""
  L "     .Mue ""1.0"""
  L "     .Sigma ""0.0"""
  L "     .TanD ""0.0"""
  L "     .TanDFreq ""0.0"""
  L "     .TanDGiven ""False"""
  L "     .TanDModel ""ConstSigma"""
  L "     .SigmaM ""0"""
  L "     .TanDM ""0.0"""
  L "     .TanDMFreq ""0.0"""
  L "     .TanDMGiven ""False"""
  L "     .TanDMModel ""ConstSigma"""
  L "     .DispModelEps ""None"""
  L "     .DispModelMue ""None"""
  L "     .Colour ""0.6"", ""0.6"", ""0.6"""
  L "     .ChangeBackgroundMaterial"
  L "End With"
  AddToHistory "background", H
End Sub

Sub Step4
  H = ""
  L "With Material"
  L "     .Reset"
  L "     .Name ""Copper (annealed)"""
  L "     .FrqType ""all"""
  L "     .Type ""Lossy metal"""
  L "     .SetMaterialUnit ""GHz"", ""mm"""
  L "     .Mue ""1.0"""
  L "     .Kappa ""5.8e+007"""
  L "     .Rho ""8930.0"""
  L "     .ThermalType ""Normal"""
  L "     .ThermalConductivity ""401.0"""
  L "     .Colour ""1"", ""1"", ""0"""
  L "     .Wireframe ""False"""
  L "     .Transparency ""0"""
  L "     .Create"
  L "End With"
  AddToHistory "copper", H
End Sub

Sub Step5
  H = ""
  L "With WCS"
  L "     .SetNormal ""0"", ""0"", ""1"""
  L "     .SetOrigin ""0"", ""0"", ""7.5"""
  L "     .SetUVector ""0"", ""1"", ""0"""
  L "     .ActivateWCS ""local"""
  L "End With"
  L "With Cylinder"
  L "     .Reset"
  L "     .Name ""wire"""
  L "     .Component ""upper_half"""
  L "     .Material ""Copper (annealed)"""
  L "     .OuterRadius ""2"""
  L "     .InnerRadius ""0"""
  L "     .Axis ""z"""
  L "     .Zrange ""0"", ""430.7586"""
  L "     .Xcenter ""0"""
  L "     .Ycenter ""0"""
  L "     .Segments ""0"""
  L "     .Create"
  L "End With"
  L "WCS.ActivateWCS ""global"""
  L "With WCS"
  L "     .SetNormal ""0"", ""0"", ""1"""
  L "     .SetOrigin ""0"", ""0"", ""-438.2586"""
  L "     .SetUVector ""0"", ""1"", ""0"""
  L "     .ActivateWCS ""local"""
  L "End With"
  L "With Cylinder"
  L "     .Reset"
  L "     .Name ""wire"""
  L "     .Component ""lower_half"""
  L "     .Material ""Copper (annealed)"""
  L "     .OuterRadius ""2"""
  L "     .InnerRadius ""0"""
  L "     .Axis ""z"""
  L "     .Zrange ""0"", ""430.7586"""
  L "     .Xcenter ""0"""
  L "     .Ycenter ""0"""
  L "     .Segments ""0"""
  L "     .Create"
  L "End With"
  L "WCS.ActivateWCS ""global"""
  AddToHistory "wires", H
End Sub

Sub Step6
  H = ""
  L "With DiscretePort"
  L "     .Reset"
  L "     .PortNumber ""1"""
  L "     .Type ""SParameter"""
  L "     .Label """""
  L "     .Impedance ""50"""
  L "     .VoltagePortImpedance ""0.0"""
  L "     .Voltage ""1.0"""
  L "     .Current ""1.0"""
  L "     .SetP1 ""False"", ""0"", ""0"", ""-7.5"""
  L "     .SetP2 ""False"", ""0"", ""0"", ""7.5"""
  L "     .InvertDirection ""False"""
  L "     .LocalCoordinates ""False"""
  L "     .Monitor ""True"""
  L "     .Radius ""0.0"""
  L "     .Wire """""
  L "     .Position ""end1"""
  L "     .Create"
  L "End With"
  AddToHistory "port", H
End Sub

Sub Step7
  H = ""
  L "With Monitor"
  L "     .Reset"
  L "     .Name ""farfield (f=162)"""
  L "     .Domain ""Frequency"""
  L "     .FieldType ""Farfield"""
  L "     .Frequency ""162"""
  L "     .UseSubvolume ""False"""
  L "     .ExportFarfieldSource ""False"""
  L "     .Create"
  L "End With"
  AddToHistory "far field", H
End Sub

Sub L(s As String)
  H = H & s & vbLf
End Sub
