import json
import math
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import LineString, Point

from gothar_worldgen.assemble.world import VobIds, assemble
from gothar_worldgen.buildings.gltf import read_glb
from gothar_worldgen.buildings.medieval import load_rules
from gothar_worldgen.burg import (
    Hall,
    build_castle,
    build_hall,
    build_keep,
    load_index,
    vine_rows,
    world_uvs,
    write_castle,
    write_index,
)
from gothar_worldgen.engelberg import Spec
from gothar_worldgen.export.terrain import Grid
from gothar_worldgen.textures.procedural import KINDS, TILE_M

DATA = Path(__file__).resolve().parents[1] / "data"
RULES = load_rules(DATA / "building_rules.json")
LEVEL = 50.0


def castle_spec(tmp_path: Path) -> Spec:
    """The real castle (data/leonberg/engelberg.json) without its vineyard."""
    doc = json.loads((DATA / "leonberg" / "engelberg.json").read_text(encoding="utf-8"))
    doc.pop("vineyard", None)
    (tmp_path / "engelberg.json").write_text(json.dumps(doc), encoding="utf-8")
    spec = Spec.load(tmp_path)
    assert spec is not None and spec.castle is not None
    return spec


def plateau_grid(spec: Spec) -> Grid:
    """Level at ``LEVEL`` on the plateau, 3 m lower round it."""
    x0, z0 = 600.0, -220.0
    heights = np.full((160, 220), LEVEL - 3.0)
    px0, pz0, px1, pz1 = spec.plateau.bounds
    r0, r1 = int(pz0 - z0), int(pz1 - z0)
    c0, c1 = int(px0 - x0), int(px1 - x0)
    heights[r0 : r1 + 1, c0 : c1 + 1] = LEVEL
    return Grid(heights, x0, z0, 1.0)


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory):
    tmp = tmp_path_factory.mktemp("burg")
    spec = castle_spec(tmp)
    castle = build_castle(spec, RULES, plateau_grid(spec).height_at)
    index = write_castle(castle, tmp / "burg", "worlds/x/generated/burg")
    return spec, castle, index, tmp


def test_bossage_texture_kind():
    assert "bossage" in KINDS and TILE_M["bossage"] == (3.0, 3.0)


def test_world_uvs_run_along_faces_and_up():
    pos = np.array([[2.0, 5.0, 7.0], [3.0, 1.0, -4.0]])
    wall = np.array([[0.0, 0.0, 1.0], [0.0, 0.0, 1.0]])  # faces +z: u along -x? along x
    uv = world_uvs(pos, wall)
    assert uv[:, 1] == pytest.approx([5.0, 1.0])  # v up
    assert abs(uv[0, 0] - uv[1, 0]) == pytest.approx(1.0)  # u along the face (x)
    floor = np.array([[0.0, 1.0, 0.0], [0.0, 1.0, 0.0]])
    assert world_uvs(pos, floor)[:, 0] == pytest.approx([2.0, 3.0])


def test_the_castle_pieces(built):
    spec, castle, index, tmp = built
    kinds = [e["kind"] for e in index["entries"]]
    assert kinds.count("gate") == 1 and kinds.count("stair") == 2 and kinds.count("keep") == 1
    assert kinds.count("hall") == 5 and kinds.count("portcullis") == 1
    assert kinds.count("zwinger") >= 1 and kinds.count("wall") >= 4
    assert kinds.count("banner") == 9  # five outside, four inside (W9-4)
    assert index["stats"]["level"] == pytest.approx(LEVEL)
    for e in index["entries"]:
        assert (tmp / "burg" / Path(e["mesh"]).name).is_file()
        if e["kind"] in ("wall", "gate", "stair", "keep", "hall", "zwinger"):
            assert e["category"] == "gameplay"
    # writing again: the same bytes, stale files go
    (tmp / "burg" / "old.glb").write_bytes(b"x")
    again = write_castle(castle, tmp / "burg", "worlds/x/generated/burg")
    assert again == index and not (tmp / "burg" / "old.glb").exists()


def test_levels_and_collision(built):
    _, _, index, tmp = built

    def doc(key: str) -> dict:
        return read_glb((tmp / "burg" / f"{key}.glb").read_bytes())[0]

    keep = doc("bergfried")
    names = [n["name"] for n in keep["nodes"]]
    assert {"bergfried", "bergfried_lod1", "bergfried_lod2"} <= set(names)
    assert any(n.startswith("COL_HULL_") for n in names)
    assert "bossage" in {m["name"] for m in keep["materials"]}
    gate = doc("gate_burgtor")
    assert "bossage" in {m["name"] for m in gate["materials"]}
    wall = next(e for e in index["entries"] if e["kind"] == "wall")
    assert f"{wall['id']}_lod1" in [n["name"] for n in doc(wall["id"])["nodes"]]


def test_keep_and_hall_levels_get_coarser():
    k = {"center": [10.0, 10.0], "sizeM": 9.0, "heightM": 32.0, "entranceM": 9.0}
    keeps = [build_keep(k, 0.0, lod) for lod in range(3)]
    assert keeps[0].triangles > keeps[1].triangles > keeps[2].triangles
    assert keeps[0].collision and not keeps[1].collision
    hi = max(p[1] for b in keeps[0].builders.values() for p in b.pos) + keeps[0].origin[1]
    assert hi == pytest.approx(32.0)
    hall = Hall.load("h", {"rect": [0, 0, 12, 8], "eaveM": 6.0, "court": "n", "doorU": 3.0,
                           "upper": "timber", "windows": 3, "chimneyX": 9.0})  # fmt: skip
    halls = [build_hall(hall, 0.0, lod) for lod in range(3)]
    assert halls[0].triangles > halls[1].triangles > halls[2].triangles
    assert "timber" in halls[0].builders and "plaster" in halls[0].builders
    chapel = Hall.load("k", {"rect": [0, 0, 10, 6], "eaveM": 6.5, "lowerM": 6.5, "court": "n",
                             "doorU": 2.0, "apseM": 2.4, "turret": True})  # fmt: skip
    assert chapel.footprint.bounds[2] == pytest.approx(12.4)
    assert build_hall(chapel, 0.0, 0).collision


def test_portcullis_is_an_open_gate_in_the_passage(built):
    spec, _, index, _ = built
    e = next(e for e in index["entries"] if e["kind"] == "portcullis")
    assert e["name"] == "GATE_LEO_BURG_TOR" and e["category"] == "gameplay"
    mover = e["components"]["mover"]
    assert list(mover) == ["kind", "open", "seconds", "offset", "crush"]
    assert mover["kind"] == "gate" and mover["open"] is True
    assert 3.5 < mover["offset"][1] < 5.0  # its spikes stay in the arch
    gate = spec.castle["gate"]["at"]
    assert math.dist((e["pos"][0], e["pos"][2]), gate) < 4.0  # in the gatehouse
    assert e["pos"][1] == pytest.approx(LEVEL, abs=0.01)
    # the bars run along the wall (north-south on the west side): local X turned onto z
    qy, qw = e["rot"][1], e["rot"][3]
    yaw = 2 * math.atan2(qy, qw)
    assert abs(math.cos(yaw)) < 1e-3


def test_banners_mask_double_sided_in_the_wind(built):
    _, _, index, tmp = built
    banners = [e for e in index["entries"] if e["kind"] == "banner"]
    doc = read_glb((tmp / "burg" / Path(banners[0]["mesh"]).name).read_bytes())[0]
    cloth = next(m for m in doc["materials"] if m["name"] == "banner")
    assert cloth["alphaMode"] == "MASK" and cloth["doubleSided"] is True
    assert cloth["extras"]["wind"] == "hanging"
    assert "normalTexture" not in cloth
    uri = doc["images"][cloth["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["uri"]
    assert uri.endswith("items/textures/heraldry/engelberg_banner.png")
    repo = Path(__file__).resolve().parents[3]
    assert (repo / "assets/source/items/textures/heraldry/engelberg_banner.png").is_file()
    assert sum(b["pos"][1] > LEVEL + 5 for b in banners) >= 5  # outside: high on the walls


def test_patrol_points_on_the_wall_walk(built):
    _, _, index, _ = built
    wp = index["waypoints"]
    pts = {p["name"]: p for p in wp["points"]}
    ring = sorted(n for n in pts if n.startswith("WP_BURG_PATROL_RING_"))
    zw = sorted(n for n in pts if n.startswith("WP_BURG_PATROL_ZWINGER_"))
    assert len(ring) >= 15 and len(zw) >= 4
    walk = LEVEL + 9.0 - 1.1
    assert all(pts[n]["pos"][1] == pytest.approx(walk, abs=0.05) for n in ring)
    assert all(pts[n]["pos"][1] == pytest.approx(LEVEL) for n in zw)
    # all connected, with the castle road's plateau point
    adj: dict[str, set[str]] = {}
    for a, b in wp["edges"]:
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    seen, todo = set(), ["WP_LEO_BURGWEG_PLATEAU"]
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            todo += adj.get(n, [])
    assert set(pts) <= seen
    for a, b in zip(ring, ring[1:], strict=False):
        assert [a, b] in wp["edges"]
        assert math.dist(pts[a]["pos"], pts[b]["pos"]) < 9.0


def test_vine_rows_on_the_treads():
    # treads 2 m apart rising to the east every 6 m (x), a riser wall at x = 12
    def height(x: float, z: float) -> float:
        return 2.0 * math.floor(x / 6.0)

    wall = {
        "points": [[12.0, float(z)] for z in range(0, 21)],
        "outward": [[1.0, 0.0]] * 21,
        "top": [4.1] * 21,
    }
    rows = vine_rows([wall], height, LineString([(0, -5), (40, -5)]).buffer(50),
                     {"firstM": 1.0, "rowM": 1.6, "clearM": 0.8})  # fmt: skip
    xs = sorted({round(r[0][0], 2) for r in rows})
    assert xs == [13.0, 14.6, 16.2]  # the next riser at x = 18 keeps them back
    assert all(abs(p[1] - 4.0) < 1e-9 for r in rows for p in r)
    assert all(math.dist(r[0][::2], r[1][::2]) == pytest.approx(1.0, abs=0.15) for r in rows)


def test_assemble_places_the_castle(built):
    _, _, index, tmp = built
    path = tmp / "burg_index.json"
    write_index(path, index)
    doc = load_index(path)
    terrain = {"terrain": {"heightmap": "x.r16"}}
    ids = VobIds.load(tmp / "ids.json")
    world = assemble(terrain, {"entries": []}, None, ids, "w", burg=doc).world
    names = {v["name"]: v for v in world["vobs"]}
    assert "WORLDGEN_BURG" in names and "GATE_LEO_BURG_TOR" in names
    assert names["GATE_LEO_BURG_TOR"]["components"]["mover"]["kind"] == "gate"
    assert names["BURG_BERGFRIED"]["category"] == "gameplay"
    banner = next(v for k, v in names.items() if k.startswith("BURG_BANNER_"))
    assert "category" not in banner and banner["rot"] != [0.0, 0.0, 0.0, 1.0]


def test_footprints_keep_the_court_free(built):
    spec, _, index, _ = built
    mid = spec.plateau.centroid
    halls = [Hall.load(k, d).footprint for k, d in spec.castle["halls"].items()]
    assert not any(h.contains(Point(mid.x, mid.y)) for h in halls)
    assert not any(a.intersects(b) for i, a in enumerate(halls) for b in halls[i + 1 :])
