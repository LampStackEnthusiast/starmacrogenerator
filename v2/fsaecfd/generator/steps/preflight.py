"""Check everything the macro will need before anything in the simulation is changed."""
from ..java import Body, jstr
from .. import star_names as N


def build(case, plan):
    b = Body()
    b.raw("List<String> problems = new ArrayList<>();",
          "if (!sim.getRegionManager().getRegions().isEmpty())",
          '  problems.add("The simulation already has regions. Start from a saved imported-only simulation.");',
          "for (GeometryPart p : sim.get(SimulationPartManager.class).getParts())",
          f'  if (p.getPresentationName().startsWith({jstr(plan.prefix)}))',
          '    problems.add("Part " + p.getPresentationName() + " exists already; this macro has been played on this '
          'simulation before. Reopen the saved imported-only simulation.");',
          "for (Object o : sim.get(MeshOperationManager.class).getObjects())",
          f'  if (((ClientServerObject) o).getPresentationName().startsWith({jstr(plan.prefix)}))',
          '    problems.add("Mesh operation " + ((ClientServerObject) o).getPresentationName() + " exists already.");',
          "")
    b.raw("// Units used later; checked now so a missing one cannot stop the macro half way.")
    for field, name in N.UNITS.items():
        b.traced(f"{field} = requireUnits(sim, {jstr(name)});")
    b.raw("",
          "// Parts from the config. Optional parts are used when present and skipped when absent.",
          "for (int i = 0; i < PART_NAMES.length; i++) {",
          "  GeometryPart p = findPart(sim, PART_NAMES[i]);",
          "  if (p == null) {",
          '    if (PART_OPTIONAL[i]) sim.println("[CFD] Optional part absent; skipping: " + PART_NAMES[i]);',
          '    else problems.add("Missing required part \\"" + PART_NAMES[i] + "\\". Parts in this simulation: " '
          '+ partNames(sim));',
          "  } else if (!(p instanceof CadPart)) {",
          '    problems.add("Part \\"" + PART_NAMES[i] + "\\" must be an imported CAD part, not "'
          ' + p.getClass().getSimpleName());',
          "  } else if (((CadPart) p).getPartSurfaceManager().getPartSurfaces().isEmpty()) {",
          '    problems.add("Part \\"" + PART_NAMES[i] + "\\" has no surfaces.");',
          "  } else {",
          "    present.put(PART_NAMES[i], p);",
          "    car.add(p);",
          "  }",
          "}")
    if plan.measure == "playback":
        b.raw("if (sim.getRepresentationManager().getObject(" + jstr(N.GEOMETRY_REPRESENTATION) + ") == null)",
              '  problems.add("Geometry representation not found; playback measurement needs it.");')
    b.raw('failIfAny(problems, "Preflight found problems; nothing in the simulation was changed:");',
          'sim.println("[CFD] Preflight OK: " + present.keySet());')
    return "preflight", b
