// Read-only STAR-CCM+ macro: prints each CAD part's bounding box using STAR's scene-free API
// (MeshPartDescription.getBoundingBox() on the root description), plus the union over all CAD parts.
// Used to check that this call works in batch (no graphics) and what its values mean, before V2 relies on it.
// Writes <sim name>_bounds_probe.txt next to the sim and prints the same to the output window.
// Changes nothing in the simulation.
package macro;

import java.io.File;
import java.io.IOException;
import java.io.PrintWriter;
import java.util.*;

import star.common.*;
import star.base.neo.*;
import star.meshing.*;

public class ProbeBounds extends StarMacro {

  private final List<String> lines = new ArrayList<>();

  @Override
  public void execute() {
    Simulation sim = getActiveSimulation();
    String version;
    try {
      version = sim.getStarVersion().getString("ReleaseNumber");
    } catch (RuntimeException e) {
      version = "(version unknown)";
    }
    say("STAR " + version + ", sim " + sim.getPresentationName());
    say("Value order and units are what this probe is meant to find out; values printed raw.");
    MeshPartDescriptionSource root =
        sim.get(SimulationMeshPartDescriptionSourceManager.class).getRootDescriptionSource();
    say("Root description source: " + root.getPresentationName());
    double[] lo = {Double.POSITIVE_INFINITY, Double.POSITIVE_INFINITY, Double.POSITIVE_INFINITY};
    double[] hi = {Double.NEGATIVE_INFINITY, Double.NEGATIVE_INFINITY, Double.NEGATIVE_INFINITY};
    int ok = 0;
    for (GeometryPart part : sim.get(SimulationPartManager.class).getParts()) {
      if (!(part instanceof CadPart)) continue;
      String name = part.getPresentationName();
      try {
        long start = System.nanoTime();
        MeshPartDescription description = ((CadPart) part).getDescriptions().getCurrentDescription(root);
        if (description == null) {
          say(name + ": no root description (part not tessellated?)");
          continue;
        }
        DoubleVector box = description.getBoundingBox();
        long micros = (System.nanoTime() - start) / 1000;
        say(name + ": size " + box.size() + " values " + box + "  (" + micros + " us)");
        if (box.size() == 6) {
          for (int a = 0; a < 3; a++) {
            lo[a] = Math.min(lo[a], box.get(a));
            hi[a] = Math.max(hi[a], box.get(a + 3));
          }
          ok++;
        }
      } catch (RuntimeException e) {
        say(name + ": FAILED " + e);
      }
    }
    if (ok > 0)
      say("UNION assuming [xmin, ymin, zmin, xmax, ymax, zmax]: " + Arrays.toString(lo) + " to " + Arrays.toString(hi));
    File file = new File(sim.getSessionDir(), sim.getPresentationName() + "_bounds_probe.txt");
    try (PrintWriter out = new PrintWriter(file, "UTF-8")) {
      for (String line : lines) out.println(line);
    } catch (IOException e) {
      throw new RuntimeException("Could not write " + file, e);
    }
    sim.println("[probe] written to " + file.getAbsolutePath());
  }

  private void say(String line) {
    lines.add(line);
    getActiveSimulation().println("[probe] " + line);
  }
}
