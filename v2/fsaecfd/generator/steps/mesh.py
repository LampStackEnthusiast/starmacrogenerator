"""Automated mesh operation: defaults, prism layers, surface controls and wake refinement."""
from ..java import Body, jnum, jstr
from .. import star_names as N


def build(case, plan):
    d = case.data
    mesh = d["mesh"]
    b = Body()
    meshers = [N.MESHERS["resurfacer"], N.MESHERS["polyhedral"]]
    if mesh["volume"]["thin_mesher"]["kind"] == "default":
        meshers.append(N.MESHERS["thin"])
    meshers.append(N.MESHERS["prism"])
    mesher_list = ", ".join(jstr(m) for m in meshers)
    b.traced("mesh = sim.get(MeshOperationManager.class).createAutoMeshOperation("
             f"new StringVector(new String[] {{{mesher_list}}}), "
             "new ArrayList<GeometryPart>(Arrays.<GeometryPart>asList(fluid)));")
    b.traced(f"mesh.setPresentationName({jstr(plan.prefix + 'Automated_Mesh')});")

    base = mesh["base_size"]
    if base["kind"] == "absolute":
        b.traced(f"mesh.getDefaultValues().get(BaseSize.class).setValueAndUnits({jnum(base['size_m'])}, m);")
    else:
        b.raw(f"double baseSize = {jnum(base['fraction'])} * referenceLength;")
        b.traced("mesh.getDefaultValues().get(BaseSize.class).setValueAndUnits(baseSize, m);")
    surface = mesh["surface"]
    b.raw("// Default surface sizes apply to every surface without a control (the domain faces here).")
    b.traced("mesh.getDefaultValues().get(PartsTargetSurfaceSize.class).getRelativeSizeScalar()"
             f".setValueAndUnits({_pct(surface['target_frac'])}, one);")
    b.traced("mesh.getDefaultValues().get(PartsMinimumSurfaceSize.class).getRelativeSizeScalar()"
             f".setValueAndUnits({_pct(surface['minimum_frac'])}, one);")
    b.raw("// Generator rule (V1): curvature refinement with 72 points around a circle.")
    b.traced("mesh.getDefaultValues().get(SurfaceCurvature.class).setEnableCurvatureDeviationDist(true);")
    b.traced("mesh.getDefaultValues().get(SurfaceCurvature.class).getNumPointsAroundCircleQuantity()"
             f".setValueAndUnits({N.CURVATURE_POINTS_AROUND_CIRCLE}, one);")
    prism = mesh["prism"]
    b.raw("PrismDefaultValuesManager prisms = mesh.getDefaultValues().get(PrismDefaultValuesManager.class);")
    b.traced(f"prisms.get(NumPrismLayers.class).getNumLayersValue().getQuantity().setValue({prism['layers']});")
    b.traced("prisms.get(PrismLayerStretching.class).getStretchingQuantity()"
             f".setValueAndUnits({jnum(prism['stretching'])}, one);")
    b.raw("PrismThickness thickness = prisms.get(PrismThickness.class);")
    b.traced("thickness.getRelativeOrAbsoluteOption().setSelected(RelativeOrAbsoluteOption.Type.ABSOLUTE);")
    b.traced("((ScalarPhysicalQuantity) thickness.getAbsoluteSizeValue())"
             f".setValueAndUnits({jnum(prism['total_thickness_m'])}, m);")

    for control in plan.surface_controls:
        _control(b, plan, control)
    return "mesh", b


def _control(b, plan, control):
    """control: dict with id, part_names, target_frac, minimum_frac (or None), wake (dict or None)."""
    name = plan.prefix + control["id"]
    b.raw("", "{")
    b.indent += 2
    b.raw(f"List<PartSurface> surfaces = surfacesOf({_names(control['part_names'])});",
          "if (surfaces.isEmpty()) {",
          f'  sim.println("[CFD] Skipping {name}: none of its parts are present.");',
          "} else {")
    b.indent += 2
    b.traced("SurfaceCustomMeshControl control = mesh.getCustomMeshControls().createSurfaceControl();")
    b.traced(f"control.setPresentationName({jstr(name)});")
    b.traced("control.getGeometryObjects().setQuery(null);")
    b.traced("control.getGeometryObjects().setObjects(surfaces.toArray(new PartSurface[0]));")
    if control["target_frac"] is not None:
        b.traced("control.getCustomConditions().get(PartsTargetSurfaceSizeOption.class)"
                 ".setSelected(PartsTargetSurfaceSizeOption.Type.CUSTOM);")
        b.traced("control.getCustomValues().get(PartsTargetSurfaceSize.class).getRelativeSizeScalar()"
                 f".setValueAndUnits({_pct(control['target_frac'])}, one);")
    if control["minimum_frac"] is not None:
        b.traced("control.getCustomConditions().get(PartsMinimumSurfaceSizeOption.class)"
                 ".setSelected(PartsMinimumSurfaceSizeOption.Type.CUSTOM);")
        b.traced("control.getCustomValues().get(PartsMinimumSurfaceSize.class).getRelativeSizeScalar()"
                 f".setValueAndUnits({_pct(control['minimum_frac'])}, one);")
    if control["target_frac"] is not None:
        b.raw("// Generator rule (V1): curvature deviation off on controlled surfaces.")
        b.traced("control.getCustomConditions().get(PartsSurfaceCurvatureOption.class)"
                 ".setSelected(PartsSurfaceCurvatureOption.Type.CUSTOM_VALUES);")
        b.traced("control.getCustomValues().get(SurfaceCurvature.class).setEnableCurvatureDeviationDist(false);")
    wake = control["wake"]
    b.traced("control.getCustomConditions().get(PartsRemesherTetPolyWakeRefinementOption.class)"
             f".setPartsWakeRefinementOption({'true' if wake else 'false'});")
    if wake:
        b.raw(f"// Wake refinement {wake['id']}, in the flow direction (+y).")
        b.traced("control.getCustomValues().get(PartsWakeRefinementValuesManager.class).getDistance()"
                 f".setValueAndUnits({jnum(wake['length_m'])}, m);")
        b.traced("control.getCustomValues().get(PartsWakeRefinementValuesManager.class).getDirection()"
                 ".setComponentsAndUnits(FLOW[0], FLOW[1], FLOW[2], one);")
        b.traced("control.getCustomValues().get(PartsWakeRefinementValuesManager.class).getSpreadAngle()"
                 f".setValueAndUnits({jnum(wake['spread_deg'])}, deg);")
    b.indent -= 2
    b.raw("}")
    b.indent -= 2
    b.raw("}")


def _pct(fraction):
    """Fraction -> percent literal without float noise (0.1 -> 10.0, not 10.000000000000002)."""
    return jnum(round(fraction * 100, 10))


def _names(part_names):
    return "PART_NAMES" if part_names == "*" else ", ".join(jstr(n) for n in part_names)
