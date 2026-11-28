import json
import math
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import LineString, Point, Polygon

from gothar_worldgen.engelberg import (
    EngelbergError,
    Spec,
    add_walls,
    road_profile,
    shape_terrain,
    waypoints,
)
from gothar_worldgen.export.terrain import Grid

from .test_waynet import run as run_waynet

WALLS = {"thicknessM": 1.0, "minRunM": 2.0}


def hill(size: int = 200) -> Grid:
    """A hill rising 0.2 m per metre to the east, with a cap at x >= 150 (the summit)."""
    xs = np.arange(size, dtype=np.float64)
    row = np.minimum(xs, 150.0) * 0.2
    heights = np.tile(row, (size, 1))
    return Grid(heights, 0.0, 0.0, 1.0)


def spec_doc(**over: object) -> dict:
    doc = {
        "version": 1,
        "plateau": {
            "polygon": [[160, 90], [190, 90], [190, 110], [160, 110]],
            "y": None,
            "gate": [160, 100],
            "gateHalfM": 3.0,
            "wallMinM": 0.4,
            "parapetM": 0.6,
        },
        "road": {
            "widthM": 3.0,
            "fadeM": 3.0,
            "maxDeg": 12.0,
            "smoothM": 10.0,
            "waypointM": 10.0,
            "points": [[20, 100], [100, 60], [158, 100]],
        },
        "clearingM": 10.0,
        "forestM": 40.0,
    }
    doc.update(over)
    return doc


def write_spec(tmp_path: Path, doc: dict) -> Spec:
    (tmp_path / "engelberg.json").write_text(json.dumps(doc), encoding="utf-8")
    spec = Spec.load(tmp_path)
    assert spec is not None
    return spec


def test_no_file_no_castle(tmp_path: Path):
    assert Spec.load(tmp_path) is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"version": 2}, "version"),
        ({"road": {"points": [[0, 0]], "widthM": 3.0}}, "at least two points"),
    ],
)
def test_invalid_files(tmp_path: Path, change: dict, message: str):
    (tmp_path / "engelberg.json").write_text(json.dumps(spec_doc(**change)), encoding="utf-8")
    with pytest.raises(EngelbergError, match=message):
        Spec.load(tmp_path)


def test_the_road_is_a_gravel_street_without_generated_waypoints(tmp_path: Path):
    s = write_spec(tmp_path, spec_doc()).street()
    assert s["highway"] == "track" and s["rural"] == "landstrasse" and s["waynet"] is False
    assert s["points"][0] == [20.0, 100.0] and s["widthM"] == 3.0


def test_road_profile_keeps_its_grade_and_ends():
    line = LineString([(0, 0), (100, 0)])
    prof = road_profile(line, lambda x, z: x * 0.5, {"maxDeg": 10.0, "smoothM": 10.0}, 12.0)
    assert prof[0][1] == pytest.approx(0.0) and prof[-1][1] == pytest.approx(12.0)
    steepest = max(
        abs(b[1] - a[1]) / math.dist((a[0], a[2]), (b[0], b[2]))
        for a, b in zip(prof, prof[1:], strict=False)
    )
    assert steepest <= math.tan(math.radians(10.0)) + 1e-9


def test_plateau_level_with_walls_and_the_gate_open(tmp_path: Path):
    spec = write_spec(tmp_path, spec_doc())
    res = shape_terrain(hill(), spec, WALLS)
    level = res.stats["plateau"]["y"]
    assert level == pytest.approx(30.0, abs=0.01)  # the cap's height
    for x, z in ((165, 95), (185, 105), (175, 100)):
        assert res.grid.height_at(x, z) == pytest.approx(level)
    plateau_walls = [w for w in res.walls if w.key.startswith("plateau")]
    # the cap is level: no wall but where the road comes up (west edge below)
    assert all(w.style == "mortared" for w in plateau_walls)
    gate = Point(160, 100)
    for w in plateau_walls:
        assert min(gate.distance(Point(p)) for p in w.points) >= 3.0 - 1e-6


def test_walls_where_the_ground_drops(tmp_path: Path):
    doc = spec_doc()
    doc["plateau"]["polygon"] = [[120, 90], [140, 90], [140, 110], [120, 110]]
    doc["plateau"]["gate"] = None
    doc["road"]["points"] = [[20, 100], [60, 40], [100, 20]]
    res = shape_terrain(hill(), write_spec(tmp_path, doc), WALLS)
    level = res.stats["plateau"]["y"]
    kinds = {w.side for w in res.walls}
    assert kinds == {"low", "high"}  # below on the west, the slope rises on the east
    low = next(w for w in res.walls if w.side == "low")
    assert all(t == pytest.approx(level + 0.6) for t in low.top)
    assert all(b < level for b in low.base)


def test_the_road_follows_its_profile(tmp_path: Path):
    spec = write_spec(tmp_path, spec_doc())
    res = shape_terrain(hill(), spec, WALLS)
    assert res.stats["road"]["steepestDeg"] <= 12.0 + 1e-6
    for x, y, z in res.road[5:-5:7]:
        assert res.grid.height_at(x, z) == pytest.approx(y, abs=0.05)
    # level across: the road's edges as high as its axis
    line = spec.road_line
    for t in (30.0, 60.0, 90.0):
        p = line.interpolate(t)
        q = line.interpolate(t + 0.5)
        nx, nz = -(q.y - p.y) / 0.5, (q.x - p.x) / 0.5
        a = res.grid.height_at(p.x + nx * 1.2, p.y + nz * 1.2)
        b = res.grid.height_at(p.x - nx * 1.2, p.y - nz * 1.2)
        assert abs(a - b) < 0.25


def test_vineyard_terraces_with_dry_stone_walls(tmp_path: Path):
    doc = spec_doc(
        vineyard={
            "polygon": [[30, 130], [110, 130], [110, 180], [30, 180]],
            "riseM": 1.5,
            "smoothM": 3.0,
            "roundM": 1.0,
            "fadeM": 2.0,
        }
    )
    res = shape_terrain(hill(), write_spec(tmp_path, doc), WALLS)
    st = res.stats["vineyard"]
    assert st["treads"] >= 8 and st["walls"] >= 5
    vine = [w for w in res.walls if w.key.startswith("vineyard")]
    assert all(w.style == "dry" and w.side == "high" for w in vine)
    for w in vine:
        assert all(
            t - b == pytest.approx(1.5 + 0.1 + 0.3, abs=0.4)
            for t, b in zip(w.top, w.base, strict=True)
        )
    # treads: level along the slope's contour, steps of the rise across it
    row = [res.grid.height_at(x, 155.0) for x in range(40, 101)]
    levels = sorted({round(h, 2) for h in row})
    assert len(levels) >= 8
    assert all(
        b - a == pytest.approx(1.5, abs=0.02) for a, b in zip(levels, levels[1:], strict=False)
    )


def test_walls_into_the_plan_replace_their_old_ones(tmp_path: Path):
    spec = write_spec(tmp_path, spec_doc())
    res = shape_terrain(hill(), spec, WALLS)
    plan = tmp_path / "retaining_walls.json"
    plan.write_text(
        json.dumps(
            {
                "format": "gothar-retaining-walls",
                "version": 1,
                "stats": {},
                "walls": [{"id": "wall_w1_0_l_0"}, {"id": "plateau_9"}],
                "steps": [],
            }
        ),
        encoding="utf-8",
    )
    add_walls(plan, res.walls)
    add_walls(plan, res.walls)  # a second run: the same walls, not twice
    doc = json.loads(plan.read_text("utf-8"))
    ids = [w["id"] for w in doc["walls"]]
    assert ids[0] == "wall_w1_0_l_0" and "plateau_9" not in ids
    assert len(ids) == 1 + len(res.walls) and doc["stats"]["engelberg"] == len(res.walls)


def test_waypoints_along_the_road_onto_the_plateau(tmp_path: Path):
    spec = write_spec(tmp_path, spec_doc())
    pts, edges = waypoints(spec, lambda x, z: 2.0)
    assert pts[0]["name"] == "WP_LEO_BURGWEG_000" and pts[-1]["name"] == "WP_LEO_BURGWEG_PLATEAU"
    assert len(edges) == len(pts) - 1 and edges[0] == (pts[0]["name"], pts[1]["name"])
    for a, b in zip(pts[:-1], pts[1:-1], strict=False):
        assert math.dist(a["pos"][::2], b["pos"][::2]) <= 15.0 + 1e-6
    assert pts[-1]["pos"][::2] == pytest.approx([175.0, 100.0])


def test_added_waypoints_link_to_the_nearest_generated_point():
    ann = {
        "add": {
            "points": [
                {"name": "WP_LEO_BURGWEG_000", "pos": [58.0, 1.0, 1.0]},
                {"name": "WP_LEO_BURGWEG_001", "pos": [80.0, 1.0, 1.0]},
            ],
            "edges": [["WP_LEO_BURGWEG_000", "WP_LEO_BURGWEG_001"]],
            "links": [["WP_LEO_BURGWEG_000", [58.0, 1.0]]],
        }
    }
    res = run_waynet(annotations=ann)
    edges = {(a, b) for a, b, _ in res.edges}
    linked = [e for e in edges if "WP_LEO_BURGWEG_000" in e and "WP_LEO_BURGWEG_001" not in e]
    assert len(linked) == 1
    other = linked[0][0] if linked[0][1] == "WP_LEO_BURGWEG_000" else linked[0][1]
    near = next(p for p in res.points if p.name == other)
    assert math.dist((near.pos[0], near.pos[2]), (58.0, 1.0)) < 10.0
    far = {"add": dict(ann["add"], links=[["WP_LEO_BURGWEG_000", [500.0, 500.0]]])}
    far["add"]["points"] = [dict(p, pos=[500.0, 1.0, 500.0]) for p in ann["add"]["points"]]
    res = run_waynet(annotations=far)
    assert not [
        e
        for e, _ in ((e, 0) for e in res.edges)
        if "WP_LEO_BURGWEG_000" in e[:2] and "WP_LEO_BURGWEG_001" not in e[:2]
    ]


def test_clearing_and_forest_round_the_plateau(tmp_path: Path):
    spec = write_spec(tmp_path, spec_doc())
    clearing, near = spec.clearing(), spec.forest_near()
    assert clearing.contains(Point(175, 100)) and clearing.contains(Point(175, 118))
    assert not clearing.contains(Point(175, 125))
    assert clearing.contains(Point(60, 80))  # along the road
    assert near.contains(Point(175, 145)) and not near.contains(Point(175, 155))
    assert isinstance(spec.plateau, Polygon)


# --- W9-2: ditch, hairpin bench, trimmed ways, vineyard clearing ---------------------------


def test_ditch_round_the_plateau_spares_the_road(tmp_path: Path):
    plateau = dict(spec_doc()["plateau"], ditch={"dropM": 2.0, "widthM": 8.0, "roadFadeM": 3.0})
    spec = write_spec(tmp_path, spec_doc(plateau=plateau, castle={"ring": []}))
    res = shape_terrain(hill(), spec, WALLS)
    level = res.stats["plateau"]["y"]
    assert not [w for w in res.walls if w.key.startswith("plateau")]  # the castle walls stand
    assert res.stats["ditch"]["cells"] > 100
    # beside the plateau (away from the road) the ground lies at least near dropM below it
    assert res.grid.height_at(175.0, 88.0) < level - 1.5
    assert res.grid.height_at(192.0, 100.0) < level - 1.5  # also where the slope rose (the ridge)
    # 8 m out the slope is back
    assert res.grid.height_at(175.0, 80.0) == pytest.approx(hill().height_at(175.0, 80.0), abs=0.3)
    # the road's ramp keeps its ground at the gate
    assert res.grid.height_at(157.0, 100.0) > level - 0.6


def test_hairpin_bench_between_the_legs(tmp_path: Path):
    # a hairpin on the slope rising to the east: up along z = 60, back west along z = 76
    road = dict(
        spec_doc()["road"],
        points=[[20, 60], [100, 60], [108, 68], [100, 76], [60, 76], [60, 100], [158, 100]],
        maxDeg=10.0,
        kehre={"polygon": [[50, 61], [98, 61], [98, 75], [50, 75]], "share": 0.35},
    )
    spec = write_spec(tmp_path, spec_doc(road=road))
    res = shape_terrain(hill(), spec, WALLS)
    st = res.stats["kehre"]
    walls = [w for w in res.walls if w.key.startswith("kehre")]
    assert st["walls"] == len(walls) >= 2
    assert {w.side for w in walls} == {"high", "low"}
    # the bench between the walls: gentler than the bank was (0.2 per metre plus the road's lift)
    for x in (70.0, 85.0):
        a, b = res.grid.height_at(x, 65.5), res.grid.height_at(x, 71.0)
        assert abs(b - a) / 5.5 < 0.25


def test_way_trimming_ends_ways_before_the_castle(tmp_path: Path):
    castle = {"trimWays": {"trimM": 4.0, "roadM": 1.0, "joinM": 8.0, "minPieceM": 10.0}}
    spec = write_spec(tmp_path, spec_doc(castle=castle))
    streets = [
        {"osmId": "w1", "highway": "path", "points": [[175, 60], [175, 140]]},  # over the plateau
        {"osmId": "w2", "highway": "path", "points": [[175, 112], [175, 120]]},  # a short stub
        {"osmId": "w3", "highway": "path", "points": [[10, 10], [40, 10]]},  # far away
        spec.street(),
    ]
    out = spec.trim_streets(streets)
    ids = [s["osmId"] for s in out]
    assert ids.count("w3") == 1 and "engelberg_road" in ids and "w2" not in ids
    pieces = [s for s in out if s["osmId"].startswith("w1")]
    assert len(pieces) == 2 and {s["osmId"] for s in pieces} == {"w1", "w1_1"}
    plateau = spec.plateau.buffer(3.9)
    for s in pieces:
        assert not LineString(s["points"]).intersects(plateau)
    plain = write_spec(tmp_path, spec_doc())
    assert plain.trim_streets(streets) == streets


def test_the_vineyard_is_cleared_of_trees(tmp_path: Path):
    vy = {"polygon": [[30, 130], [110, 130], [110, 180], [30, 180]], "riseM": 1.5, "fadeM": 2.0}
    spec = write_spec(tmp_path, spec_doc(vineyard=vy))
    assert spec.clearing().contains(Point(70, 155)) and spec.clearing().contains(Point(29, 155))
    assert not spec.clearing().contains(Point(20, 155))
