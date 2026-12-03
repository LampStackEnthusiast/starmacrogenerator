"""Region, physics continuum, initial conditions and boundary conditions."""
from ..java import Body, jnum, jstr
from .. import star_names as N


def build_physics(case, plan):
    d = case.data
    physics, flow = d["physics"], d["flow"]
    b = Body()
    b.traced("sim.getRegionManager().newRegionsFromParts(new ArrayList<GeometryPart>(Arrays.<GeometryPart>asList(fluid)), "
             f"{jstr(N.REGION_MODE)}, null, {jstr(N.BOUNDARY_MODE)}, null, RegionManager.CreateInterfaceMode.BOUNDARY, "
             f"{jstr(N.FEATURE_CURVE_MODE)}, null);")
    b.traced(f"region = requireRegion(sim, {jstr(plan.prefix + 'Fluid')});")
    b.traced("air = sim.getContinuumManager().createContinuum(PhysicsContinuum.class);")
    b.traced(f"air.setPresentationName({jstr(plan.prefix + 'Air')});")
    solver = "CoupledFlowModel" if physics["solver"]["kind"] == "coupled" else "SegregatedFlowModel"
    for model in ("ThreeDimensionalModel", "SteadyModel", "SingleComponentGasModel", solver, "ConstantDensityModel",
                  "TurbulentModel", "RansTurbulenceModel", "KOmegaTurbulence", "SstKwTurbModel",
                  "KwAllYplusWallTreatment"):
        b.traced(f"air.enable({model}.class);")
    b.traced("region.setPhysicsContinuum(air);")
    b.raw("// Pressures: reference is absolute; initial and outlet are working (gauge) values.")
    b.traced("air.getReferenceValues().get(ReferencePressure.class)"
             f".setValueAndUnits({jnum(physics['reference_pressure_pa'])}, pa);")
    b.traced("air.getInitialConditions().get(InitialPressureProfile.class).getMethod(ConstantScalarProfileMethod.class)"
             f".getQuantity().setValueAndUnits({jnum(physics['initial_pressure_pa'])}, pa);")
    b.raw("// Velocity in m/s via setComponents/setValue: V1 found the unit-object lookup unreliable in parallel.")
    b.traced("air.getInitialConditions().get(VelocityProfile.class).getMethod(ConstantVectorProfileMethod.class)"
             ".getQuantity().setComponents(FLOW[0] * SPEED, FLOW[1] * SPEED, FLOW[2] * SPEED);")
    _turbulence(b, "air.getInitialConditions()", flow)
    return "physics", b


def build_boundaries(case, plan):
    d = case.data
    flow = d["flow"]
    b = Body()
    face = lambda name: jstr(plan.domain_name + "." + name)
    b.traced(f"Boundary inlet = requireBoundary(region, {face('Inlet')});")
    b.traced("inlet.setBoundaryType((InletBoundary) sim.get(ConditionTypeManager.class).get(InletBoundary.class));")
    b.traced("inlet.getValues().get(VelocityMagnitudeProfile.class).getMethod(ConstantScalarProfileMethod.class)"
             ".getQuantity().setValue(SPEED);")
    _turbulence(b, "inlet.getConditions()", flow, values="inlet.getValues()")
    b.traced(f"Boundary outlet = requireBoundary(region, {face('Outlet')});")
    b.traced("outlet.setBoundaryType((PressureBoundary) sim.get(ConditionTypeManager.class).get(PressureBoundary.class));")
    b.traced("outlet.getValues().get(StaticPressureProfile.class).getMethod(ConstantScalarProfileMethod.class)"
             f".getQuantity().setValueAndUnits({jnum(d['physics']['outlet_pressure_pa'])}, pa);")
    _turbulence(b, "outlet.getConditions()", flow, values="outlet.getValues()")
    if plan.symmetry_face:
        b.traced(f"requireBoundary(region, {face('Symmetry')}).setBoundaryType("
                 "(SymmetryBoundary) sim.get(ConditionTypeManager.class).get(SymmetryBoundary.class));")
    b.raw("// Generator rule (V1): the remaining far-field faces are slip walls.")
    b.traced(f"requireBoundary(region, {face(plan.walls)}).getConditions().get(WallShearStressOption.class)"
             ".setSelected(WallShearStressOption.Type.SLIP);")
    if plan.floor_face:
        b.raw("// Moving floor: wall sliding at the flow speed in the flow direction.")
        b.traced(f"Boundary floor = requireBoundary(region, {face('Floor')});")
        b.traced("floor.getConditions().get(WallSlidingOption.class).setSelected(WallSlidingOption.Type.VECTOR);")
        b.traced("floor.getValues().get(WallRelativeVelocityProfile.class).getMethod(ConstantVectorProfileMethod.class)"
                 ".getQuantity().setComponents(FLOW[0] * SPEED, FLOW[1] * SPEED, FLOW[2] * SPEED);")
    b.raw("",
          "// Car boundaries, grouped by part, for reports.",
          "for (String name : present.keySet()) carBoundaries.put(name, new ArrayList<Boundary>());",
          "int carCount = 0;",
          "for (Boundary boundary : region.getBoundaryManager().getBoundaries()) {",
          "  String owner = ownerOf(boundary.getPresentationName(), present.keySet());",
          "  if (owner != null) { carBoundaries.get(owner).add(boundary); carCount++; }",
          "}",
          "int surfaceCount = 0;",
          "for (List<PartSurface> s : carSurfaces.values()) surfaceCount += s.size();",
          "if (carCount != surfaceCount)",
          '  throw new IllegalStateException("Car boundaries (" + carCount + ") do not match car surfaces (" '
          '+ surfaceCount + ")");')
    return "boundaries", b


def _turbulence(b, conditions, flow, values=None):
    values = values or conditions
    b.traced(f"{conditions}.get(KwTurbSpecOption.class).setSelected(KwTurbSpecOption.Type.INTENSITY_VISCOSITY_RATIO);")
    b.traced(f"{values}.get(TurbulenceIntensityProfile.class).getMethod(ConstantScalarProfileMethod.class)"
             f".getQuantity().setValue({jnum(flow['turbulence_intensity_frac'])});")
    b.traced(f"{values}.get(TurbulentViscosityRatioProfile.class).getMethod(ConstantScalarProfileMethod.class)"
             f".getQuantity().setValue({jnum(flow['viscosity_ratio'])});")
