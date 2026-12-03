"""Names STAR-CCM+ itself defines, for 21.04. Generated macros look these up at runtime, so a STAR
upgrade that renames one should only need a change here.

Strings inside java/Measure.java ("Outline", "Geometry" scene arguments) are part of the ported V1
measurement code and are listed here for reference only.
"""
STAR_VERSION = "21.04"

BLOCK_SURFACE = "Block Surface"          # the single surface of a new block part
GEOMETRY_REPRESENTATION = "Geometry"     # checked in preflight when measuring at playback

UNITS = {"m": "m", "mm": "mm", "deg": "deg", "pa": "Pa", "one": ""}

MESHERS = {
    "resurfacer": "star.resurfacer.ResurfacerAutoMesher",
    "polyhedral": "star.dualmesher.DualAutoMesher",
    "thin": "star.solidmesher.ThinAutoMesher",
    "prism": "star.prismmesher.PrismAutoMesher",
}

REGION_MODE = "OneRegionPerPart"
BOUNDARY_MODE = "OneBoundaryPerPartSurface"
FEATURE_CURVE_MODE = "OneEdgeBoundaryPerPart"

FORCE_REPORT_CLASS = "star.flow.ForceReport"

# Mesh generator rules (V1 behaviour, not yet configurable).
CURVATURE_POINTS_AROUND_CIRCLE = 72
