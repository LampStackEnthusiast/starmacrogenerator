  // ---- Runtime helpers (shared by every V2 macro) ----

  // Logging: every traced call prints START before and DONE after, so a STAR log that ends on
  // START names the call that failed or hung.
  private static Simulation traceSim;
  private static long traceEpoch;
  private static long traceStarted;
  private static String traceActive = "startup";

  private static void traceInit(Simulation sim) {
    traceSim = sim;
    traceEpoch = System.nanoTime();
    sim.println("[CFD] Detailed logging enabled. START without DONE identifies the pending call.");
  }

  private static void begin(String what) {
    traceActive = what;
    traceStarted = System.nanoTime();
    traceSim.println(String.format(java.util.Locale.ROOT, "[CFD +%.3fs] START %s",
        (traceStarted - traceEpoch) / 1.0e9, what));
  }

  private static void done() {
    long now = System.nanoTime();
    traceSim.println(String.format(java.util.Locale.ROOT, "[CFD +%.3fs] DONE  %s (%.3fs)",
        (now - traceEpoch) / 1.0e9, traceActive, (now - traceStarted) / 1.0e9));
  }

  // Lookups that fail with the names that do exist, instead of a bare NullPointerException later.
  private static GeometryPart findPart(Simulation sim, String name) {
    for (GeometryPart part : sim.get(SimulationPartManager.class).getParts())
      if (part.getPresentationName().equals(name)) return part;
    return null;
  }

  private static List<String> partNames(Simulation sim) {
    List<String> names = new ArrayList<>();
    for (GeometryPart part : sim.get(SimulationPartManager.class).getParts()) names.add(part.getPresentationName());
    return names;
  }

  private static Units requireUnits(Simulation sim, String name) {
    Object units = sim.getUnitsManager().getObject(name);
    if (!(units instanceof Units))
      throw new IllegalStateException("Units \"" + name + "\" not found in this simulation.");
    return (Units) units;
  }

  private static Region requireRegion(Simulation sim, String name) {
    List<String> names = new ArrayList<>();
    for (Region region : sim.getRegionManager().getRegions()) {
      if (region.getPresentationName().equals(name)) return region;
      names.add(region.getPresentationName());
    }
    throw new IllegalStateException("Region \"" + name + "\" not found. Regions: " + names);
  }

  private static Boundary requireBoundary(Region region, String name) {
    List<String> names = new ArrayList<>();
    for (Boundary boundary : region.getBoundaryManager().getBoundaries()) {
      if (boundary.getPresentationName().equals(name)) return boundary;
      names.add(boundary.getPresentationName());
    }
    throw new IllegalStateException("Boundary \"" + name + "\" not found in " + region.getPresentationName()
        + ". Boundaries: " + names);
  }

  // A surface or boundary named "<Part>.<surface>" belongs to <Part>. Longest match wins so that
  // part names that extend one another ("Wing", "WingFlap") are told apart.
  private static String ownerOf(String name, Collection<String> partNames) {
    String owner = null;
    for (String part : partNames)
      if (name.startsWith(part + ".") && (owner == null || part.length() > owner.length())) owner = part;
    return owner;
  }

  private static void failIfAny(List<String> problems, String heading) {
    if (problems.isEmpty()) return;
    StringBuilder message = new StringBuilder(heading);
    for (String problem : problems) message.append("\n  - ").append(problem);
    throw new IllegalStateException(message.toString());
  }
