"""Turns a checked Case into a STAR-CCM+ Java macro.

Iteration 1 supports car cases with static wheels (half car with a symmetry plane, or a full car
without one). Anything else raises UnsupportedFeature naming what to change.
"""
from pathlib import Path
from types import SimpleNamespace

from .java import class_name as java_class_name, jnum, jstr, jvec
from .steps import STEPS

GENERATOR_VERSION = "2.0.0-dev1"
PREFIX = "CFD_"
JAVA_DIR = Path(__file__).resolve().parent / "java"

BASE_IMPORTS = ["java.util.*", "star.common.*", "star.base.neo.*", "star.base.report.*", "star.material.*",
                "star.prismmesher.*", "star.turbulence.*", "star.vis.*", "star.flow.*", "star.kwturb.*",
                "star.meshing.*", "star.metrics.*"]


class UnsupportedFeature(Exception):
    """The config is valid but uses something this generator iteration cannot build yet."""


def generate(case, class_name="CfdSetup"):
    class_name = java_class_name(class_name)
    _check_supported(case)
    plan = _plan(case)
    methods = [step(case, plan) for step in STEPS]
    return _assemble(case, plan, class_name, methods)


# ---------------------------------------------------------------- support
def _check_supported(case):
    d = case.data
    problems = []
    if case.kind != "car":
        problems.append(f"case.kind {case.kind!r} (only 'car' so far; isolated parts come next)")
    if d["geometry"]["source"]["kind"] != "imported_sim":
        problems.append("geometry.source step_file (play the macro on a saved imported-only simulation for now)")
    for part in case.parts:
        if part.motion["kind"] != "none":
            problems.append(f"motion {part.motion['kind']!r} on part {part.id!r} (static wheels only so far)")
    if d["mesh"]["volume"]["kind"] != "polyhedral":
        problems.append(f"mesh.volume {d['mesh']['volume']['kind']!r} (polyhedral only so far)")
    for r in d["mesh"]["refinements"]:
        if r["kind"] != "wake":
            problems.append(f"mesh.refinements kind {r['kind']!r} (wake only so far)")
    if d["mesh"]["base_size"]["kind"] == "reference_fraction" and d["domain"]["mode"] == "explicit":
        problems.append("mesh.base_size reference_fraction with an explicit domain (no reference length is measured)")
    for key in ("scenes", "exports"):
        if d["outputs"][key]:
            problems.append(f"outputs.{key} (not built yet)")
    if d["execution"]["solve"]["kind"] != "none":
        problems.append("execution.solve (the macro never runs the solver yet)")
    if problems:
        raise UnsupportedFeature("This generator version cannot build: " + "; ".join(problems))


# ---------------------------------------------------------------- plan
def _plan(case):
    d = case.data
    sym = d["case"]["symmetry"]
    moving_ground = d["ground"]["kind"] == "moving"
    faces = [("Inlet", "getMinYFace"), ("Outlet", "getMaxYFace")]   # flow is +y
    if sym["kind"] == "plane":
        faces.append(("Symmetry", "getMaxXFace" if sym["keep"] == "negative" else "getMinXFace"))
    if moving_ground:
        faces.append(("Floor", "getMinZFace"))

    measured = d["geometry"]["measurements"]
    if d["domain"]["mode"] == "explicit":
        measure, bounds = "none", None
    elif measured is not None and measured["parts"]:
        boxes = [m["bounds_m"] for m in measured["parts"].values()]
        bounds = ([min(b[0][k] for b in boxes) for k in range(3)], [max(b[1][k] for b in boxes) for k in range(3)])
        measure = "config"
    else:
        measure, bounds = "playback", None

    return SimpleNamespace(
        prefix=PREFIX,
        domain_name=PREFIX + "Domain",
        faces=faces,
        walls="Walls",
        all_faces=[name for name, _ in faces] + ["Walls"],
        symmetry_face=sym["kind"] == "plane",
        floor_face=moving_ground,
        measure=measure,
        config_bounds=bounds,
        surface_controls=_surface_controls(case),
    )


def _surface_controls(case):
    """Surface controls from the config, with each wake refinement attached to the control that covers
    exactly the same parts (as V1 does); a wake without such a control gets a control of its own."""
    def key(refs):
        return frozenset(p.id for p in case.resolve_parts(refs))

    def names(refs):
        return "*" if refs == "*" else [case.part(p).star_name for p in refs]

    mesh = case.data["mesh"]
    controls = [{"id": c["id"], "key": key(c["parts"]), "part_names": names(c["parts"]),
                 "target_frac": c["target_frac"], "minimum_frac": c.get("minimum_frac"), "wake": None}
                for c in mesh["surface_controls"]]
    for wake in (r for r in mesh["refinements"] if r["kind"] == "wake"):
        match = next((c for c in controls if c["key"] == key(wake["parts"]) and c["wake"] is None), None)
        if match:
            match["wake"] = wake
        else:
            controls.append({"id": wake["id"], "key": key(wake["parts"]), "part_names": names(wake["parts"]),
                             "target_frac": None, "minimum_frac": None, "wake": wake})
    return controls


# ---------------------------------------------------------------- assembly
def _assemble(case, plan, class_name, methods):
    d = case.data
    imports = BASE_IMPORTS + ["star.coupledflow.*" if d["physics"]["solver"]["kind"] == "coupled"
                              else "star.segregatedflow.*"]
    part_names = ", ".join(jstr(p.star_name) for p in case.parts)
    optional = ", ".join("true" if p.optional else "false" for p in case.parts)
    source = Path(case.source).name   # file name only: full paths can contain personal folder names
    out = [
        f"// Generated by fsaecfd {GENERATOR_VERSION} for STAR-CCM+ {d['meta']['star_version']}.",
        f"// Config: {source} (format {d['format_version']}, sha256 {case.sha256})",
        f"// Case: {d['meta']['name']}",
        "// Frame: flow +y, up +z. Play on a saved simulation with imported CAD and no regions.",
        "// This macro sets up the case only; it never runs the solver.",
        "package macro;",
        "",
        *[f"import {i};" for i in imports],
        "",
        f"public class {class_name} extends StarMacro {{",
        "",
        "  // ---- From the config ----",
        f"  private static final double SPEED = {jnum(d['flow']['speed_m_s'])};  // m/s",
        f"  private static final double[] FLOW = {jvec(case.flow)};",
        f"  private static final String[] PART_NAMES = {{{part_names}}};",
        f"  private static final boolean[] PART_OPTIONAL = {{{optional}}};",
        "",
        "  // ---- State shared by the steps ----",
        "  private Simulation sim;",
        "  private Units m, mm, deg, pa, one;",
        "  private final Map<String, GeometryPart> present = new LinkedHashMap<>();",
        "  private final List<GeometryPart> car = new ArrayList<>();",
        "  private double[] lo, hi;",
        "  private double referenceLength = Double.NaN;",
        "  private SimpleBlockPart block;",
        "  private MeshOperationPart fluid;",
        "  private final Map<String, List<PartSurface>> carSurfaces = new LinkedHashMap<>();",
        "  private AutoMeshOperation mesh;",
        "  private Region region;",
        "  private PhysicsContinuum air;",
        "  private final Map<String, List<Boundary>> carBoundaries = new LinkedHashMap<>();",
        "",
        "  @Override",
        "  public void execute() {",
        "    sim = getActiveSimulation();",
        "    traceInit(sim);",
        "    String step = \"startup\";",
        "    try {",
    ]
    for name, _ in methods:
        out += [f"      step = {jstr(name)};",
                f'      sim.println("[CFD] ==== {name} ====");',
                f"      {name}();"]
    out += [
        "    } catch (RuntimeException e) {",
        '      sim.println("[CFD] FAILED in step " + step + " near: " + traceActive);',
        "      java.io.StringWriter stack = new java.io.StringWriter();",
        "      e.printStackTrace(new java.io.PrintWriter(stack));",
        "      sim.println(stack.toString());",
        '      throw new RuntimeException("Setup stopped in step " + step + ": " + e.getMessage()',
        '          + (step.equals("preflight") ? "" : ". Reopen your saved imported-only simulation before retrying; '
        'partial setup may remain."), e);',
        "    }",
        "  }",
    ]
    for name, body in methods:
        out += ["", f"  private void {name}() {{", body.text(), "  }"]
    out += ["",
            "  private List<PartSurface> surfacesOf(String... names) {",
            "    List<PartSurface> result = new ArrayList<>();",
            "    for (String n : names) if (carSurfaces.containsKey(n)) result.addAll(carSurfaces.get(n));",
            "    return result;",
            "  }",
            "",
            "  private List<Boundary> boundariesOf(String... names) {",
            "    List<Boundary> result = new ArrayList<>();",
            "    for (String n : names) if (carBoundaries.containsKey(n)) result.addAll(carBoundaries.get(n));",
            "    return result;",
            "  }",
            "",
            _force_method(),
            "",
            (JAVA_DIR / "Runtime.java").read_text(encoding="utf-8").rstrip()]
    if plan.measure == "playback":
        out += ["", (JAVA_DIR / "Measure.java").read_text(encoding="utf-8").rstrip()]
    out += ["}", ""]
    return "\n".join(out)


def _force_method():
    from .steps.reports import FORCE_METHOD
    return FORCE_METHOD
