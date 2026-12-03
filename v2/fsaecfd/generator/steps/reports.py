"""Force reports, their monitors and plot; then the optional mesh run."""
from ..java import Body, jnum, jstr
from .. import star_names as N


def build_reports(case, plan):
    b = Body()
    reports = case.data["outputs"]["reports"]
    if not reports:
        b.raw('sim.println("[CFD] No reports configured.");')
        return "reports", b
    b.raw("List<Report> created = new ArrayList<>();")
    for report in reports:
        x, y, z = case.direction(report["direction"])
        parts = "PART_NAMES" if report["parts"] == "*" else ", ".join(
            jstr(case.part(p).star_name) for p in report["parts"])
        b.raw(f"created.add(force({jstr(plan.prefix + report['id'])}, {jnum(x)}, {jnum(y)}, {jnum(z)}, "
              f"boundariesOf({parts})));")
    b.traced("sim.getMonitorManager().createMonitors(new ArrayList<>(created), new PlotCreationInfo("
             f"PlotCreationInfo.CreatePlotChoice.SINGLE_PLOT, {jstr(plan.prefix + 'Forces')}));")
    if plan.symmetry_face:
        b.raw('sim.println("[CFD] Force reports cover the simulated half. Multiply by 2 for symmetric whole-car '
              'estimates.");')
    return "reports", b


FORCE_METHOD = f"""  private ForceReport force(String name, double x, double y, double z, List<Boundary> parts) {{
    if (parts.isEmpty()) throw new IllegalStateException("Report " + name + " has no boundaries");
    begin("create force report " + name);
    ForceReport r = sim.getReportManager().create({jstr(N.FORCE_REPORT_CLASS)});
    r.setPresentationName(name);
    r.getDirection().setComponentsAndUnits(x, y, z, one);
    r.getReferencePressure().setValueAndUnits(0.0, pa);
    r.getParts().setQuery(null);
    r.getParts().setObjects(parts.toArray(new Boundary[0]));
    done();
    return r;
  }}"""


def build_finish(case, plan):
    b = Body()
    if case.data["execution"]["generate_mesh"]:
        b.traced("mesh.execute();")
    else:
        b.raw('sim.println("[CFD] Mesh not generated (execution.generate_mesh is false).");')
    b.raw('sim.println("[CFD] Setup complete. Inspect the domain, ground contact and mesh before solving. '
          'The solver was not run.");')
    return "finish", b
