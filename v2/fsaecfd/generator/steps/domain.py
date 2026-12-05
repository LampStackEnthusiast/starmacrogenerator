"""Domain block and its named faces, then subtract the car to get the fluid part."""
from ..java import Body, jstr
from .. import star_names as N


def build_domain(case, plan):
    b = Body()
    b.traced("block = sim.get(MeshPartFactory.class).createNewBlockPart(sim.get(SimulationPartManager.class));")
    b.traced(f"block.setPresentationName({jstr(plan.domain_name)});")
    b.raw("LabCoordinateSystem lab = sim.getCoordinateSystemManager().getLabCoordinateSystem();")
    for stmt in ("block.setDoNotRetessellate(true);",
                 "block.setCoordinateSystem(lab);",
                 "block.getCorner1().setCoordinateSystem(lab);",
                 "block.getCorner1().setCoordinate(m, m, m, new DoubleVector(lo));",
                 "block.getCorner2().setCoordinateSystem(lab);",
                 "block.getCorner2().setCoordinate(m, m, m, new DoubleVector(hi));",
                 "block.rebuildSimpleShapePart();",
                 "block.setDoNotRetessellate(false);"):
        b.traced(stmt)
    b.raw("// Faces are chosen by geometry (min/max face of the box), never by recorded face ids.")
    b.traced(f"PartSurface remaining = block.getPartSurfaceManager().getPartSurface({jstr(N.BLOCK_SURFACE)});")
    b.raw(f'if (remaining == null) throw new IllegalStateException("New block has no {N.BLOCK_SURFACE} surface");')
    for name, getter in plan.faces:
        b.traced(f"block.splitPartSurfaceByPatch(remaining, new IntVector(new int[] {{block.{getter}()}}), {jstr(name)});")
    b.traced(f"remaining.setPresentationName({jstr(plan.walls)});")
    return "domain", b


def build_subtract(case, plan):
    b = Body()
    b.raw("List<GeometryPart> operands = new ArrayList<>(car);",
          "operands.add(0, block);")
    b.traced("SubtractPartsOperation subtract = (SubtractPartsOperation) "
             "sim.get(MeshOperationManager.class).createSubtractPartsOperation(operands);")
    b.traced(f"subtract.setPresentationName({jstr(plan.prefix + 'Subtract')});")
    b.traced("subtract.getTargetPartManager().setQuery(null);")
    b.traced("subtract.getTargetPartManager().setObjects(block);")
    b.traced("subtract.execute();")
    b.raw("List<GeometryPart> outputs = new ArrayList<>();",
          "for (Object o : subtract.getOutputPartObjects()) if (o instanceof GeometryPart) outputs.add((GeometryPart) o);",
          "if (outputs.size() != 1 || !(outputs.get(0) instanceof MeshOperationPart))",
          '  throw new IllegalStateException("Expected one fluid part from the subtraction, got " + outputs);',
          "fluid = (MeshOperationPart) outputs.get(0);")
    b.traced(f"fluid.setPresentationName({jstr(plan.prefix + 'Fluid')});")
    face_names = ", ".join(jstr(name) for name in plan.all_faces)
    if plan.symmetry_face:
        empty_part = ['  if (e.getValue().isEmpty()) sim.println("[CFD] " + e.getKey() + " lies entirely on the side '
                      'removed by the symmetry plane; it is left out.");']
    else:
        empty_part = ['  if (e.getValue().isEmpty()) problems.add("No surfaces of " + e.getKey() + " remain after '
                      'subtraction (is it inside the domain?)");']
    b.raw("",
          "// Every fluid surface must be a domain face or belong to a car part.",
          f"Set<String> expectedFaces = new HashSet<>(Arrays.asList({face_names}));",
          "Set<String> foundFaces = new HashSet<>();",
          f"String facePrefix = {jstr(plan.domain_name + '.')};",
          "List<String> problems = new ArrayList<>();",
          "for (String name : present.keySet()) carSurfaces.put(name, new ArrayList<PartSurface>());",
          "for (PartSurface s : fluid.getPartSurfaceManager().getPartSurfaces()) {",
          "  String n = s.getPresentationName();",
          "  String owner = ownerOf(n, present.keySet());",
          "  if (owner != null) carSurfaces.get(owner).add(s);",
          "  else if (n.startsWith(facePrefix) && expectedFaces.contains(n.substring(facePrefix.length())))",
          "    foundFaces.add(n.substring(facePrefix.length()));",
          '  else problems.add("Unrecognised surface after subtraction: " + n);',
          "}",
          "for (String face : expectedFaces)",
          '  if (!foundFaces.contains(face)) problems.add("Domain face missing after subtraction: " + face);',
          "int carSurfaceCount = 0;",
          "for (Map.Entry<String, List<PartSurface>> e : carSurfaces.entrySet()) {",
          "  carSurfaceCount += e.getValue().size();",
          *empty_part,
          "}",
          'if (carSurfaceCount == 0) problems.add("No car surfaces remain after subtraction; the car is outside '
          'the domain.");',
          'failIfAny(problems, "The subtraction result is not as expected:");')
    return "subtract", b
