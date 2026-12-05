// Read-only STAR-CCM+ macro: writes a sorted text summary of a simulation's setup next to the .sim file
// (<sim name>_setup.txt), so two setups can be compared with tools/compare_setups.py.
// It changes nothing in the simulation. Values are printed in SI units.
package macro;

import java.io.File;
import java.io.IOException;
import java.io.PrintWriter;
import java.lang.reflect.Method;
import java.util.*;

import star.common.*;
import star.base.neo.*;
import star.base.report.*;
import star.meshing.*;

public class DumpSetup extends StarMacro {

  // Getters followed below each object (besides getObjects()). Anything else is not printed.
  private static final String[] CHILD_GETTERS = {
      "getRelativeSizeScalar", "getAbsoluteSizeValue", "getRelativeOrAbsoluteOption",
      "getNumPointsAroundCircleQuantity", "getEnableCurvatureDeviationDist",
      "getNumLayersValue", "getQuantity", "getStretchingQuantity",
      "getDistance", "getDirection", "getSpreadAngle", "getPartsWakeRefinementOption",
      "getVolumeControlBaseSizeOption"};

  private final List<String> lines = new ArrayList<>();

  @Override
  public void execute() {
    Simulation sim = getActiveSimulation();
    dumpParts(sim);
    dumpRegions(sim);
    dumpContinua(sim);
    dumpMeshOperations(sim);
    dumpReports(sim);
    dumpMesh(sim);
    File file = new File(sim.getSessionDir(), sim.getPresentationName() + "_setup.txt");
    try (PrintWriter out = new PrintWriter(file, "UTF-8")) {
      for (String line : lines) out.println(line);
    } catch (IOException e) {
      throw new RuntimeException("Could not write " + file, e);
    }
    sim.println("Setup summary written to " + file.getAbsolutePath());
  }

  private void dumpParts(Simulation sim) {
    lines.add("== parts");
    for (String line : sorted(namesOf(sim.get(SimulationPartManager.class).getParts(), true))) lines.add("part " + line);
    for (Object o : sim.get(SimulationPartManager.class).getParts()) {
      if (!(o instanceof SimpleBlockPart)) continue;
      SimpleBlockPart block = (SimpleBlockPart) o;
      lines.add("part " + block.getPresentationName() + " corner1 = " + block.getCorner1().getSIValue());
      lines.add("part " + block.getPresentationName() + " corner2 = " + block.getCorner2().getSIValue());
    }
  }

  private void dumpRegions(Simulation sim) {
    lines.add("== regions");
    for (Region region : sortedByName(sim.getRegionManager().getRegions())) {
      String continuum = region.getPhysicsContinuum() == null ? "none" : region.getPhysicsContinuum().getPresentationName();
      lines.add("region " + region.getPresentationName() + " continuum=" + continuum);
      for (Boundary b : sortedByName(region.getBoundaryManager().getBoundaries())) {
        String prefix = "boundary " + b.getPresentationName();
        lines.add(prefix + " type=" + b.getBoundaryType().getPresentationName());
        walk(prefix + " | condition", b.getConditions(), 0);
        walk(prefix + " | value", b.getValues(), 0);
      }
    }
  }

  private void dumpContinua(Simulation sim) {
    lines.add("== continua");
    for (Object o : sim.getContinuumManager().getObjects()) {
      if (!(o instanceof PhysicsContinuum)) continue;
      PhysicsContinuum c = (PhysicsContinuum) o;
      String prefix = "continuum " + c.getPresentationName();
      for (String model : sorted(namesOf(c.getModelManager().getObjects(), false))) lines.add(prefix + " model " + model);
      walk(prefix + " | reference", c.getReferenceValues(), 0);
      walk(prefix + " | initial", c.getInitialConditions(), 0);
    }
  }

  private void dumpMeshOperations(Simulation sim) {
    lines.add("== mesh operations");
    for (Object o : sim.get(MeshOperationManager.class).getObjects()) {
      ClientServerObject op = (ClientServerObject) o;
      String prefix = "operation " + op.getPresentationName();
      lines.add(prefix + " class=" + op.getClass().getSimpleName());
      if (!(op instanceof AutoMeshOperation)) continue;
      AutoMeshOperation auto = (AutoMeshOperation) op;
      lines.add(prefix + " meshers=" + auto.getMeshers());
      walk(prefix + " | default", auto.getDefaultValues(), 0);
      for (Object c : auto.getCustomMeshControls().getObjects()) {
        CustomMeshControl control = (CustomMeshControl) c;
        String cp = prefix + " | control " + control.getPresentationName();
        lines.add(cp + " class=" + control.getClass().getSimpleName()
            + " objects=" + control.getGeometryObjects().getObjects().size());
        walk(cp + " | condition", control.getCustomConditions(), 0);
        walk(cp + " | value", control.getCustomValues(), 0);
      }
    }
  }

  private void dumpReports(Simulation sim) {
    lines.add("== reports");
    for (Report report : sortedByName(sim.getReportManager().getObjects())) {
      String prefix = "report " + report.getPresentationName();
      lines.add(prefix + " class=" + report.getClass().getSimpleName());
      if (report instanceof star.flow.ForceReport) {
        star.flow.ForceReport force = (star.flow.ForceReport) report;
        lines.add(prefix + " direction=" + force.getDirection().getInternalVector());
        lines.add(prefix + " reference_pressure=" + leaf(force.getReferencePressure()));
        lines.add(prefix + " parts=" + force.getParts().getObjects().size());
      }
    }
  }

  private void dumpMesh(Simulation sim) {
    lines.add("== mesh");
    Object volume = sim.getRepresentationManager().getObject("Volume Mesh");
    if (volume instanceof FvRepresentation) lines.add("cells " + ((FvRepresentation) volume).getCellCount());
    else lines.add("cells none (no volume mesh)");
  }

  // ---- generic walking ----

  private void walk(String prefix, Object node, int depth) {
    lines.addAll(describeChildren(prefix, node, depth));
  }

  // Sorted "prefix name = value" lines for the children of a manager-like object, recursively.
  private static List<String> describeChildren(String prefix, Object node, int depth) {
    List<String> out = new ArrayList<>();
    Object listed = node == null || depth > 5 ? null : call(node, "getObjects");
    if (!(listed instanceof Collection)) return out;
    Collection<?> children = (Collection<?>) listed;
    for (Object child : children) {
      String name = nameOf(child);
      String value = leaf(child);
      if (value != null) out.add(prefix + " " + name + " = " + value);
      for (String getter : CHILD_GETTERS) {
        Object sub = call(child, getter);
        if (sub == null || sub == child) continue;
        String subValue = leaf(sub);
        if (subValue != null) out.add(prefix + " " + name + "." + getter.substring(3) + " = " + subValue);
        else {
          Object subSub = call(sub, "getQuantity");
          String v = subSub == null ? null : leaf(subSub);
          if (v != null) out.add(prefix + " " + name + "." + getter.substring(3) + " = " + v);
        }
      }
      out.addAll(describeChildren(prefix + " " + name, child, depth + 1));
    }
    Collections.sort(out);
    return out;
  }

  // A printable value for quantities, options, profiles and plain values; null if not a leaf.
  private static String leaf(Object o) {
    if (o == null) return null;
    if (o instanceof Boolean || o instanceof Number || o instanceof String) return String.valueOf(o);
    Object si = call(o, "getSIValue");
    if (si instanceof Number) return String.format(Locale.ROOT, "%.9g", ((Number) si).doubleValue());
    Object vector = call(o, "getInternalVector");
    if (vector != null) return String.valueOf(vector);
    Object selected = call(o, "getSelectedElement");
    if (selected != null) return String.valueOf(selected);
    for (Class<?> method : new Class<?>[] {ConstantScalarProfileMethod.class, ConstantVectorProfileMethod.class}) {
      try {
        Method getMethod = o.getClass().getMethod("getMethod", Class.class);
        Object profileMethod = getMethod.invoke(o, method);
        if (profileMethod != null) return "constant " + leaf(call(profileMethod, "getQuantity"));
      } catch (Exception ignored) {
        // not a profile, or not using this method
      }
    }
    return null;
  }

  private static Object call(Object o, String getter) {
    try {
      Method m = o.getClass().getMethod(getter);
      return m.invoke(o);
    } catch (Exception e) {
      return null;
    }
  }

  private static String nameOf(Object o) {
    return o instanceof ClientServerObject ? ((ClientServerObject) o).getPresentationName() : o.getClass().getSimpleName();
  }

  private static List<String> namesOf(Collection<?> objects, boolean withClass) {
    List<String> names = new ArrayList<>();
    for (Object o : objects) names.add(nameOf(o) + (withClass ? " [" + o.getClass().getSimpleName() + "]" : ""));
    return names;
  }

  private static List<String> sorted(List<String> values) {
    Collections.sort(values);
    return values;
  }

  private static <T> List<T> sortedByName(Collection<T> objects) {
    List<T> list = new ArrayList<>(objects);
    list.sort(Comparator.comparing(DumpSetup::nameOf));
    return list;
  }
}
