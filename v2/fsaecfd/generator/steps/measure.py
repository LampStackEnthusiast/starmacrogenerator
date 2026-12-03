"""Work out the domain box: explicit, from config measurements, or measured at playback."""
from ..java import Body, jnum, jstr, jvec


def build(case, plan):
    d = case.data
    b = Body()
    domain = d["domain"]
    if domain["mode"] == "explicit":
        b.raw("// Explicit domain from the config. Nothing is measured.",
              f"lo = new double[] {jvec(domain['min_m'])};",
              f"hi = new double[] {jvec(domain['max_m'])};")
        _check_box(b)
        return "measure", b

    if plan.measure == "config":
        lo, hi = plan.config_bounds
        b.raw(f"// Bounds from geometry.measurements ({d['geometry']['measurements']['tool']}).",
              f"double[][] bounds = {{{jvec(lo)}, {jvec(hi)}}};")
    else:
        b.raw("// Bounded-shape operation kept from V1, which created it before measuring.")
        b.traced("BoundedShapeCreatingOperation boundsOperation = (BoundedShapeCreatingOperation) "
                 "sim.get(MeshOperationManager.class).createBoundedShapeOperation(new ArrayList<GeometryPart>(car));")
        b.traced(f"boundsOperation.setPresentationName({jstr(plan.prefix + 'Refinement_Bounds')});")
        b.traced("boundsOperation.setCoordinateSystem(sim.getCoordinateSystemManager().getLabCoordinateSystem());")
        b.traced("boundsOperation.getBoundedShapeValuesManager().get(BoxShapeInflationControl.class)"
                 ".setInflationMode(BoxShapeInflationControl.InflationMode.CONSTANT_OFFSET);")
        b.traced("boundsOperation.execute();")
        b.raw("List<GeometryPart> boundsOutputs = new ArrayList<>();",
              "for (Object o : boundsOperation.getOutputPartObjects())",
              "  if (o instanceof GeometryPart) boundsOutputs.add((GeometryPart) o);",
              'if (boundsOutputs.size() != 1) throw new IllegalStateException("Expected one bounded-shape output");')
        b.traced(f"boundsOutputs.get(0).setPresentationName({jstr(plan.prefix + 'Reference_Bounds')});")
        b.raw("double[][] bounds;",
              "try {")
        b.indent += 2
        b.traced("bounds = readRefinementBounds(sim, car);")
        b.indent -= 2
        b.raw("} catch (RuntimeException e) {",
              '  throw new IllegalStateException("Measuring the car failed (it needs a graphical STAR session). '
              'Use config measurements or an explicit domain to avoid rendering. " + e.getMessage(), e);',
              "}")
    b.raw('sim.println("[CFD] Geometry bounds (m): " + Arrays.toString(bounds[0]) + " to " + Arrays.toString(bounds[1]));')

    sym = d["case"]["symmetry"]
    if sym["kind"] == "plane":
        c = jnum(sym["coordinate_m"])
        if sym["keep"] == "negative":
            b.raw(f"if (!(bounds[0][0] < {c} && bounds[1][0] >= {c} - 1e-6))",
                  f'  throw new IllegalStateException("The geometry must lie on the negative-x side and reach the '
                  f'symmetry plane x = {sym["coordinate_m"]:g}.");')
        else:
            b.raw(f"if (!(bounds[1][0] > {c} && bounds[0][0] <= {c} + 1e-6))",
                  f'  throw new IllegalStateException("The geometry must lie on the positive-x side and reach the '
                  f'symmetry plane x = {sym["coordinate_m"]:g}.");')

    if domain["mode"] == "padding_ref_lengths":
        pads = domain["padding_ref_lengths"]
        if domain["reference_length"] == "largest_dimension":
            b.raw("referenceLength = Math.max(bounds[1][0] - bounds[0][0], Math.max(bounds[1][1] - bounds[0][1], "
                  "bounds[1][2] - bounds[0][2]));")
        else:
            b.raw("referenceLength = bounds[1][1] - bounds[0][1];  // streamwise (flow +y) length")
        pad = lambda key: f"{jnum(pads[key])} * referenceLength"
    else:
        pads = domain["padding_m"]
        b.raw("referenceLength = Math.max(bounds[1][0] - bounds[0][0], Math.max(bounds[1][1] - bounds[0][1], "
              "bounds[1][2] - bounds[0][2]));")
        pad = lambda key: jnum(pads[key])

    # x: side padding on open sides; the symmetry plane closes the other.
    if sym["kind"] == "plane" and sym["keep"] == "negative":
        x_lo, x_hi = f"bounds[0][0] - {pad('side')}", jnum(sym["coordinate_m"])
    elif sym["kind"] == "plane":
        x_lo, x_hi = jnum(sym["coordinate_m"]), f"bounds[1][0] + {pad('side')}"
    else:
        x_lo, x_hi = f"bounds[0][0] - {pad('side')}", f"bounds[1][0] + {pad('side')}"
    # y: flow is +y, so upstream is -y.
    y_lo, y_hi = f"bounds[0][1] - {pad('upstream')}", f"bounds[1][1] + {pad('downstream')}"
    # z: floor or bottom padding.
    ground = d["ground"]
    if ground["kind"] == "none":
        z_lo = f"bounds[0][2] - {pad('bottom')}"
    else:
        height = ground["height"]
        z_lo = {"lowest_point": "bounds[0][2]",
                "absolute": jnum(height.get("z_m", 0)),
                "ride_height": f"bounds[0][2] - {jnum(height.get('ride_height_m', 0))}"}[height["mode"]]
    z_hi = f"bounds[1][2] + {pad('top')}"
    b.raw(f"lo = new double[] {{{x_lo}, {y_lo}, {z_lo}}};",
          f"hi = new double[] {{{x_hi}, {y_hi}, {z_hi}}};")
    if ground["kind"] != "none":
        b.raw("if (lo[2] > bounds[0][2] + 1e-6)",
              '  throw new IllegalStateException("The floor cuts into the car. Set it at or below the lowest point.");')
    _check_box(b)
    return "measure", b


def _check_box(b):
    b.raw("for (int a = 0; a < 3; a++)",
          "  if (!Double.isFinite(lo[a]) || !Double.isFinite(hi[a]) || lo[a] >= hi[a])",
          '    throw new IllegalStateException("Invalid domain: " + Arrays.toString(lo) + " to " + Arrays.toString(hi));',
          'sim.println("[CFD] Domain (m): " + Arrays.toString(lo) + " to " + Arrays.toString(hi));')
