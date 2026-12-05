"""Measure the parts of a STEP assembly with OpenCascade (pip package cadquery-ocp).

Lengths come back in metres whatever unit the STEP was exported in. Bounds are exact (from the CAD
geometry, not a mesh). Wheel axles come from the wheel's cylindrical, toroidal and revolved faces.
Only the `measure` command imports this module, so the rest of fsaecfd works without OpenCascade.
"""
import contextlib
import hashlib
import io
import math
import os
import sys
from dataclasses import dataclass

try:
    import OCP
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.Bnd import Bnd_Box
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_SurfaceOfRevolution, GeomAbs_Torus
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label, TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
except ImportError as error:  # pragma: no cover - depends on the machine
    raise ImportError("OpenCascade is not installed. From the v2 folder run: "
                      "python -m pip install --user -r requirements-measure.txt") from error

OCP_VERSION = getattr(OCP, "__version__", "unknown")
AXIS_ANGLE_TOL_DEG = 1.0      # faces whose axes differ by less than this share an axle
AXIS_OFFSET_TOL_M = 0.001     # ... and whose axis lines are closer than this
RADIUS_DEFLECTION_M = 0.0001  # mesh accuracy used to find the wheel's outer radius


class MeasureError(Exception):
    """The STEP file can't be measured as the config asks; messages say what to change."""

    def __init__(self, messages):
        self.messages = list(messages)
        super().__init__("\n".join(self.messages))


@dataclass
class Occurrence:
    """One node of the assembly tree (a part or a sub-assembly), placed where the assembly puts it."""
    index: tuple          # position in the tree, e.g. (0, 3, 1); unique
    names: frozenset      # instance name and product name
    shape: object         # located TopoDS_Shape, in metres

    def inside(self, other):
        return len(self.index) > len(other.index) and self.index[:len(other.index)] == other.index


# ---------------------------------------------------------------- reading
def read_step(path):
    """All occurrences in the STEP assembly, in metres."""
    if not os.path.isfile(path):
        raise MeasureError([f"STEP file not found: {path}"])
    doc = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    XCAFApp_Application.GetApplication_s().InitDocument(doc)
    XCAFDoc_DocumentTool.SetLengthUnit_s(doc, 1.0)   # read every length in metres
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    with quiet():
        ok = reader.ReadFile(str(path)) == IFSelect_RetDone and reader.Transfer(doc)
    if not ok:
        raise MeasureError([f"OpenCascade could not read {path} as STEP."])
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    roots = TDF_LabelSequence()
    tool.GetFreeShapes(roots)
    found = []
    for i in range(1, roots.Length() + 1):
        _walk(tool, roots.Value(i), TopLoc_Location(), (i - 1,), {_name(roots.Value(i))}, found)
    if not found:
        raise MeasureError([f"{path} contains no shapes."])
    return found


def _walk(tool, label, location, index, names, found):
    shape = tool.GetShape_s(label).Moved(location)
    found.append(Occurrence(index, frozenset(n for n in names if n), shape))
    if not tool.IsAssembly_s(label):
        return
    components = TDF_LabelSequence()
    tool.GetComponents_s(label, components)
    for i in range(1, components.Length() + 1):
        component = components.Value(i)
        referred = TDF_Label()
        tool.GetReferredShape_s(component, referred)
        _walk(tool, referred, location.Multiplied(tool.GetLocation_s(component)), index + (i - 1,),
              {_name(component), _name(referred)}, found)


def _name(label):
    attribute = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), attribute):
        return attribute.Get().ToExtString().strip()
    return None


def find(occurrences, star_name):
    """The occurrence named star_name (instance or product name), or None. A name used by several separate
    occurrences is an error; a sub-assembly and a part inside it with the same name count as one (outermost)."""
    matches = [o for o in occurrences if star_name in o.names]
    outer = [o for o in matches if not any(o.inside(other) for other in matches)]
    if len(outer) > 1:
        raise MeasureError([f'"{star_name}" names {len(outer)} separate components in the STEP file. Give each '
                            "STAR part a unique component name in CAD before exporting."])
    return outer[0] if outer else None


# ---------------------------------------------------------------- geometry
def bounds(shape):
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    if box.IsVoid():
        raise MeasureError(["A component has no geometry to measure."])
    x0, y0, z0, x1, y1, z1 = box.Get()
    return [[x0, y0, z0], [x1, y1, z1]]


def axle(shape, label):
    """Wheel axle: origin (centre of the wheel on its axis), unit direction, outer radius."""
    groups = []   # [point, direction, area]
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face_s(explorer.Current())
        surface = BRepAdaptor_Surface(face)
        kind = surface.GetType()
        if kind == GeomAbs_Cylinder:
            axis = surface.Cylinder().Axis()
        elif kind == GeomAbs_Torus:
            axis = surface.Torus().Axis()
        elif kind == GeomAbs_SurfaceOfRevolution:
            axis = surface.AxeOfRevolution()
        else:
            axis = None
        if axis is not None:
            props = GProp_GProps()
            BRepGProp.SurfaceProperties_s(face, props)
            point = _xyz(axis.Location())
            direction = _xyz(axis.Direction())
            for group in groups:
                if _parallel(group[1], direction) and _line_distance(group[0], group[1], point) < AXIS_OFFSET_TOL_M:
                    group[2] += props.Mass()
                    break
            else:
                groups.append([point, direction, props.Mass()])
        explorer.Next()
    if not groups:
        raise MeasureError([f"{label}: no cylindrical, toroidal or revolved faces, so no axle can be found."])
    groups.sort(key=lambda g: -g[2])
    point, direction, area = groups[0]
    rivals = [g for g in groups[1:] if g[2] > 0.25 * area and not _parallel(g[1], direction)]
    if rivals:
        raise MeasureError([f"{label}: round faces turn about more than one axis direction; can't tell which "
                            "is the axle."])
    direction = _canonical(direction)

    BRepMesh_IncrementalMesh(shape, RADIUS_DEFLECTION_M, False, 0.1, True)
    t_min, t_max, radius = math.inf, -math.inf, 0.0
    for p in _mesh_points(shape):
        rel = [p[k] - point[k] for k in range(3)]
        t = sum(rel[k] * direction[k] for k in range(3))
        radial = math.sqrt(max(0.0, sum(v * v for v in rel) - t * t))
        t_min, t_max, radius = min(t_min, t), max(t_max, t), max(radius, radial)
    if radius == 0.0:
        raise MeasureError([f"{label}: could not mesh the wheel to find its radius."])
    mid = (t_min + t_max) / 2
    origin = [point[k] + mid * direction[k] for k in range(3)]
    return {"origin_m": origin, "direction": direction, "radius_m": radius}


def _mesh_points(shape):
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        location = TopLoc_Location()
        triangulation = BRep_Tool.Triangulation_s(TopoDS.Face_s(explorer.Current()), location)
        if triangulation is not None:
            transform = location.Transformation()
            for i in range(1, triangulation.NbNodes() + 1):
                yield _xyz(triangulation.Node(i).Transformed(transform))
        explorer.Next()


def _xyz(p):
    return [p.X(), p.Y(), p.Z()]


def _parallel(a, b):
    return abs(sum(a[k] * b[k] for k in range(3))) > math.cos(math.radians(AXIS_ANGLE_TOL_DEG))


def _line_distance(point, direction, other):
    rel = [other[k] - point[k] for k in range(3)]
    t = sum(rel[k] * direction[k] for k in range(3))
    return math.sqrt(max(0.0, sum(v * v for v in rel) - t * t))


def _canonical(direction):
    """Unit vector whose largest component is positive (an axle along x points +x)."""
    length = math.sqrt(sum(v * v for v in direction))
    unit = [v / length for v in direction]
    biggest = max(range(3), key=lambda k: abs(unit[k]))
    return [-v if unit[biggest] < 0 else v for v in unit]


@contextlib.contextmanager
def quiet():
    """OpenCascade's C++ code prints transfer statistics straight to the process's stdout (past Python's
    sys.stdout), so silence file descriptor 1 itself while it works."""
    sys.stdout.flush()
    try:
        saved = os.dup(1)
    except OSError:   # no real stdout (e.g. some IDE consoles): nothing to silence
        with contextlib.redirect_stdout(io.StringIO()):
            yield
        return
    try:
        with open(os.devnull, "w") as devnull:
            os.dup2(devnull.fileno(), 1)
            with contextlib.redirect_stdout(io.StringIO()):
                yield
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)


# ---------------------------------------------------------------- the config's parts
def measure_case(case, step_path):
    """Measure every config part found in the STEP file.

    Returns (parts, skipped): parts maps part id -> {"bounds_m", optional "axle"}; skipped lists optional
    parts not in the STEP file. Raises MeasureError listing every required part that's missing."""
    occurrences = read_step(step_path)
    parts, skipped, problems = {}, [], []
    for part in case.parts:
        try:
            occurrence = find(occurrences, part.star_name)
        except MeasureError as error:
            problems += error.messages
            continue
        if occurrence is None:
            if part.optional:
                skipped.append(part.id)
            else:
                problems.append(f'Required part "{part.star_name}" ({part.id}) is not in the STEP file.')
            continue
        try:
            measured = {"bounds_m": bounds(occurrence.shape)}
            if part.role == "wheel":
                measured["axle"] = axle(occurrence.shape, part.star_name)
        except MeasureError as error:
            problems += error.messages
            continue
        parts[part.id] = _rounded(measured)
    if problems:
        names = sorted({n for o in occurrences for n in o.names})
        problems.append("Component names in the STEP file: " + ", ".join(names))
        raise MeasureError(problems)
    return parts, skipped


def _rounded(value):
    """Round lengths to a micrometre (and unit vectors to 1e-9) so configs stay readable and stable."""
    if isinstance(value, dict):
        return {k: _rounded_direction(v) if k == "direction" else _rounded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_rounded(v) for v in value]
    return round(value, 6) + 0.0   # + 0.0 turns -0.0 into 0.0


def _rounded_direction(vector):
    return [round(v, 9) + 0.0 for v in vector]


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()
