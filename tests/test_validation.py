"""Designs from presets made for real processes: every part passes its process check, and
its files are closed meshes or complete outlines. The table in docs/fabrication.md quotes
these results; the last test checks that it does so correctly."""

import xml.etree.ElementTree as ElementTree
from pathlib import Path

import ezdxf
import pytest
import trimesh

import naturans as nat
from naturans.mesh import check_mesh
from naturans.recipe import Fabrication

ORNAMENT = {"process": "fdm-0.4mm", "diameter_mm": 90.0, "loop_hole_mm": 3.0, "thickness_mm": 2.4}
PANEL = {"process": "laser-plywood-3mm", "diameter_mm": 150.0}
# area added by thickening, in percent of the outline as grown
VALIDATED = {
    ("fig02-stellar-dendrite", "fdm-0.4mm"): 0.0,
    ("notched-stellar-plate", "fdm-0.4mm"): 0.0,
    ("wild-fern", "fdm-0.4mm"): 0.0,
    ("plate-centered-dendrite", "fdm-0.4mm"): 2.4,
    ("fern-star", "fdm-0.4mm"): 31.6,
    ("fig02-sectored-plate", "laser-plywood-3mm"): 0.0,
    ("notched-stellar-plate", "laser-plywood-3mm"): 0.0,
    ("fig02-stellar-dendrite", "laser-plywood-3mm"): 9.7,
}


def _made(preset, process):
    section = Fabrication(**(ORNAMENT if process == "fdm-0.4mm" else PANEL))
    part = nat.grow(preset).fabricate(section)
    added = sum(change.area_added_mm2 for change in part.changes if change.operation == "thicken")
    return part, round(100.0 * added / part.original.area_mm2, 1)


@pytest.mark.parametrize(
    "preset", [preset for preset, process in VALIDATED if process == "fdm-0.4mm"]
)
def test_ornaments_for_fdm_pass_and_are_closed(preset, tmp_path):
    part, added = _made(preset, "fdm-0.4mm")
    assert part.after.passed, part.report()
    assert added == VALIDATED[(preset, "fdm-0.4mm")]
    solid = part.solid()
    assert check_mesh(solid).closed
    loaded = trimesh.load(part.save(tmp_path / f"{preset}.3mf"), force="mesh")
    assert loaded.is_watertight and loaded.is_winding_consistent


@pytest.mark.parametrize(
    "preset", [preset for preset, process in VALIDATED if process == "laser-plywood-3mm"]
)
def test_panels_for_plywood_pass_with_every_outline_cut(preset, tmp_path):
    part, added = _made(preset, "laser-plywood-3mm")
    assert part.after.passed, part.report()
    assert added == VALIDATED[(preset, "laser-plywood-3mm")]
    rings = sum(1 + len(polygon.interiors) for polygon in part.prepared.geometry.geoms)
    document = ezdxf.readfile(part.save(tmp_path / f"{preset}.dxf"))
    polylines = list(document.modelspace())
    assert len(polylines) == rings and all(polyline.closed for polyline in polylines)
    # the SVG draws every ring as a closed subpath of one cut path
    svg = ElementTree.parse(part.save(tmp_path / f"{preset}.svg"))
    (cut,) = svg.getroot().iter("{http://www.w3.org/2000/svg}path")
    assert cut.get("d").count("M") == cut.get("d").count("Z") == rings


def test_the_documentation_quotes_these_results():
    text = (Path(__file__).parent.parent / "docs" / "fabrication.md").read_text(encoding="utf-8")
    for (preset, process), added in VALIDATED.items():
        change = "none" if added == 0.0 else f"+{added:.1f} %"
        assert f"| `{preset}` | `{process}` |" in text, (preset, process)
        row = next(line for line in text.splitlines() if f"| `{preset}` | `{process}` |" in line)
        assert f"| {change} |" in row, row
