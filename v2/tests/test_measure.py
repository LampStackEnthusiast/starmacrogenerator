"""Tests for STEP measurement (OpenCascade). Skipped when cadquery-ocp isn't installed.

A synthetic car is built and exported to STEP inside the test, so no CAD file is kept in the repo.
Run from the v2 folder: python -m unittest discover -s tests -v
"""
import contextlib
import copy
import io
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V2))

from fsaecfd.config import load_case, load_case_text  # noqa: E402

try:
    from fsaecfd.measure import step
    from OCP.BRep import BRep_Builder
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeTorus
    from OCP.Interface import Interface_Static
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS_Compound
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    HAVE_OCP = True
except ImportError:
    HAVE_OCP = False

HALF_CAR = json.loads((V2 / "examples" / "half_car.json").read_text(encoding="utf-8"))
RADIUS = 0.2032          # tire: torus major 0.14 + minor 0.0632
WHEELS = {"FrontLeft": (0.65, -0.8), "FrontRight": (-0.65, -0.8),   # (x, y) of each wheel centre
          "RearLeft": (0.65, 0.75), "RearRight": (-0.65, 0.75)}
BOXES = {"Body": ((-0.35, -1.6, 0.05), (0.35, 1.3, 1.1)),           # min and max corners, metres
         "FrontWing": ((-0.7, -1.9, 0.03), (0.7, -1.6, 0.2)),
         "RearWing": ((-0.5, 1.1, 0.9), (0.5, 1.45, 1.25))}


def build_car_step(path, unit="MM", toe_deg=0.0, extra=()):
    """Write a named assembly: boxes for body and wings, and four instances of one 'Wheel' product (torus
    tire + cylinder rim, axle along x) whose instance names are the STAR part names. Model lengths in metres."""
    doc = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    XCAFApp_Application.GetApplication_s().InitDocument(doc)
    XCAFDoc_DocumentTool.SetLengthUnit_s(doc, 1.0)
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    car = tool.NewShape()
    TDataStd_Name.Set_s(car, TCollection_ExtendedString("Car"))

    def add(name, shape, transform=None, product=None):
        label = tool.AddShape(shape, False)
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(product or name))
        component = tool.AddComponent(car, label, TopLoc_Location(transform or gp_Trsf()))
        TDataStd_Name.Set_s(component, TCollection_ExtendedString(name))
        return label

    for name, (lo, hi) in BOXES.items():
        add(name, BRepPrimAPI_MakeBox(gp_Pnt(*lo), gp_Pnt(*hi)).Shape())
    wheel = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(wheel)
    builder.Add(wheel, BRepPrimAPI_MakeTorus(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)), 0.14, 0.0632).Shape())
    builder.Add(wheel, BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(-0.05, 0, 0), gp_Dir(1, 0, 0)), 0.13, 0.1).Shape())
    wheel_label = tool.AddShape(wheel, False)
    TDataStd_Name.Set_s(wheel_label, TCollection_ExtendedString("Wheel"))
    for name, (x, y) in WHEELS.items():
        transform = gp_Trsf()
        transform.SetTranslation(gp_Vec(x, y, RADIUS))
        if toe_deg and name == "FrontRight":
            rotation = gp_Trsf()
            rotation.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.radians(toe_deg))
            transform.Multiply(rotation)
        component = tool.AddComponent(car, wheel_label, TopLoc_Location(transform))
        TDataStd_Name.Set_s(component, TCollection_ExtendedString(name))
    for name, shape in extra:
        add(name, shape)
    tool.UpdateAssemblies()
    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    Interface_Static.SetCVal_s("write.step.unit", unit)
    with step.quiet():
        writer.Transfer(doc, STEPControl_AsIs)
        writer.Write(str(path))


def case_with(edit=None):
    data = copy.deepcopy(HALF_CAR)
    if edit:
        edit(data)
    return load_case_text(json.dumps(data), source="test.json")


@unittest.skipUnless(HAVE_OCP, "OpenCascade (cadquery-ocp) not installed")
class Measure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.step = Path(cls.tmp.name) / "car.step"
        build_car_step(cls.step)
        cls.parts, cls.skipped = step.measure_case(case_with(), cls.step)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def assertVec(self, actual, expected, places=6):
        for a, e in zip(actual, expected):
            self.assertAlmostEqual(a, e, places=places)

    def test_box_bounds_exact(self):
        for part_id, name in (("body", "Body"), ("front_wing", "FrontWing"), ("rear_wing", "RearWing")):
            lo, hi = BOXES[name]
            self.assertVec(self.parts[part_id]["bounds_m"][0], lo)
            self.assertVec(self.parts[part_id]["bounds_m"][1], hi)

    def test_wheel_bounds_from_instances(self):
        for part_id, name in (("wheel_fl", "FrontLeft"), ("wheel_rr", "RearRight")):
            x, y = WHEELS[name]
            lo, hi = self.parts[part_id]["bounds_m"]
            self.assertVec(lo, (x - 0.0632, y - RADIUS, 0.0))
            self.assertVec(hi, (x + 0.0632, y + RADIUS, 2 * RADIUS))

    def test_wheel_axles(self):
        for part_id, name in (("wheel_fl", "FrontLeft"), ("wheel_fr", "FrontRight"),
                              ("wheel_rl", "RearLeft"), ("wheel_rr", "RearRight")):
            x, y = WHEELS[name]
            axle = self.parts[part_id]["axle"]
            self.assertVec(axle["direction"], (1.0, 0.0, 0.0), places=9)
            self.assertVec(axle["origin_m"], (x, y, RADIUS), places=5)
            self.assertAlmostEqual(axle["radius_m"], RADIUS, delta=2e-4)   # mesh accuracy
            self.assertLessEqual(axle["radius_m"], RADIUS + 1e-6)

    def test_bodies_have_no_axle(self):
        self.assertNotIn("axle", self.parts["body"])

    def test_optional_parts_missing_are_skipped(self):
        self.assertEqual(sorted(self.skipped), ["headrest", "intake"])
        self.assertNotIn("headrest", self.parts)

    def test_units_do_not_matter(self):
        for unit in ("M", "INCH"):
            with self.subTest(unit):
                other = Path(self.tmp.name) / f"car_{unit}.step"
                build_car_step(other, unit=unit)
                parts, _ = step.measure_case(case_with(), other)
                for part_id in ("body", "wheel_fl"):
                    for a, b in zip(parts[part_id]["bounds_m"], self.parts[part_id]["bounds_m"]):
                        self.assertVec(a, b, places=6)

    def test_toed_wheel_direction(self):
        other = Path(self.tmp.name) / "toe.step"
        build_car_step(other, toe_deg=3.0)
        axle = step.measure_case(case_with(), other)[0]["wheel_fr"]["axle"]
        self.assertVec(axle["direction"], (math.cos(math.radians(3)), math.sin(math.radians(3)), 0.0), places=7)

    def test_missing_required_part_lists_names(self):
        def rename(d):
            d["geometry"]["parts"][0]["star_name"] = "Chassis"
        with self.assertRaises(step.MeasureError) as caught:
            step.measure_case(case_with(rename), self.step)
        text = str(caught.exception)
        self.assertIn('Required part "Chassis" (body) is not in the STEP file.', text)
        self.assertIn("Component names in the STEP file: Body, Car, FrontLeft", text)

    def test_ambiguous_name(self):
        def rename(d):
            d["geometry"]["parts"][5]["star_name"] = "Wheel"   # the product all four wheel instances share
        with self.assertRaises(step.MeasureError) as caught:
            step.measure_case(case_with(rename), self.step)
        self.assertIn('"Wheel" names 4 separate components', str(caught.exception))

    def test_wheel_without_round_faces(self):
        def rename(d):
            d["geometry"]["parts"][5]["star_name"] = "Body"   # a box can't have an axle
        with self.assertRaises(step.MeasureError) as caught:
            step.measure_case(case_with(rename), self.step)
        self.assertIn("Body: no cylindrical, toroidal or revolved faces", str(caught.exception))


@unittest.skipUnless(HAVE_OCP, "OpenCascade (cadquery-ocp) not installed")
class MeasureCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.step = self.dir / "car.step"
        build_car_step(self.step)
        self.config = self.dir / "car.json"
        self.config.write_text((V2 / "examples" / "half_car.json").read_text(encoding="utf-8"), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        from fsaecfd.__main__ import main
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = main(["measure", str(self.config), "--step", str(self.step), *args])
        return code, out.getvalue()

    def test_writes_valid_measurements(self):
        code, out = self.run_cli()
        self.assertEqual(code, 0, out)
        case = load_case(self.config)
        measured = case.data["geometry"]["measurements"]
        self.assertEqual(measured["tool"], "fsaecfd-occ")
        self.assertEqual(measured["step_sha256"], step.file_sha256(self.step))
        self.assertEqual(sorted(measured["parts"]), sorted(p.id for p in case.parts if not p.optional))
        self.assertIn("whole car: (-0.7132, -1.9000, 0.0000) to (0.7132, 1.4500, 1.2500)", out)
        self.assertIn("optional parts not in the STEP file (skipped): headrest, intake", out)
        self.assertEqual(case.data["meta"], HALF_CAR["meta"])   # the rest of the config is untouched

    def test_dry_run_changes_nothing(self):
        before = self.config.read_bytes()
        code, out = self.run_cli("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.config.read_bytes(), before)
        self.assertIn("Dry run", out)

    def test_repeatable(self):
        self.run_cli()
        first = json.loads(self.config.read_text(encoding="utf-8"))
        self.run_cli()
        second = json.loads(self.config.read_text(encoding="utf-8"))
        for data in (first, second):
            data["geometry"]["measurements"].pop("measured_at")
        self.assertEqual(first, second)

    def test_refuses_measurement_that_breaks_the_config(self):
        data = json.loads(self.config.read_text(encoding="utf-8"))
        data["ground"]["height"] = {"mode": "absolute", "z_m": 0.05}   # above the tire contact at z = 0
        self.config.write_text(json.dumps(data), encoding="utf-8")
        before = self.config.read_bytes()
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("nothing was written", out)
        self.assertIn("would cut into the car", out)
        self.assertEqual(self.config.read_bytes(), before)

    def test_generated_macro_uses_measurements(self):
        from fsaecfd.generator import generate
        self.run_cli()
        text = generate(load_case(self.config), "Measured")
        self.assertIn("double[][] bounds = {{-0.7132, -1.9, 0.0}, {0.7132, 1.45, 1.25}};", text)
        self.assertNotIn("readRefinementBounds", text)


if __name__ == "__main__":
    unittest.main()
