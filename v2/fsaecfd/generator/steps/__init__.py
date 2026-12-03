"""Macro steps, in the order execute() runs them."""
from . import domain, measure, mesh, physics, preflight, reports

STEPS = [
    preflight.build,
    measure.build,
    domain.build_domain,
    domain.build_subtract,
    mesh.build,
    physics.build_physics,
    physics.build_boundaries,
    reports.build_reports,
    reports.build_finish,
]
