import json
import math
from pathlib import Path

import numpy as np
import pytest

from gothar_worldgen.assemble.world import VobIds, assemble
from gothar_worldgen.buildings.gltf import read_glb
from gothar_worldgen.buildings.medieval import load_rules
from gothar_worldgen.burg import (
    Enter,
    Hall,
    Shape,
    WOpen,
    build_castle,
    build_hall,
    rects_minus,
    roofed,
    write_castle,
)
from gothar_worldgen.burg_inside import flight, keep_layout, railing
from gothar_worldgen.engelberg import Spec
from gothar_worldgen.qa.begehung import collision_parts

DATA = Path(__file__).resolve().parents[1] / "data"
RULES = load_rules(DATA / "building_rules.json")
LEVEL = 50.0


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory):
    tmp = tmp_path_factory.mktemp("burg_inside")
    doc = json.loads((DATA / "leonberg" / "engelberg.json").read_text(encoding="utf-8"))
    doc.pop("vineyard", None)
    (tmp / "engelberg.json").write_text(json.dumps(doc), encoding="utf-8")
    spec = Spec.load(tmp)
    assert spec is not None
    castle = build_castle(spec, RULES, lambda x, z: LEVEL)
    index = write_castle(castle, tmp / "burg", "worlds/x/generated/burg")
    return spec, castle, index, tmp


def test_rects_minus():
    assert rects_minus((0, 0, 4, 2), []) == [(0, 0, 4, 2)]
    out = rects_minus((0, 0, 4, 4), [(1, 1, 2, 2)])
    assert sum((r[2] - r[0]) * (r[3] - r[1]) for r in out) == pytest.approx(15.0)
    for r in out:  # none overlaps the hole
        assert not (r[0] < 1.5 < r[2] and r[1] < 1.5 < r[3])
    assert rects_minus((0, 0, 1, 1), [(-1, -1, 2, 2)]) == []


def test_enter_lets_doors_and_storey_windows_through():
    e = Enter(0.6, [(50.0, 53.0)], 53.0)
    door = WOpen("door", (0.0, 0.0), (1.0, 0.0), 50.0, 52.1, (0.0, 1.0))
    low = WOpen("window", (0.0, 0.0), (1.0, 0.0), 51.3, 52.2, (0.0, 1.0))
    high = WOpen("window", (0.0, 0.0), (1.0, 0.0), 54.0, 55.0, (0.0, 1.0))
    assert e.through(door) == 0.6 and e.through(low) == 0.6 and e.through(high) is None


def test_hollow_hall_has_glass_and_a_door_gap():
    hall = Hall.load(
        "h",
        {
            "rect": [0, 0, 8, 8],
            "eaveM": 6.0,
            "court": "n",
            "doorU": 4.0,
            "doorW": 1.1,
            "doorH": 2.1,
            "upper": "timber",
        },
    )
    solid = build_hall(hall, LEVEL, 0)
    hollow = build_hall(hall, LEVEL, 0, Enter(0.6, [(LEVEL, LEVEL + 3.0)], LEVEL + 3.0))
    assert len(solid.collision) == 2 and len(hollow.collision) > 4
    assert {w.kind for w in hollow.log} == {"door", "window"}
    assert all(w.y1 <= LEVEL + 3.0 for w in hollow.log)  # the upper windows stay closed
    names = [p.material for p in hollow.primitives()]
    assert "window_glass" in names
    glass = next(p for p in hollow.primitives() if p.material == "window_glass")
    assert glass.extras and glass.extras["glass"] is True and glass.double_sided
    # nothing collides in the doorway at head height
    door = next(w for w in hollow.log if w.kind == "door")
    mid = ((door.a[0] + door.b[0]) / 2, LEVEL + 1.5, door.a[1] + 0.3)
    for part in hollow.collision:
        p = part.positions + np.asarray(hollow.origin)
        inside = (
            p[:, 0].min() < mid[0] < p[:, 0].max()
            and p[:, 1].min() < mid[1] < p[:, 1].max()
            and p[:, 2].min() < mid[2] < p[:, 2].max()
        )
        assert not inside


def test_flight_and_railing_shapes():
    s = Shape((0.0, 0.0, 0.0))
    n = flight(s, "boards", (0.0, 0.0), (6.0, 0.0), 1.2, 0.0, 4.5)
    assert n == 23 and len(s.collision) == 1
    ys = s.collision[0].positions[:, 1]
    assert ys.max() == pytest.approx(4.5) and ys.min() == pytest.approx(-0.3)
    assert math.degrees(math.atan2(4.5, 6.0)) < 50.0  # the hero climbs it (movement.toml)
    railing(s, (0.0, 1.0), (3.0, 1.0), 0.0)
    assert len(s.collision) == 2 and s.collision[1].positions[:, 1].max() > 1.0


def test_keep_layout_storeys_and_void(built):
    spec, *_ = built
    lay = keep_layout(spec.data["keep"], LEVEL)
    names = [n for n, _ in lay.floors]
    assert names == ["VERLIES", "VORRAT", "EINGANG", "WACHE", "TUERMER", "WEHRPLATTE"]
    ys = [y for _, y in lay.floors]
    assert ys == sorted(ys)
    # the high entrance on its storey; the fall from the store into the dungeon is harmless
    assert ys[2] == pytest.approx(LEVEL + spec.data["keep"]["entranceM"])
    assert ys[1] - ys[0] < 4.0
    for (a, ya), (b, yb) in zip(lay.floors[1:], lay.floors[2:], strict=False):
        rise = (yb - ya) / 3
        run = (lay.inner[2] - lay.inner[0]) - 2 * lay.band
        assert math.degrees(math.atan2(rise, run)) < 45.0, (a, b)


def test_rooms_vobs_points_zones(built):
    _, castle, index, tmp = built
    rooms = [e for e in index["entries"] if e["kind"] == "room"]
    assert {
        "raum_rittersaal",
        "raum_kemenate",
        "raum_kueche",
        "raum_kapelle",
        "raum_wachstube",
        "raum_gesinde_kammer_1",
        "raum_bergfried_verlies",
        "raum_bergfried_wehrplatte",
    } <= {e["id"] for e in rooms}
    names = [v["name"] for v in index["vobs"]]
    assert len(names) == len(set(names))
    for want in (
        "MOB_BURG_TUER_PALAS",
        "MOB_BURG_TUER_KEMENATE",
        "MOB_BURG_TUER_VERLIES",
        "TRAP_BURG_VERLIES",
        "LEVER_BURG_VERLIES",
    ):
        assert want in names
    by = {v["name"]: v for v in index["vobs"]}
    assert by["TRAP_BURG_VERLIES"]["components"]["mover"]["kind"] == "trapdoor"
    assert by["LEVER_BURG_VERLIES"]["components"]["mob"]["targets"] == ["TRAP_BURG_VERLIES"]
    assert by["MOB_BURG_TUER_PALAS"]["components"]["mob"].get("open") is True
    assert "open" not in by["MOB_BURG_TUER_VERLIES"]["components"]["mob"]
    # W9-4: the dungeon's door is the scripts' instance (lock, key); the portcullis' winch
    assert by["MOB_BURG_TUER_VERLIES"]["components"]["mob"]["definition"] == "mob_burg_door_verlies"
    winch = by["LEVER_BURG_TOR_WINDE"]
    assert winch["components"]["mob"]["targets"] == ["GATE_LEO_BURG_TOR"]
    assert winch["mesh"].endswith("winde.glb") and (tmp / "burg" / "winde.glb").is_file()
    arms = [v for v in index["vobs"] if v["name"].startswith("WAPPEN_")]
    assert arms and arms[0]["mesh"].endswith("wappen.glb")
    assert (tmp / "burg" / "wappen.glb").is_file()
    # lights: at most 8 per room model (the engine's budget), counted by name
    per_room: dict[str, int] = {}
    for v in index["vobs"]:
        if v["type"] == "light":
            room = v["name"][len("LIGHT_BURG_") :].rsplit("_", 2)[0]
            per_room[room] = per_room.get(room, 0) + 1
    assert per_room and max(per_room.values()) <= 8
    # waypoints: unique names, every edge between known points (or the generated court point)
    wp = index["waypoints"]
    pts = {p["name"] for p in wp["points"]}
    assert len(pts) == len(wp["points"])
    for a, b in wp["edges"]:
        for n in (a, b):
            assert n in pts or n == "WP_LEO_BURGWEG_PLATEAU", n
    fps = [f["name"] for f in wp["freepoints"]]
    assert len(fps) == len(set(fps))
    for typ in (
        "SIT",
        "READ",
        "COOK",
        "PRAY",
        "SMALLTALK",
        "SLEEP",
        "SWEEP",
        "REPAIR",
        "STAND",
        "CHOP",
    ):
        assert any(f.startswith(f"FP_{typ}_BURG_") for f in fps), typ
    assert "FP_STAND_BURG_TOR_01" in fps and "FP_CHOP_BURG_ZWINGER_01" in fps
    watch = next(p for p in wp["points"] if p["name"] == "WP_BURG_TOR_WACHE")
    assert watch["dir"][0] < -0.9  # looks out of the gate, down the castle road
    beds = [n for n in names if "_BED_" in n]
    assert sum("WACHSTUBE" in n for n in beds) == 3 and sum("KEMENATE" in n for n in beds) == 2
    assert all(
        z["value"].startswith("LEO_BURG_") and z["value"].endswith("_INNEN") for z in index["zones"]
    )
    verlies = [z for z in index["zones"] if z["value"] == "LEO_BURG_BERGFRIED_VERLIES_INNEN"]
    assert verlies and verlies[0]["daylight"] == pytest.approx(0.05)
    assert list(verlies[0]) == ["type", "value", "box", "daylight"]


def test_room_models_collide(built):
    _, _, index, tmp = built
    glb = (tmp / "burg" / "raum_bergfried_eingang.glb").read_bytes()
    assert len(collision_parts(glb)) >= 8  # floor pieces, three flights, landings, railings
    doc = read_glb((tmp / "burg" / "raum_rittersaal.glb").read_bytes())[0]
    assert {"ashlar", "timber"} <= {m["name"] for m in doc["materials"]}


def test_assemble_places_the_rooms(built):
    _, _, index, tmp = built
    terrain = {"terrain": {"width": 4, "height": 4, "cellSize": 1.0}}
    ids = VobIds({}, 1)
    res = assemble(terrain, {"entries": []}, None, ids, "x", burg=index)
    vobs = {v["name"]: v for v in res.world["vobs"]}
    assert vobs["TRAP_BURG_VERLIES"]["category"] == "gameplay"
    assert vobs["MOB_BURG_TUER_PALAS"]["type"] == "mob"
    assert any(n.startswith("LIGHT_BURG_RITTERSAAL") for n in vobs)


def test_roofed_footprints():
    feet = roofed(DATA / "leonberg")
    assert len(feet) == 7  # five halls, the keep, the forge


def test_sound_areas_add_the_castle_music():
    from gothar_worldgen.uses.sound import sound_values, sound_zones

    spec = json.loads((DATA / "leonberg" / "sound_zones.json").read_text(encoding="utf-8"))
    assert "BURG" in sound_values(spec)
    ring = [(-50.0, -50.0), (50.0, -50.0), (50.0, 50.0), (-50.0, 50.0)]
    zones = sound_zones(spec, 2000.0, ring, [], [], [], [], [], lambda x, z: 0.0, [])
    burg = [z for z in zones if z["type"] == "music" and z["value"] == "BURG"]
    assert burg
    c = burg[0]["box"]["center"]
    assert 689.0 < c[0] < 758.0 and -142.0 < c[2] < -98.0


def test_wall_boards_and_hanging_things_stand_off_the_wall(built):
    """The cloth of a wall hanging and the board of a weapon rack lie behind their models'
    origin: they stand 0.1 m off the wall (else only the rod shows); sausages hang 0.45 m out."""
    _, _, index, _ = built
    by = {v["name"]: v for v in index["vobs"]}
    x0, z0, x1, z1 = 702.0, -137.1, 724.1, -127.1  # the Rittersaal's inner faces
    boards = [v for n, v in by.items() if n.startswith("PROP_BURG_RITTERSAAL_")
              and ("WALL_HANGING" in n or "WEAPON_BOARD" in n)]  # fmt: skip
    assert len(boards) >= 5
    for v in boards:
        x, _, z = v["pos"]
        assert min(abs(x - x0), abs(x - x1), abs(z - z0), abs(z - z1)) == pytest.approx(0.1)
    sausages = by["PROP_BURG_KUECHE_SAUSAGES_1"]  # on the south wall (z -102.5)
    assert sausages["pos"][2] == pytest.approx(-102.95)


# The slots of tables and beds (assets/source/data/mobs.toml, local X/Z of the mob); an NPC walks to
# a point 0.3 m outside a slot (EngineNpcMobs: kApproachMargin) on a line a sphere of the capsule's
# radius sweeps freely (EngineNpcs: walkableLine, kWalkableRadius 0.3).
SLOTS = {"table": [(-0.4, 1.1), (0.4, 1.1), (-0.4, -1.1), (0.4, -1.1)], "bed": [(0.0, 0.75)]}
CAPSULE_M = 0.3
LOW = {"rug", "fur", "door", "lever"}  # flat, or no obstacle on the way


def _front(rot: list[float]) -> tuple[float, float]:
    yaw = 2.0 * math.atan2(rot[1], rot[3])
    return math.sin(yaw), math.cos(yaw)


def _clearance(a, b, box) -> float:
    """Least distance of the segment a-b to a footprint (middle, front, half along, half deep)."""
    (cx, cz), (fx, fz), ha, hd = box
    best = math.inf
    for i in range(41):
        t = i / 40
        dx, dz = a[0] + (b[0] - a[0]) * t - cx, a[1] + (b[1] - a[1]) * t - cz
        lx, lz = dx * fz - dz * fx, dx * fx + dz * fz
        best = min(best, math.hypot(max(abs(lx) - ha, 0.0), max(abs(lz) - hd, 0.0)))
    return best


def _keep_bands(spec) -> list:
    """A keep storey's stairwell: the bands along the north, east and south walls (railed off);
    the west band is the landing."""
    lay = keep_layout(spec.data["keep"], LEVEL)
    x0, z0, x1, z1 = lay.inner
    w = lay.band
    rects = [(x0 + w, z0, x1, z0 + w), (x1 - w, z0, x1, z1), (x0 + w, z1 - w, x1, z1)]
    return [
        (((a + c) / 2, (b + d) / 2), (0.0, 1.0), (c - a) / 2, (d - b) / 2) for a, b, c, d in rects
    ]


def _slot_clearances(castle, room: str, more: list | None = None) -> dict[str, float]:
    """Per table or bed slot of a room: the best clearance (beyond the capsule) of a line from one
    of the room's waypoints to the point the NPC walks to (``more``: further obstacles)."""
    from gothar_worldgen.burg_inside import SIZE

    box = next(z["box"] for z in castle.zones if z["value"] == f"LEO_BURG_{room}_INNEN")
    (cx, cy, cz), (hx, hy, hz) = box["center"], box["halfExtents"]
    if abs(abs(box.get("yaw", 0.0)) - 90.0) < 1e-3:
        hx, hz = hz, hx
    x0, z0, x1, z1, floor = cx - hx, cz - hz, cx + hx, cz + hz, cy - hy

    def inside(p) -> bool:
        return x0 <= p[0] <= x1 and z0 <= p[2] <= z1 and abs(p[1] - floor) < 0.3

    boxes, goals = list(more or []), {}
    for v in castle.vobs:
        model = Path(v.get("mesh", "")).stem
        if not inside(v["pos"]) or model in LOW or model not in SIZE:
            continue
        c, f = (v["pos"][0], v["pos"][2]), _front(v["rot"])
        boxes.append((c, f, SIZE[model][0] / 2, SIZE[model][1] / 2))
        for k, (lx, lz) in enumerate(SLOTS.get(model, [])):
            s = (c[0] + f[1] * lx + f[0] * lz, c[1] - f[0] * lx + f[1] * lz)
            d = math.hypot(s[0] - c[0], s[1] - c[1])
            out = CAPSULE_M / d
            goals[f"{v['name']}#{k}"] = (s[0] + (s[0] - c[0]) * out, s[1] + (s[1] - c[1]) * out)
    wps = [(p["pos"][0], p["pos"][2]) for p in castle.waypoints["points"] if inside(p["pos"])]
    assert wps and goals, room

    def wall(p) -> float:
        return min(p[0] - x0, x1 - p[0], p[1] - z0, z1 - p[1])

    return {
        name: max(min([_clearance(w, g, b) for b in boxes] + [wall(w), wall(g)]) for w in wps)
        - CAPSULE_M
        for name, g in goals.items()
    }


@pytest.mark.parametrize(
    "room",
    [
        "GESINDESTUBE",
        "GESINDE_KAMMER_1",
        "GESINDE_KAMMER_2",
        "RITTERSAAL",
        "KEMENATE",
        "STUBE",
        "KUECHE",
        "WACHSTUBE",
        "BERGFRIED_WACHE",
    ],
)
def test_table_and_bed_slots_are_free_from_the_room_points(built, room):
    """Every place at a table and beside a bed lies on a free line from one of the room's points,
    with room to spare (the Gesindestube's south seats were 0.02 m off the wall and the bench;
    the kitchen's and the Stube's far seats, the keep's east seats and a guard bed were shut in)."""
    spec, castle, _, _ = built
    clear = _slot_clearances(castle, room, _keep_bands(spec) if room == "BERGFRIED_WACHE" else None)
    assert len(clear) >= 2
    tight = {n: round(c, 3) for n, c in clear.items() if c < 0.1}
    assert not tight, tight
