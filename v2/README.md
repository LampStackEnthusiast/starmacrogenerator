# V2 case configuration format (draft, format 1.0)

V2 separates *what the simulation should be* (a JSON config file) from *how a macro is produced* (the
generator) and *how people edit it* (any UI). The UI can change freely; as long as it writes a valid config,
macros don't break.

- Schema: [`schema/cfd-config.schema.json`](schema/cfd-config.schema.json) (JSON Schema draft 2020-12)
- Examples: [`examples/`](examples/)
  - `half_car.json`: V1 full-car defaults (wheels static, no section view)
  - `half_car_rotating_wheels.json`: same, with spinning wheels and the LIC section
  - `isolated_part.json`: V1 free-stream defaults, moved into the car frame

V1 (`free-stream/`, `full-car/`) is frozen and does not read these files.

## Design rules

1. **SI units, unit in the key name.** `_m`, `_m_s`, `_pa`, `_deg`, and `_frac` for fractions (0–1, never
   percent). Keys without a suffix are dimensionless (`viscosity_ratio`, `layers`, `stretching`).
   Mesh `_frac` sizes are fractions of the base size.
2. **One frame for everything: the car-assembly frame.** Flow +Y, up +Z, car centreline at X = 0. Isolated
   parts use it too, so import parts in car-assembly coordinates. The frame is written in every file
   (`case.frame`) but is fixed by the schema.
3. **ids vs STAR names.** Every part has a lowercase `id` used for all references (`parts: ["front_wing"]`) and a
   `star_name` that is the exact STAR Parts-tree string. That's the only place it appears, so renaming a CAD
   part is a one-field change. `"*"` means every part (optional parts only when present).
4. **Measurements are separate from intent.** `geometry.measurements` is written by tools (later the STEP
   measurer) with provenance (`tool`, `step_sha256`, `measured_at`) so stale data can be detected. `null` means
   the macro measures at playback, as V1 does (needs the GUI).
5. **Outputs are named in the config**, so post-processing (plots) reads the same file to find reports.

## Designed to grow

- **Tagged objects (`kind`/`mode`) instead of booleans** for anything that may gain variants: `symmetry`,
  `ground`, `domain`, wheel `motion`, mesh `volume`, refinements, reports, scenes, exports, `solve`.
  A new feature is a new `kind`; existing files stay valid. Examples:
  - full car without symmetry: `"symmetry": { "kind": "none" }` (already valid)
  - other wheel models later: `"motion": { "kind": "mrf" }` or `"sliding_mesh"`
- **Lists of id'd objects instead of fixed keys** (parts, refinements, reports, scenes), so adding an
  item never changes the structure.
- **`format_version` is `"major.minor"`.** Minor bumps are additive only (new optional fields with defaults,
  new `kind` variants): older files load unchanged. Major bumps are breaking and get one migration function.
- **Strict, with an escape hatch.** Unknown keys are errors (typos are caught). Keys starting with `x_` are
  allowed anywhere and ignored; use them for notes or experiments before they become real fields.
- **The reader does the compatibility work** (to be built with the V2 generator):
  1. parse the file
  2. check the version (newer than supported: refuse with a clear message)
  3. run migrations up to the current version
  4. fill defaults
  5. validate strictly against the schema
  6. run the cross-reference checks below

  The generator only ever sees a current-version, fully defaulted config.

## Sections

| Section | Contents |
|---|---|
| `meta` | `name`, `star_version`; optional `description`, `author` |
| `case` | `kind` (`car` \| `isolated_part`), fixed `frame`, `symmetry` (`none` \| `plane`) |
| `geometry` | `source` (`imported_sim` \| `step_file`), `parts[]` (`id`, `star_name`, `role`, `optional`, `motion`), `measurements` |
| `flow` | `speed_m_s`, `turbulence_intensity_frac`, `viscosity_ratio` |
| `physics` | `turbulence_model` (`sst_k_omega`), `density` (`constant`), `solver` (`coupled` \| `segregated`), reference / initial / outlet pressures (initial and outlet are gauge) |
| `domain` | `padding_m` \| `padding_ref_lengths` (with `reference_length`) \| `explicit` box. Upstream = −Y, downstream = +Y |
| `ground` | `none` \| `moving` with `height`: `lowest_point`, `absolute` `z_m`, or `ride_height` `ride_height_m` |
| `mesh` | `base_size` (`absolute` \| `reference_fraction`), default `surface` sizes, `surface_controls[]`, `volume` (`trimmed` \| `polyhedral`), `prism`, `refinements[]` (`wake`, `part_bounds`, `box`) |
| `outputs` | `reports[]` (`force` with `direction` and `parts`), `scenes[]`, `exports[]` |
| `execution` | `generate_mesh`, `solve` (`none` \| `steady` with `max_iterations`) |

`direction` accepts `flow`, `-flow`, `up`, `-up`, `±x/±y/±z`, or a 3-vector.

## Checks the schema can't express (for the V2 reader)

- Part ids, report ids, scene ids and refinement ids are unique; every `parts` reference resolves.
- `symmetry.kind: "plane"` only with `case.kind: "car"`. `isolated_part` has exactly one part.
- `motion` other than `none` only on `role: "wheel"` parts.
- `mesh.surface.minimum_frac <= target_frac` (same inside each surface control).
- `domain.padding_*.bottom` is required when `ground.kind` is `none` and not allowed otherwise.
- An `explicit` domain with a symmetry plane has `max_m[0] == 0`, and must contain measured bounds when they exist.
- With an `explicit` domain and a moving ground, the floor is the domain's bottom face: `ground.height` must be
  `{"mode": "absolute", "z_m": <min_m[2]>}`.
- A moving ground with `height.mode: "absolute"` must not be above the measured lowest point (equal is fine:
  that's the tire contact).
- Every `measurements.parts` key is a declared part id; `axle.direction` is non-zero.

## V1 to V2 mapping notes

- Speeds and lengths are stored in SI; V1 unit selectors and `mesh_scale` / `speed_scale` multipliers are UI
  conveniences and are folded into the stored value (e.g. 30 mph becomes `13.4112`; 500 mm × 1 becomes `0.5`).
- V1 percentages become fractions (target 2 % becomes `0.02`, max cell 10000 % becomes `100`).
- V1 free-stream flowed −X; V2 isolated parts flow +Y. V1 "X length" reference becomes `streamwise_length` (Y).
  V1 `vertical` padding becomes `top` and, without a floor, `bottom`.
- V1 free-stream rolling floor with a ride height becomes `ground.moving` + `height.ride_height`.
- V1 half-car auto floor becomes `height.lowest_point`; a floor override becomes `height.absolute`;
  manual domain mode becomes `domain.explicit`.
- V1 half-car force reports were drag (+Y) and downforce (−Z) over all car boundaries: `parts: "*"`.
- V1 half-car doesn't set reference pressure or turbulence values, so the example uses STAR defaults
  (101325 Pa, 1 %, ratio 10). V2 always sets them explicitly from the config.
- V1 half car: domain faces keep default surface sizes (100 % / 10 % of base) and the car gets a surface
  control (2 % / 1 %) with the wake refinement on it. In V2 that is `mesh.surface` plus a `car` surface control.
- V1 half car used the coupled solver; V1 free-stream used segregated (`physics.solver`).
- V1 rotates only the wheels left after the symmetry cut (`FrontRight`, `RearRight`); the rotating example
  does the same.

## Generating a macro (`fsaecfd/generator/`)

From the `v2` folder:

```sh
python -m fsaecfd generate examples/half_car.json -o HalfCarV2.java --compile
```

The output file name becomes the Java class name. `--compile` checks the macro against your STAR install
(see the STAR API helper below). Play it on a saved simulation that holds the imported CAD and no regions.

**What this version builds:** car cases with static wheels, with a symmetry plane (half car) or without
(full car; not yet tested in STAR). Isolated parts, rotating wheels, scenes, exports, box/part-bounds
refinements, trimmed meshes, STEP import and solving are refused with a message saying so.

**How a macro is laid out.** One Java method per step, run in order: `preflight` → `measure` → `domain` →
`subtract` → `mesh` → `physics` → `boundaries` → `reports` → `finish`.
- `preflight` checks everything before changing anything: no regions, no earlier `CFD_` objects, every
  required part present as a CAD part with surfaces, the units the macro uses. All problems are listed at once.
- `measure` uses the explicit domain if given, else `geometry.measurements`, else measures the car at playback
  (V1's scene-render method, which needs a graphical STAR session).
- Every STAR call is logged as `[CFD +time] START …` / `DONE …`; a log ending on START names the call that
  failed. A failure also names the step.
- Generated objects are named `CFD_…`; reports are `CFD_<report id>`.

**Generator rules (V1 behaviour, not configurable yet):** far-field walls are slip walls; surface curvature
uses 72 points around a circle (deviation off on controlled surfaces); all-y+ wall treatment; force reports
use 0 Pa reference pressure; a wake refinement goes on the surface control covering exactly the same parts,
or gets its own control.

**Where the code is:** `generator/steps/*.py` (one module per step), `generator/java/*.java` (runtime and
measurement helpers copied into each macro), `generator/star_names.py` (every STAR built-in name in one place).

## Measuring the car from STEP (`fsaecfd/measure/`)

Measuring in STAR means rendering a scene, which needs a graphical session and has caused most macro
failures. Instead, measure the CAD once with OpenCascade and store the results in the config:

```sh
python -m pip install --user -r requirements-measure.txt     # once; large download
python -m fsaecfd measure my_case.json --step car.step        # add --dry-run to only print
```

- **Export the STEP from CAD** as one assembly in which each component is named like its STAR part (`Body`,
  `FrontLeft`, …). Instance names and part (product) names both count, so four instances of one `Wheel` part
  named `FrontLeft` … `RearRight` work. Any length unit works. Import the same file into the simulation.
- The command fills `geometry.measurements`. For each part it records exact bounds; for each `role: "wheel"`
  part it also records the axle (centre, direction, outer radius), found from the wheel's cylindrical,
  toroidal and revolved faces. It also records the STEP file's SHA-256 and the time. It prints a table so you
  can sanity-check sizes and radii.
- Nothing is written if a required part is missing (the names found are listed), if a name matches several
  components, or if the result would fail the config checks (e.g. a fixed floor above the tire contact).
- With measurements present, `generate` writes the bounds into the macro, so nothing is rendered at playback.
- STEP and Parasolid files are git-ignored. Team CAD must never be committed to this public repo.

## Comparing V1 and V2 in STAR

1. Generate both macros with the mesh on: V1 from `full-car/index.html` (defaults, static wheels, automatic
   domain, "Generate the volume mesh" ticked); V2 from a copy of `examples/half_car.json` with
   `"generate_mesh": true`.
2. Make two copies of your saved imported-only half-car simulation. Play V1 on one and V2 on the other, in a
   graphical session.
3. Play `tools/DumpSetup.java` on each. It changes nothing and writes `<sim name>_setup.txt` next to the sim.
4. Compare:
   ```sh
   python tools/compare_setups.py v1_setup.txt v2_setup.txt
   ```
   V1 names are mapped to V2's (`LHC_Air` → `CFD_Air`, …) first. Expected differences: values V2 now sets
   explicitly (reference pressure, turbulence), which should equal STAR's defaults. Anything else is a bug.

**Result (2026-12-04, STAR 21.04.008, generator 2.0.0-dev1):** `examples/half_car.json` (with meshing on)
against the V1 full-car macro with the same inputs on the team's half-car sim: **MATCH**. Boundaries, physics,
mesh settings and controls, reports and domain corners were identical. The left wheels lie wholly on the side
the symmetry plane removes; both generators leave them out.

The half-car examples use the team baseline mesh (base 1 m, car 5 % / 1 %, 5 prism layers), which runs in
reasonable time on the school PCs without upsetting the solver. Finer meshes are for bigger machines.

## STAR API helper (`tools/star_api.py`)

Searches and reads the STAR-CCM+ Java API docs, and compiles macros against STAR's jars to catch
misspelled methods, wrong types and missing imports before a STAR session. Python 3 standard library
only; runs on Windows and Linux. It reads the Javadoc and jars from your local STAR install at runtime
and never copies them, so nothing from Siemens ends up in this repo. Compiling never runs the macro and
needs no STAR licence.

```sh
python v2/tools/star_api.py info                                # which STAR install and JDK it found
python v2/tools/star_api.py search PartImportManager            # classes and methods by name
python v2/tools/star_api.py search PartImportManager.importCad  # one class's own methods
python v2/tools/star_api.py doc star.meshing.PartImportManager  # class page as text (--offset to page)
python v2/tools/star_api.py compile MyMacro.java                # exit 0 = compiles
```

- It picks the newest STAR under the standard Siemens folders; override with `--star` or `STARCCM_HOME`.
- STAR 21.04's jars are built for **Java 25**, so an older `javac` fails with "bad class file". The tool
  checks this and picks a new enough JDK; override with `--jdk` or `STARCCM_JDK`.
- `search Class.method` lists only methods the class declares itself. Inherited ones are on the
  class's `doc` page, and `compile` is the final check.

## Checking a config (the reader, `fsaecfd/`)

One-time setup per machine (no admin rights needed):

```sh
python -m pip install --user -r v2/requirements.txt
```

Then, from the `v2` folder:

```sh
python -m fsaecfd check examples/*.json
```

It prints `OK` per file, or every problem with its location, for example:

```
FAIL broken.json (2 problem(s))
  - flow: unknown key 'sped_m_s' (did you mean 'speed_m_s'?)
  - ground.kind: unknown kind "rolling"; expected one of: none, moving
```

The reader runs, in order: JSON parsing, version check (files from a newer format are refused),
migrations from older major versions, defaults, schema validation, then the cross-checks listed above.
Cross-checks only run once the schema problems are fixed, since they assume a well-formed file. Code uses
`fsaecfd.load_case(path)`, which returns a read-only `Case` with helpers (`part(id)`, `resolve_parts("*")`,
`direction("-up")`) or raises `ConfigError` with every message.

Tests (from the `v2` folder):

```sh
python -m unittest discover -s tests -v
```

Editors that understand JSON Schema (e.g. VS Code) use the `$schema` line in each example for autocomplete
and inline errors.
