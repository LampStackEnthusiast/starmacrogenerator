"""Tests for the V2 macro generator. Run from the v2 folder: python -m unittest discover -s tests -v"""
import copy
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V2))

from fsaecfd.config import load_case_text  # noqa: E402
from fsaecfd.generator import UnsupportedFeature, generate  # noqa: E402

HALF_CAR = json.loads((V2 / "examples" / "half_car.json").read_text(encoding="utf-8"))
ISOLATED = json.loads((V2 / "examples" / "isolated_part.json").read_text(encoding="utf-8"))
EXPLICIT_BOX = {"mode": "explicit", "min_m": [-2.6, -4.1, -0.1017], "max_m": [0, 4.4, 1.7]}
EXPLICIT_FLOOR = {"kind": "moving", "height": {"mode": "absolute", "z_m": -0.1017}}
MEASURED = {"tool": "test", "measured_at": "2026-12-03T10:00:00Z", "parts": {
    "body": {"bounds_m": [[-0.65, -1.6, -0.05], [0.0, 1.4, 1.1]]},
    "wheel_fr": {"bounds_m": [[-0.75, -0.9, -0.1017], [-0.55, -0.5, 0.3]]}}}


def variant(edit=None, base=HALF_CAR):
    data = copy.deepcopy(base)
    if edit:
        edit(data)
    return data


def macro(data, name="TestMacro"):
    return generate(load_case_text(json.dumps(data), source="C:/Users/someone/configs/test.json"), name)


def statements(text, fragment):
    """Count real statements containing fragment, not the begin("...") log labels that repeat them."""
    return sum(1 for line in text.splitlines() if fragment in line and not line.strip().startswith("begin("))


def explicit(d):
    d.update(domain=EXPLICIT_BOX, ground=EXPLICIT_FLOOR)


def measured(d):
    d["geometry"]["measurements"] = copy.deepcopy(MEASURED)


def full_car(d):
    d["case"]["symmetry"] = {"kind": "none"}


VARIANTS = {"Playback": None, "Explicit": explicit, "Measured": measured, "FullCar": full_car}


class HalfCar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = macro(HALF_CAR, "HalfCar")

    def assertIn(self, member, container=None, msg=None):
        super().assertIn(member, self.text if container is None else container, msg)

    def test_deterministic(self):
        self.assertEqual(self.text, macro(HALF_CAR, "HalfCar"))

    def test_class_and_header(self):
        self.assertIn("public class HalfCar extends StarMacro {")
        self.assertIn("// Config: test.json (format 1.0, sha256 ")
        self.assertNotIn("someone", self.text)          # no folder names from the config path

    def test_parts_and_optional_flags(self):
        self.assertIn('PART_NAMES = {"Body", "Headrest", "Intake", "FrontWing", "RearWing", '
                      '"FrontLeft", "FrontRight", "RearLeft", "RearRight"}')
        self.assertIn("PART_OPTIONAL = {false, true, true, false, false, false, false, false, false}")

    def test_preflight_runs_before_changes(self):
        order = [self.text.index(f"      {step}();") for step in ("preflight", "measure", "domain", "subtract")]
        self.assertEqual(order, sorted(order))
        self.assertIn('failIfAny(problems, "Preflight found problems; nothing in the simulation was changed:")')

    def test_domain_layout_matches_v1(self):
        self.assertIn("lo = new double[] {bounds[0][0] - 2.0, bounds[0][1] - 2.0, bounds[0][2]};")
        self.assertIn("hi = new double[] {0.0, bounds[1][1] + 5.0, bounds[1][2] + 2.0};")
        self.assertIn("readRefinementBounds(sim, car)")

    def test_faces_match_v1(self):
        for face, getter in (("Inlet", "getMinYFace"), ("Outlet", "getMaxYFace"),
                             ("Symmetry", "getMaxXFace"), ("Floor", "getMinZFace")):
            self.assertIn(f'new IntVector(new int[] {{block.{getter}()}}), "{face}");')
        self.assertIn('remaining.setPresentationName("Walls");')

    def test_mesh_matches_v1(self):
        self.assertIn('"star.resurfacer.ResurfacerAutoMesher", "star.dualmesher.DualAutoMesher", '
                      '"star.solidmesher.ThinAutoMesher", "star.prismmesher.PrismAutoMesher"')
        self.assertIn("get(BaseSize.class).setValueAndUnits(0.35, m);")
        self.assertIn("get(PartsTargetSurfaceSize.class).getRelativeSizeScalar().setValueAndUnits(100.0, one);")
        self.assertIn("get(PartsMinimumSurfaceSize.class).getRelativeSizeScalar().setValueAndUnits(10.0, one);")
        self.assertIn("getNumPointsAroundCircleQuantity().setValueAndUnits(72, one);")
        self.assertIn("getNumLayersValue().getQuantity().setValue(12);")
        self.assertIn("getStretchingQuantity().setValueAndUnits(1.2, one);")
        self.assertIn("getAbsoluteSizeValue()).setValueAndUnits(0.008, m);")

    def test_car_surface_control_with_wake(self):
        self.assertIn('control.setPresentationName("CFD_car");')
        self.assertIn("List<PartSurface> surfaces = surfacesOf(PART_NAMES);")
        self.assertIn("getRelativeSizeScalar().setValueAndUnits(2.0, one);")
        self.assertIn("getRelativeSizeScalar().setValueAndUnits(1.0, one);")
        self.assertIn("setPartsWakeRefinementOption(true);")
        self.assertIn("getDistance().setValueAndUnits(3.0, m);")
        self.assertIn("getDirection().setComponentsAndUnits(FLOW[0], FLOW[1], FLOW[2], one);")
        self.assertIn("getSpreadAngle().setValueAndUnits(2.0, deg);")
        self.assertIn("FLOW = {0.0, 1.0, 0.0};")
        self.assertEqual(statements(self.text, "createSurfaceControl()"), 1)

    def test_physics_matches_v1(self):
        for model in ("ThreeDimensionalModel", "SteadyModel", "SingleComponentGasModel", "CoupledFlowModel",
                      "ConstantDensityModel", "TurbulentModel", "RansTurbulenceModel", "KOmegaTurbulence",
                      "SstKwTurbModel", "KwAllYplusWallTreatment"):
            self.assertIn(f"air.enable({model}.class);")
        self.assertNotIn("SegregatedFlowModel", self.text)
        self.assertIn("import star.coupledflow.*;")
        self.assertIn("SPEED = 13.4112;")
        self.assertIn("setComponents(FLOW[0] * SPEED, FLOW[1] * SPEED, FLOW[2] * SPEED);")

    def test_boundaries_match_v1(self):
        self.assertIn('requireBoundary(region, "CFD_Domain.Symmetry").setBoundaryType(')
        self.assertIn('requireBoundary(region, "CFD_Domain.Walls").getConditions().get(WallShearStressOption.class)'
                      '.setSelected(WallShearStressOption.Type.SLIP);')
        self.assertIn("floor.getConditions().get(WallSlidingOption.class).setSelected(WallSlidingOption.Type.VECTOR);")
        self.assertIn("getQuantity().setValueAndUnits(0.0, pa);")   # outlet working pressure

    def test_reports_match_v1(self):
        self.assertIn('created.add(force("CFD_drag_half", 0.0, 1.0, 0.0, boundariesOf(PART_NAMES)));')
        self.assertIn('created.add(force("CFD_downforce_half", 0.0, 0.0, -1.0, boundariesOf(PART_NAMES)));')
        self.assertIn('PlotCreationInfo.CreatePlotChoice.SINGLE_PLOT, "CFD_Forces")')

    def test_never_solves_and_mesh_optional(self):
        self.assertIn("Mesh not generated")
        self.assertNotIn("mesh.execute();", self.text)
        meshed = macro(variant(lambda d: d["execution"].update(generate_mesh=True)))
        self.assertIn("mesh.execute();", meshed)

    def test_tracing(self):
        self.assertIn('begin("block.rebuildSimpleShapePart();");')
        self.assertEqual(self.text.count("begin(\""), self.text.count("done();"))  # every START has a DONE


class Variants(unittest.TestCase):
    def test_explicit_domain_skips_measurement(self):
        text = macro(variant(explicit))
        self.assertIn("lo = new double[] {-2.6, -4.1, -0.1017};", text)
        self.assertIn("hi = new double[] {0.0, 4.4, 1.7};", text)
        self.assertNotIn("readRefinementBounds", text)
        self.assertNotIn("createBoundedShapeOperation", text)

    def test_config_measurements_used(self):
        text = macro(variant(measured))
        self.assertIn("double[][] bounds = {{-0.75, -1.6, -0.1017}, {0.0, 1.4, 1.1}};", text)
        self.assertNotIn("readRefinementBounds", text)

    def test_parts_cut_away_by_symmetry_are_allowed(self):
        # Half car: the left wheels lie wholly on the removed side and vanish in the subtraction (as in V1).
        half = macro(HALF_CAR)
        self.assertIn("lies entirely on the side removed by the symmetry plane; it is left out.", half)
        self.assertIn('if (carSurfaceCount == 0) problems.add("No car surfaces remain', half)
        self.assertNotIn('problems.add("No surfaces of "', half)
        # Full car: every part must survive.
        self.assertIn('problems.add("No surfaces of "', macro(variant(full_car)))

    def test_full_car_without_symmetry(self):
        text = macro(variant(full_car))
        self.assertNotIn('"Symmetry"', text)
        self.assertIn("lo = new double[] {bounds[0][0] - 2.0,", text)
        self.assertIn("hi = new double[] {bounds[1][0] + 2.0,", text)
        self.assertNotIn("Multiply by 2", text)

    def test_wake_without_matching_control_gets_its_own(self):
        text = macro(variant(lambda d: d["mesh"]["refinements"][0].update(parts=["rear_wing"])))
        self.assertEqual(statements(text, "createSurfaceControl()"), 2)
        self.assertIn('control.setPresentationName("CFD_car_wake");', text)
        self.assertIn('surfacesOf("RearWing")', text)

    def test_segregated_solver(self):
        text = macro(variant(lambda d: d["physics"].update(solver={"kind": "segregated"})))
        self.assertIn("air.enable(SegregatedFlowModel.class);", text)
        self.assertIn("import star.segregatedflow.*;", text)
        self.assertNotIn("coupledflow", text)

    def test_unsupported_features_rejected(self):
        cases = {
            "isolated_part": variant(base=ISOLATED),
            "motion": variant(lambda d: d["geometry"]["parts"][6].update(motion={"kind": "rotating_wall",
                                                                                "radius_m": 0.203})),
            "outputs.scenes": variant(lambda d: d["outputs"]["scenes"].append(
                {"kind": "velocity_lic_section", "id": "lic", "position_frac": 0.9})),
            "refinements kind 'box'": variant(lambda d: d["mesh"]["refinements"].append(
                {"kind": "box", "id": "nose", "min_m": [-1, -2, 0], "max_m": [0, -1, 1], "cell_frac": 0.1})),
        }
        for expected, data in cases.items():
            with self.subTest(expected), self.assertRaises(UnsupportedFeature) as caught:
                macro(data)
            self.assertIn(expected, str(caught.exception))

    def test_class_name_rules(self):
        self.assertIn("class Good_Name1 ", macro(HALF_CAR, "Good_Name1.java"))
        for bad in ("1bad", "has space", "class", "CON", "../x"):
            with self.subTest(bad), self.assertRaises(ValueError):
                macro(HALF_CAR, bad)

    def test_cli_generate(self):
        from fsaecfd.__main__ import main
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "CliMacro.java"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["generate", str(V2 / "examples" / "half_car.json"), "-o", str(out)]), 0)
            self.assertIn("public class CliMacro extends StarMacro", out.read_text(encoding="utf-8"))
            with redirect_stdout(io.StringIO()) as printed:
                self.assertEqual(main(["generate", str(V2 / "examples" / "isolated_part.json"),
                                       "-o", str(Path(tmp) / "X.java")]), 1)
            self.assertIn("cannot build", printed.getvalue())


class CompileAgainstStar(unittest.TestCase):
    """Compiles every supported variant against the local STAR jars. Skipped without STAR + Java 25."""

    def test_variants_compile(self):
        spec = importlib.util.spec_from_file_location("star_api", V2 / "tools" / "star_api.py")
        star_api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(star_api)
        try:
            with redirect_stdout(io.StringIO()), _quiet_stderr():
                star = star_api.find_star(None)
                star_api.find_javac(None, star_api.required_java(star_api.star_jars(star)))
        except SystemExit:
            self.skipTest("no STAR-CCM+ install or suitable JDK found")
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for name, edit in VARIANTS.items():
                path = Path(tmp) / f"Variant{name}.java"
                path.write_text(macro(variant(edit), path.stem), encoding="utf-8")
                files.append(str(path))
            files.append(str(V2 / "tools" / "DumpSetup.java"))
            with redirect_stdout(io.StringIO()) as printed:
                code = star_api.compile_macros(star, None, files, 50)
            self.assertEqual(code, 0, printed.getvalue())


class _quiet_stderr:
    def __enter__(self):
        self.saved, sys.stderr = sys.stderr, io.StringIO()

    def __exit__(self, *exc):
        sys.stderr = self.saved


if __name__ == "__main__":
    unittest.main()
