"""Tests for the V2 config reader. Run from the v2 folder: python -m unittest discover -s tests -v"""
import copy
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

V2 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V2))

from fsaecfd import config  # noqa: E402
from fsaecfd.config import ConfigError, load_case, load_case_text  # noqa: E402

EXAMPLES = sorted((V2 / "examples").glob("*.json"))


def example(name):
    return json.loads((V2 / "examples" / name).read_text(encoding="utf-8"))


HALF_CAR = example("half_car.json")
ISOLATED = example("isolated_part.json")


class ReaderTest(unittest.TestCase):
    def load(self, data):
        return load_case_text(json.dumps(data))

    def problems(self, data, base=None):
        with self.assertRaises(ConfigError) as caught:
            load_case_text(data if isinstance(data, str) else json.dumps(data))
        return caught.exception.messages

    def assertProblem(self, data, *fragments):
        messages = self.problems(data)
        for fragment in fragments:
            self.assertTrue(any(fragment in m for m in messages), f"{fragment!r} not in {messages}")

    def variant(self, edit, base=HALF_CAR):
        data = copy.deepcopy(base)
        edit(data)
        return data


class Examples(ReaderTest):
    def test_examples_load(self):
        names = {p.name for p in EXAMPLES}  # extra local configs in examples/ are fine
        self.assertLessEqual({"half_car.json", "half_car_rotating_wheels.json", "isolated_part.json"}, names)
        for path in EXAMPLES:
            with self.subTest(path=path.name):
                case = load_case(path)
                self.assertEqual(len(case.sha256), 64)

    def test_case_helpers(self):
        case = load_case(V2 / "examples" / "half_car.json")
        self.assertEqual(case.kind, "car")
        self.assertEqual(case.part("front_wing").star_name, "FrontWing")
        self.assertEqual(len(case.resolve_parts("*")), 9)
        self.assertTrue(case.part("headrest").optional)
        self.assertEqual([p.id for p in case.resolve_parts(["body", "rear_wing"])], ["body", "rear_wing"])
        self.assertEqual(case.direction("flow"), (0.0, 1.0, 0.0))
        self.assertEqual(case.direction("-up"), (0.0, 0.0, -1.0))
        self.assertEqual(case.direction([0, 3, 4]), (0.0, 0.6, 0.8))
        self.assertEqual(case.part("wheel_fr").motion["kind"], "none")

    def test_data_is_read_only(self):
        case = load_case(V2 / "examples" / "half_car.json")
        with self.assertRaises(TypeError):
            case.data["flow"]["speed_m_s"] = 1
        self.assertIsInstance(case.data["geometry"]["parts"], tuple)

    def test_byte_order_mark_is_accepted(self):
        # Windows tools often save UTF-8 with a byte-order mark.
        path = Path(self.id().replace(".", "_") + ".json")
        try:
            path.write_text("﻿" + json.dumps(HALF_CAR), encoding="utf-8")
            self.assertEqual(load_case(path).kind, "car")
        finally:
            path.unlink(missing_ok=True)


class Parsing(ReaderTest):
    def test_invalid_json_reports_line(self):
        self.assertProblem('{\n "format_version": "1.0",\n}', "line 2, column 25", "trailing comma")

    def test_top_level_must_be_object(self):
        self.assertProblem("[]", "must be a JSON object")


class Versions(ReaderTest):
    def test_missing_version(self):
        self.assertProblem(self.variant(lambda d: d.pop("format_version")), "format_version")

    def test_newer_minor_refused(self):
        self.assertProblem(self.variant(lambda d: d.update(format_version="1.1")), "newer than this reader")

    def test_newer_major_refused(self):
        self.assertProblem(self.variant(lambda d: d.update(format_version="2.0")), "newer than this reader")

    def test_migration_runs(self):
        old = self.variant(lambda d: (d.update(format_version="1.0"), d["flow"].update(speed_m_s=99)))

        def to_v2(data):
            data["flow"]["speed_m_s"] = 1
            return data

        with mock.patch.object(config, "CURRENT_VERSION", (2, 0)), \
                mock.patch.dict(config.MIGRATIONS, {1: to_v2}), \
                mock.patch.object(config, "schema_errors", lambda data: []):
            case = self.load(old)
        self.assertEqual(case.data["flow"]["speed_m_s"], 1)
        self.assertEqual(case.data["format_version"], "2.0")

    def test_missing_migration_reported(self):
        with mock.patch.object(config, "CURRENT_VERSION", (2, 0)):
            self.assertProblem(HALF_CAR, "no migration from 1.x")


class Schema(ReaderTest):
    def test_unknown_key_with_suggestion(self):
        self.assertProblem(self.variant(lambda d: d["flow"].update(sped_m_s=1)),
                           "flow: unknown key 'sped_m_s' (did you mean 'speed_m_s'?)")

    def test_unknown_kind_lists_choices(self):
        self.assertProblem(self.variant(lambda d: d["ground"].update(kind="rolling")),
                           'ground.kind: unknown kind "rolling"; expected one of: none, moving')

    def test_known_kind_reports_only_its_problems(self):
        messages = self.problems(self.variant(lambda d: d["mesh"]["base_size"].update(size_m=-1)))
        self.assertEqual(messages, ["mesh.base_size.size_m: must be greater than 0, got -1"])

    def test_wrong_type(self):
        self.assertProblem(self.variant(lambda d: d["mesh"]["prism"].update(layers=2.5)),
                           "mesh.prism.layers: must be a whole number")

    def test_bad_id(self):
        self.assertProblem(self.variant(lambda d: d["geometry"]["parts"][0].update(id="Body")), "not a valid id")
        self.assertProblem(self.variant(lambda d: d["geometry"]["parts"][0].update(id="x_body")), "not a valid id")

    def test_bad_direction(self):
        self.assertProblem(self.variant(lambda d: d["outputs"]["reports"][0].update(direction="sideways")),
                           "a 3-number vector")

    def test_frame_is_fixed(self):
        self.assertProblem(self.variant(lambda d: d["case"]["frame"].update(flow="-x")), 'must be "+y"')

    def test_several_problems_at_once(self):
        def edit(d):
            d["flow"]["sped_m_s"] = 1
            d["ground"]["kind"] = "rolling"
            d["mesh"]["base_size"]["size_m"] = -1
        self.assertEqual(len(self.problems(self.variant(edit))), 3)

    def test_extension_keys_accepted_and_stripped(self):
        def edit(d):
            d["x_note"] = "hi"
            d["mesh"]["prism"]["x_try"] = 3
            d["geometry"]["parts"][0]["x_comment"] = "carbon"
        case = self.load(self.variant(edit))
        self.assertNotIn("x_note", case.data)
        self.assertNotIn("x_try", case.data["mesh"]["prism"])
        self.assertNotIn("x_comment", case.data["geometry"]["parts"][0])

    def test_defaults_filled(self):
        def edit(d):
            del d["geometry"]["parts"][1]["optional"]          # headrest
            del d["geometry"]["parts"][5]["motion"]            # wheel_fl
            del d["mesh"]["refinements"]
            del d["outputs"]["scenes"]
        case = self.load(self.variant(edit))
        self.assertFalse(case.part("headrest").optional)
        self.assertEqual(case.part("wheel_fl").motion["kind"], "none")
        self.assertEqual(case.data["mesh"]["refinements"], ())
        self.assertEqual(case.data["outputs"]["scenes"], ())


class CrossChecks(ReaderTest):
    def test_full_car_without_symmetry_is_valid(self):
        self.load(self.variant(lambda d: d["case"].update(symmetry={"kind": "none"})))

    def test_duplicate_part_id(self):
        self.assertProblem(self.variant(lambda d: d["geometry"]["parts"][1].update(id="body")),
                           "geometry.parts[1].id: duplicate part id 'body'")

    def test_duplicate_output_id(self):
        self.assertProblem(self.variant(lambda d: d["outputs"]["reports"][1].update(id="car_wake")), "duplicate id")

    def test_unknown_part_reference(self):
        self.assertProblem(self.variant(lambda d: d["mesh"]["refinements"][0].update(parts=["frnt_wing"])),
                           "mesh.refinements[0].parts[0]: unknown part id 'frnt_wing' (did you mean 'front_wing'?)")

    def test_symmetry_only_for_car(self):
        self.assertProblem(self.variant(lambda d: d["case"].update(
            symmetry={"kind": "plane", "axis": "x", "coordinate_m": 0, "keep": "negative"}), ISOLATED),
            "only allowed for case kind 'car'")

    def test_isolated_part_needs_one_part(self):
        self.assertProblem(self.variant(lambda d: d["geometry"]["parts"].append(
            {"id": "other", "star_name": "Other", "role": "aero"}), ISOLATED), "exactly one part")

    def test_motion_only_on_wheels(self):
        self.assertProblem(self.variant(lambda d: d["geometry"]["parts"][0].update(
            motion={"kind": "rotating_wall", "radius_m": 0.2})), "only parts with role 'wheel'")

    def test_minimum_not_above_target(self):
        self.assertProblem(self.variant(lambda d: d["mesh"]["surface"].update(target_frac=0.2, minimum_frac=0.5)),
                           "minimum_frac must not exceed target_frac")
        self.assertProblem(self.variant(lambda d: d["mesh"].update(surface_controls=[
            {"id": "wings", "parts": ["front_wing"], "target_frac": 0.01, "minimum_frac": 0.02}])),
            "surface_controls[0]: minimum_frac")

    def test_bottom_padding_rules(self):
        self.assertProblem(self.variant(lambda d: d["domain"]["padding_ref_lengths"].pop("bottom"), ISOLATED),
                           "'bottom' is required")
        self.assertProblem(self.variant(lambda d: d["domain"]["padding_m"].update(bottom=1)), "bottom: not allowed")

    def test_explicit_domain(self):
        box = {"mode": "explicit", "min_m": [-2.6, -4.1, -0.1], "max_m": [0, 4.4, 1.7]}
        floor = {"kind": "moving", "height": {"mode": "absolute", "z_m": -0.1}}

        def explicit(**domain):
            return self.variant(lambda d: d.update(domain={**box, **domain}, ground=floor))

        self.load(explicit())
        self.assertProblem(explicit(max_m=[0.5, 4.4, 1.7]), "symmetry plane")
        self.assertProblem(explicit(min_m=[-2.6, 5, -0.1]), "min_m[1] must be less than max_m[1]")

    def test_explicit_domain_floor_must_be_its_bottom(self):
        box = {"mode": "explicit", "min_m": [-2.6, -4.1, -0.1], "max_m": [0, 4.4, 1.7]}
        self.assertProblem(self.variant(lambda d: d.update(domain=box)), "floor is the domain's bottom face")
        self.assertProblem(self.variant(lambda d: d.update(
            domain=box, ground={"kind": "moving", "height": {"mode": "absolute", "z_m": -0.3}})),
            "floor is the domain's bottom face")

    def test_box_refinement_bounds(self):
        self.assertProblem(self.variant(lambda d: d["mesh"]["refinements"].append(
            {"kind": "box", "id": "nose", "min_m": [0, 0, 0], "max_m": [1, 0, 1], "cell_frac": 0.1})),
            "mesh.refinements[1]: min_m[1]")

    def test_zero_report_vector(self):
        self.assertProblem(self.variant(lambda d: d["outputs"]["reports"][0].update(direction=[0, 0, 0])),
                           "zero-length vector")

    def test_lic_section_needs_car_with_wheels(self):
        self.assertProblem(self.variant(lambda d: d["outputs"]["scenes"].append(
            {"kind": "velocity_lic_section", "id": "lic", "position_frac": 0.5}), ISOLATED),
            "velocity_lic_section needs a car")

    def test_measurements(self):
        measured = {"tool": "test", "measured_at": "2026-12-02T10:00:00Z", "parts": {
            "body": {"bounds_m": [[-0.7, -1.5, -0.1], [0.0, 1.5, 1.2]]},
            "wheel_fr": {"bounds_m": [[-0.8, -1.0, -0.1], [-0.6, -0.6, 0.3]],
                         "axle": {"origin_m": [-0.7, -0.8, 0.1], "direction": [1, 0, 0]}}}}
        box = {"mode": "explicit", "min_m": [-2.6, -4.1, -0.1], "max_m": [0, 4.4, 1.7]}

        def with_measurements(**changes):
            def edit(d):
                d["geometry"]["measurements"] = copy.deepcopy(measured)
                for key, value in changes.items():
                    d[key] = value
            return self.variant(edit)

        floor = {"kind": "moving", "height": {"mode": "absolute", "z_m": -0.1}}
        self.load(with_measurements(domain=box, ground=floor))      # floor exactly at the tire contact is fine
        self.assertProblem(with_measurements(domain={**box, "max_m": [0, 1.0, 1.7]}, ground=floor),
                           "does not contain the measured geometry on y")
        self.assertProblem(with_measurements(ground={"kind": "moving", "height": {"mode": "absolute", "z_m": 0}}),
                           "would cut into the car")
        bad = with_measurements()
        bad["geometry"]["measurements"]["parts"]["wheel_xx"] = {"bounds_m": [[0, 0, 0], [1, 1, 1]]}
        bad["geometry"]["measurements"]["parts"]["wheel_fr"]["axle"]["direction"] = [0, 0, 0]
        self.assertProblem(bad, "wheel_xx: not a declared part id", "axle.direction: zero-length vector")


if __name__ == "__main__":
    unittest.main()
