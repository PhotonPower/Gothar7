"""The castle on the Engelberg, inside (W9-3; ``engelberg.json`` "castle" "inside", design in
docs/design/engelberg-burg.md section 5).

The halls of W9-2 become hollow (``burg.Enter``: outer walls ``wallM`` thick, doors and the
windows of the walkable storeys through the wall, glass panes) and get their rooms; the keep gets
its storeys, the dungeon under them and the way up from the wall walk. Every room is a model of
its own (its light budget, as the Schloss' rooms), with its floor, inner faces, ceiling with beams,
partitions with passages, stairs, railings and the collision of all that.

- **Rooms** (``halls.<hall>.storeys[].rooms``): a stretch ``x`` of the hall's inside between two
  partitions; ``passages`` open through a partition (``door``: a door mob in it).
- **Things** in a room (``items``): ``mob:<type>`` (``mobs/<type>.glb``), ``prop:<model>``
  (``props/<model>.glb``; ``hang`` from the ceiling, ``y`` raised, ``light`` a light on it),
  ``table`` (a table with a bench on either side, set as in the houses, ``candle``),
  ``light:lantern`` / ``light:torch``, ``arms`` (the castle's arms, a picture on the wall),
  ``fp:<TYPE>`` (a freepoint); against a wall (``wall`` n|s|w|e, ``along`` the world coordinate of
  its middle) or free (``at`` [x, z], ``face`` [x, z]: the model's front). ``fp`` on a thing puts a
  freepoint in front of it, facing it.
- **Light**: what the items bring (hearth, candles, lanterns, torches) and daylight at the room's
  windows (``windowLights``, default 1); at most ``ROOM_LIGHTS`` per room.
- **Waypoints**: ``wp`` (the room's routine point ``WP_BURG_<RAUM>`` first, then more, chained),
  a point in every passage, before and behind every outer door (the door's outside one tied to
  the court's point ``WP_LEO_BURGWEG_PLATEAU``), the stairs' ends.
- **Zones**: ``indoor`` ``LEO_BURG_<RAUM>_INNEN`` per room (``daylight`` where engine's guess from
  the windows does not fit).
- **Keep** (``keep.inside``): storeys over the dungeon, between them stairs of three flights along
  the north, east and south walls (one turn per storey, the west side the landing with the high
  entrance); a trapdoor (``mover`` trapdoor, dungeon kit) over the dungeon with its lever; the
  dungeon's door at the court; railings round the stairwell; a wooden walk from the wall walk
  along the keep's south face up to its landing (``gallery``).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from gothar_worldgen.buildings.medieval import Opening, _wall, make_frame
from gothar_worldgen.burg import (
    BurgError,
    Enter,
    Hall,
    Output,
    Shape,
    WOpen,
    rects_minus,
    slab,
)

Pt = tuple[float, float]
Rect = tuple[float, float, float, float]  # x0, z0, x1, z1 (z0 north)
SLAB_M = 0.3  # floors between storeys
STEP_M = 0.2  # a stair's rise per step at most
RAIL_M = 1.0  # railings this high
CORNER_CLEAR_M = 0.35  # the keep's flight railings stop this short of the corners
START_CLEAR_M = 0.6  # and the railings by the landing this far from its edge (foot and head)
ROOM_LIGHTS = 8  # the engine lights a model with at most 8 lights
DOOR_INSET_M = 0.12  # door mobs: the hinge this far inside the outer face
DOOR_W_M = 1.0  # mobs/door.glb: the blade from the hinge along +X
OUT_M = 1.2  # the waypoint before an outer door, in the court
IN_M = 0.9  # and behind it, inside the room
WINDOW_IN_M = 0.8  # a window's daylight this far inside the inner face
COURT_WP = "WP_LEO_BURGWEG_PLATEAU"
TRAPDOOR = "worlds/leonberg/dungeon/kit/trapdoor.glb"  # 2 x 2 m, hinge on its -Z edge
TRAPDOOR_MOVER = {"kind": "trapdoor", "open": False, "seconds": 0.6, "crush": "stop"}
LEVER = "worlds/leonberg/dungeon/kit/lever.glb"
ARMS_TEX = "../../../../items/textures/heraldry/engelberg_arms.png"  # figuren
WALL_GAP_M = 0.05
FP_GAP = {"COOK": 0.6, "READ": 0.45, "REPAIR": 0.6, "PRAY": 0.7, "SLEEP": 0.3}
LIGHTS = {
    "hearth": {"color": [1.0, 0.62, 0.32], "range": 6.5, "intensity": 2.6, "flicker": 0.3},
    "candle": {"color": [1.0, 0.75, 0.45], "range": 4.0, "intensity": 1.4, "flicker": 0.15},
    "lantern": {"color": [1.0, 0.72, 0.4], "range": 5.0, "intensity": 1.6, "flicker": 0.12},
    "torch": {"color": [1.0, 0.6, 0.3], "range": 6.0, "intensity": 2.0, "flicker": 0.35},
    "window": {"color": [1.0, 1.0, 1.0], "range": 4.5, "intensity": 1.4, "daylight": True},
}
# footprints (along the wall, depth) of what stands in a room; origin in the middle
SIZE = {
    "bed": (2.0, 0.9),
    "chest": (0.9, 0.6),
    "bench": (1.5, 0.35),
    "table": (1.6, 0.8),
    "anvil": (0.8, 0.5),
    "hearth": (1.3, 0.9),
    "oven": (1.3, 1.0),
    "barrel": (0.62, 0.62),
    "barrel_rack": (1.62, 0.95),
    "shelf": (1.22, 0.37),
    "crate": (0.64, 0.54),
    "crate_stack": (1.26, 0.58),
    "sacks": (0.9, 0.58),
    "workbench": (1.82, 0.67),
    "quench_trough": (1.02, 0.52),
    "bellows": (1.2, 0.46),
    "stool": (0.36, 0.36),
    "bucket": (0.34, 0.34),
    "basket": (0.5, 0.5),
    "firewood": (0.82, 0.44),
    "fur": (1.5, 0.96),
    "washstand": (0.55, 0.4),
    "bookshelf": (1.2, 0.36),
    "lectern": (0.6, 0.5),
    "altar": (1.7, 0.9),
    "barrel_stack": (1.9, 0.8),
    "candlestick": (0.12, 0.12),
    "rug": (2.6, 2.1),
    "cell_bars": (1.35, 0.1),
    "chopping_block": (0.6, 0.6),
    "woodpile": (1.6, 0.8),
    "pot": (0.5, 0.5),
    "counter": (1.8, 0.64),
    "bones": (1.0, 1.0),
}
# hung on the wall: the model's origin is on the wall
ON_WALL = {
    "lantern",
    "wall_torch",
    "tool_board",
    "weapon_board",
    "wall_hanging",
    "clothes_hooks",
    "sausages",
    "herbs",
    "lever",
    "arms",
}
HANGING = {"sausages", "herbs"}  # from the ceiling
HANG_OUT_M = 0.45  # hanging things this far from the wall (uses.inside)
# boards and cloths on a wall: the models' backs lie up to 0.04 m behind their origin (the houses
# set them half their 0.1 m depth plus a gap off the wall, uses.inside)
BOARDS = {"tool_board", "weapon_board", "wall_hanging", "clothes_hooks"}
BOARD_OFF_M = 0.1
CANDLE_TOP = 0.26  # mobs.CANDLE_TOP
LANTERN_Y = 1.95  # mobs.LANTERN_Y
TABLE_ITEMS = (
    ("items/it_mug.glb", 0.45, 0.2, 0.05, None),
    ("items/it_mug.glb", -0.45, -0.2, 0.05, None),
    ("items/it_bread.glb", -0.2, -0.28, 0.068, [0.0, 0.0, 0.70711, 0.70711]),
    ("items/it_apple.glb", 0.25, 0.26, 0.0, None),
)
BENCH_OFF_M = 0.62
SIDES = {"n": (0.0, 1.0), "s": (0.0, -1.0), "w": (1.0, 0.0), "e": (-1.0, 0.0)}  # inward


def _quat(fx: float, fz: float) -> list[float]:
    """Rotation about +Y turning the model's front (+Z) into (fx, fz)."""
    a = math.atan2(fx, fz)
    return [0.0, round(math.sin(a / 2), 5) + 0.0, 0.0, round(math.cos(a / 2), 5) + 0.0]


def _r(v: float) -> float:
    return round(float(v), 4) + 0.0


def _unit(d: Sequence[float]) -> Pt:
    ln = math.hypot(float(d[0]), float(d[1])) or 1.0
    return float(d[0]) / ln, float(d[1]) / ln


# --- the plan -------------------------------------------------------------------------------


@dataclass
class Room:
    name: str
    rect: Rect
    floor: float  # world y of its floor
    ceiling: float  # world y of its ceiling
    face_top: float  # its inner faces reach this high (the keep: the next floor)
    floor_holes: list[Rect] = field(default_factory=list)
    ceiling_holes: list[Rect] = field(default_factory=list)
    floor_mat: str = "ashlar"
    ceiling_mat: str = "plaster"
    wall_mat: str = "plaster"
    beams: bool = True
    ground: float | None = None  # a ground storey: its floor slab down to here
    spec: dict[str, Any] = field(default_factory=dict)


@dataclass
class InsidePlan:
    outputs: list[Output] = field(default_factory=list)
    vobs: list[dict[str, Any]] = field(default_factory=list)
    points: list[dict[str, Any]] = field(default_factory=list)
    edges: list[list[str]] = field(default_factory=list)
    freepoints: list[dict[str, Any]] = field(default_factory=list)
    zones: list[dict[str, Any]] = field(default_factory=list)
    rooms: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def point(self, name: str, x: float, y: float, z: float, d: Pt | None = None) -> str:
        if any(p["name"] == name for p in self.points):
            raise BurgError(f"castle inside: waypoint {name} twice")
        p: dict[str, Any] = {"name": name, "pos": [_r(x), _r(y), _r(z)]}
        if d is not None:
            ux, uz = _unit(d)
            p["dir"] = [_r(ux), 0.0, _r(uz)]
        self.points.append(p)
        return name

    def edge(self, a: str, b: str) -> None:
        self.edges.append([a, b])

    def chain(self, names: Sequence[str]) -> None:
        for a, b in zip(names, names[1:], strict=False):
            self.edge(a, b)

    def fp(self, typ: str, room: str, x: float, y: float, z: float, d: Pt) -> None:
        key = f"FP:{typ}:{room}"
        self.counts[key] = self.counts.get(key, 0) + 1
        ux, uz = _unit(d)
        self.freepoints.append(
            {
                "name": f"FP_{typ}_BURG_{room}_{self.counts[key]:02d}",
                "pos": [_r(x), _r(y), _r(z)],
                "dir": [_r(ux), 0.0, _r(uz)],
            }
        )

    def name(self, prefix: str, room: str, kind: str) -> str:
        key = f"{prefix}:{room}:{kind}"
        self.counts[key] = self.counts.get(key, 0) + 1
        return f"{prefix}_BURG_{room}_{kind.upper()}_{self.counts[key]}"

    def vob(
        self,
        typ: str,
        name: str,
        pos: Sequence[float],
        front: Pt,
        mesh: str | None = None,
        components: dict[str, Any] | None = None,
        rot: list[float] | None = None,
    ) -> None:
        if any(v["name"] == name for v in self.vobs):
            raise BurgError(f"castle inside: vob {name} twice")
        v: dict[str, Any] = {
            "key": f"burgvob:{name}",
            "type": typ,
            "name": name,
            "pos": [_r(p) for p in pos],
            "rot": rot or _quat(*front),
        }
        if mesh:
            v["mesh"] = mesh
        if components:
            v["components"] = components
        self.vobs.append(v)


# --- geometry -------------------------------------------------------------------------------


def _face(
    shape: Shape,
    mat: str,
    a: Pt,
    b: Pt,
    inward: Pt,
    y0: float,
    y1: float,
    holes: Sequence[tuple[Pt, Pt, float, float]],
) -> None:
    """A wall face on the line a-b looking ``inward`` from ``y0`` to ``y1`` with holes (their
    ends in world x/z, sill and head)."""
    f = make_frame(a, b, inward, y0)
    ops = []
    for pa, pb, h0, h1 in holes:
        ua = (pa[0] - f.lx) * f.ax + (pa[1] - f.lz) * f.az
        ub = (pb[0] - f.lx) * f.ax + (pb[1] - f.lz) * f.az
        u0, u1 = sorted((ua, ub))
        v0, v1 = max(h0, y0) - y0, min(h1, y1) - y0
        if u1 - u0 > 1e-3 and v1 - v0 > 1e-3:
            ops.append(Opening("window", u0, v0, u1 - u0, v1 - v0))
    _wall(shape.b(mat), f, [(0.0, 0.0), (f.width, 0.0), (f.width, y1 - y0), (0.0, y1 - y0)], ops)


def _flat(shape: Shape, mat: str, r: Rect, y: float, up: bool) -> None:
    x0, z0, x1, z1 = r
    shape.poly(
        mat, [(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)], (0.0, 1.0 if up else -1.0, 0.0)
    )


def flight(
    shape: Shape, mat: str, a: Pt, b: Pt, width: float, y0: float, y1: float, collide: bool = True
) -> int:
    """A straight stair from ``a`` (its foot, the middle of the first step's front) to ``b`` (the
    top step's back), ``y0`` to ``y1``: blocks per step with a sloping underside; collision a
    sloping slab (the ramp under the nosings). Returns the steps."""
    ux, uz = b[0] - a[0], b[1] - a[1]
    length = math.hypot(ux, uz)
    ux, uz = ux / length, uz / length
    nx, nz = -uz, ux
    n = max(1, math.ceil((y1 - y0) / STEP_M - 1e-6))
    run, rise = length / n, (y1 - y0) / n
    hw = width / 2
    for i in range(n):
        c = (a[0] + ux * run * (i + 0.5), a[1] + uz * run * (i + 0.5))
        top = y0 + rise * (i + 1)
        shape.obox(mat, c, (ux, uz), run / 2, hw, top - rise - 0.04, top)
    # the underside: one sloping face
    lo = [(a[0] + nx * s * hw, y0 - 0.04, a[1] + nz * s * hw) for s in (-1, 1)]
    hi = [(b[0] + nx * s * hw, y1 - rise - 0.04, b[1] + nz * s * hw) for s in (1, -1)]
    shape.poly(mat, [*lo, *hi], (-ux * 0.3, -1.0, -uz * 0.3))
    if collide:
        ring = [
            (a[0] - nx * hw, a[1] - nz * hw),
            (a[0] + nx * hw, a[1] + nz * hw),
            (b[0] + nx * hw, b[1] + nz * hw),
            (b[0] - nx * hw, b[1] - nz * hw),
        ]
        ys = [y0, y0, y1, y1]
        shape.prism(
            [(p[0], y - SLAB_M, p[1]) for p, y in zip(ring, ys, strict=True)],
            [(p[0], y, p[1]) for p, y in zip(ring, ys, strict=True)],
        )
    return n


def railing(
    shape: Shape, a: Pt, b: Pt, ya: float, yb: float | None = None, collide: bool = True
) -> None:
    """A wooden railing from ``a`` to ``b`` (its foot at ``ya``, at ``yb`` at b: along a stair):
    posts about every 1.2 m, a top and a middle rail; collision a thin body."""
    yb = ya if yb is None else yb
    length = math.dist(a, b)
    if length < 0.05:
        return
    ux, uz = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    n = max(1, round(length / 1.2))
    for i in range(n + 1):
        t = i / n
        p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        y = ya + (yb - ya) * t
        shape.obox("timber", p, (ux, uz), 0.04, 0.04, y, y + RAIL_M)
    for h, th in ((RAIL_M - 0.06, 0.05), (RAIL_M * 0.5, 0.035)):
        nx, nz = -uz * th, ux * th
        pts = [
            (a[0] + nx, ya + h, a[1] + nz),
            (b[0] + nx, yb + h, b[1] + nz),
            (b[0] + nx, yb + h + 0.06, b[1] + nz),
            (a[0] + nx, ya + h + 0.06, a[1] + nz),
        ]
        shape.poly("timber", pts, (-uz, 0.0, ux))
        shape.poly("timber", [(p[0] - 2 * nx, p[1], p[2] - 2 * nz) for p in pts], (uz, 0.0, -ux))
        top = [
            (a[0] + nx, ya + h + 0.06, a[1] + nz),
            (b[0] + nx, yb + h + 0.06, b[1] + nz),
            (b[0] - nx, yb + h + 0.06, b[1] - nz),
            (a[0] - nx, ya + h + 0.06, a[1] - nz),
        ]
        shape.poly("timber", top, (0.0, 1.0, 0.0))
    if collide:
        nx, nz = -uz * 0.05, ux * 0.05
        ring = [
            (a[0] - nx, a[1] - nz),
            (a[0] + nx, a[1] + nz),
            (b[0] + nx, b[1] + nz),
            (b[0] - nx, b[1] - nz),
        ]
        ys = [ya, ya, yb, yb]
        shape.prism(
            [(p[0], y, p[1]) for p, y in zip(ring, ys, strict=True)],
            [(p[0], y + RAIL_M + 0.05, p[1]) for p, y in zip(ring, ys, strict=True)],
        )


def _hole_edges(shape: Shape, mat: str, hole: Rect, y: float, room: Rect) -> None:
    """The edge of a floor slab round a hole (the faces looking into the hole), not along the
    room's walls."""
    x0, z0, x1, z1 = hole
    rx0, rz0, rx1, rz1 = room
    for a, b, want in (
        ((x0, z0), (x1, z0), (0.0, 1.0)),
        ((x0, z1), (x1, z1), (0.0, -1.0)),
        ((x0, z0), (x0, z1), (1.0, 0.0)),
        ((x1, z0), (x1, z1), (-1.0, 0.0)),
    ):
        on_wall = (a[1] == b[1] and a[1] in (rz0, rz1)) or (a[0] == b[0] and a[0] in (rx0, rx1))
        if on_wall:
            continue
        shape.poly(
            mat,
            [(a[0], y - SLAB_M, a[1]), (b[0], y - SLAB_M, b[1]), (b[0], y, b[1]), (a[0], y, a[1])],
            (want[0], 0.0, want[1]),
        )


def room_shell(
    shape: Shape,
    room: Room,
    openings: Sequence[WOpen],
    passages: Sequence[tuple[str, Pt, Pt, float, float]],
) -> None:
    """Floor, ceiling with beams and the four inner faces of ``room``; holes for the outer walls'
    openings and the passages (side, ends, sill, head)."""
    x0, z0, x1, z1 = room.rect
    for r in rects_minus(room.rect, room.floor_holes):
        _flat(shape, room.floor_mat, r, room.floor, True)
        if room.ground is not None:
            shape.body_box((r[0], room.ground, r[1]), (r[2], room.floor, r[3]))
        else:
            shape.body_box((r[0], room.floor - SLAB_M, r[1]), (r[2], room.floor, r[3]))
    for h in room.floor_holes:
        _hole_edges(shape, room.floor_mat, h, room.floor, room.rect)
    for r in rects_minus(room.rect, room.ceiling_holes):
        _flat(shape, room.ceiling_mat, r, room.ceiling, False)
    if room.beams:
        n = max(1, round((x1 - x0) / 1.1))
        for i in range(n):
            bx = x0 + (x1 - x0) * (i + 0.5) / n
            spans = [(z0, z1)]
            for h in room.ceiling_holes:
                if h[0] - 0.12 < bx < h[2] + 0.12:
                    spans = [
                        s
                        for sp in spans
                        for s in ((sp[0], min(sp[1], h[1])), (max(sp[0], h[3]), sp[1]))
                        if s[1] - s[0] > 0.3
                    ]
            for sa, sb in spans:
                shape.box(
                    "timber",
                    (bx - 0.12, room.ceiling - 0.26, sa),
                    (bx + 0.12, room.ceiling, sb),
                    "xXy",
                )
    sides = {
        "n": ((x0, z0), (x1, z0)),
        "s": ((x0, z1), (x1, z1)),
        "w": ((x0, z0), (x0, z1)),
        "e": ((x1, z0), (x1, z1)),
    }
    outward = {"n": (0.0, -1.0), "s": (0.0, 1.0), "w": (-1.0, 0.0), "e": (1.0, 0.0)}
    for key, (a, b) in sides.items():
        holes = []
        for w in openings:
            if w.normal != outward[key]:
                continue
            # the opening on this face: its ends moved in by the wall, inside the room's stretch
            pa = (w.a[0] - w.normal[0] * w.depth, w.a[1] - w.normal[1] * w.depth)
            pb = (w.b[0] - w.normal[0] * w.depth, w.b[1] - w.normal[1] * w.depth)
            on = abs(pa[1] - a[1]) < 0.05 if key in "ns" else abs(pa[0] - a[0]) < 0.05
            if not on:
                continue
            if key in "ns" and (max(pa[0], pb[0]) <= x0 or min(pa[0], pb[0]) >= x1):
                continue
            if key in "we" and (max(pa[1], pb[1]) <= z0 or min(pa[1], pb[1]) >= z1):
                continue
            if w.y1 <= room.floor or w.y0 >= room.face_top:
                continue
            holes.append((pa, pb, w.y0, w.y1))
        holes += [(pa, pb, h0, h1) for s, pa, pb, h0, h1 in passages if s == key]
        _face(shape, room.wall_mat, a, b, SIDES[key], room.floor, room.face_top, holes)


def partition(
    shape: Shape,
    xa: float,
    xb: float,
    z0: float,
    z1: float,
    y0: float,
    y1: float,
    doors: Sequence[tuple[float, float, float]],
    mat: str,
    floor_mat: str,
    upper: bool,
) -> None:
    """The partition between two rooms (x ``xa`` .. ``xb``): its passages' reveals (``doors``:
    z0, z1, height), the floor under it, its collision."""
    for pz0, pz1, h in doors:
        top = y0 + h
        shape.poly(
            mat, [(xa, top, pz0), (xb, top, pz0), (xb, top, pz1), (xa, top, pz1)], (0.0, -1.0, 0.0)
        )
        for pz, want in ((pz0, 1.0), (pz1, -1.0)):
            shape.poly(
                mat, [(xa, y0, pz), (xb, y0, pz), (xb, top, pz), (xa, top, pz)], (0.0, 0.0, want)
            )
        _flat(shape, floor_mat, (xa, pz0, xb, pz1), y0, True)
    if upper:
        shape.body_box((xa, y0 - SLAB_M, z0), (xb, y0, z1))
    slab(shape, (xa, y0, z0), (xb, y1, z1), [(a, b, y0, y0 + h) for a, b, h in doors], False)


# --- things in a room -----------------------------------------------------------------------


class Furnisher:
    """Places a room's things (data ``items``) as vobs, their lights and freepoints."""

    def __init__(self, plan: InsidePlan) -> None:
        self.plan = plan

    def place(self, it: dict[str, Any], room: Room) -> tuple[Pt, Pt, str, str]:
        what = str(it["what"])
        kind, _, model = what.partition(":")
        if kind == "table":
            model = "table"
        elif kind == "light":
            model = {"lantern": "lantern", "torch": "wall_torch"}[model]
        elif kind in ("arms", "lever"):
            model = kind
        if "wall" in it:
            side = str(it["wall"])
            if side not in SIDES:
                raise BurgError(f"{room.name}: wall {side!r}")
            x0, z0, x1, z1 = room.rect
            n = SIDES[side]
            along = float(it["along"])
            line = {"n": (along, z0), "s": (along, z1), "w": (x0, along), "e": (x1, along)}[side]
            depth = 0.0 if model in ON_WALL else SIZE.get(model, (0.5, 0.5))[1] / 2 + WALL_GAP_M
            if model in BOARDS:  # their cloth or board lies behind the origin: off the wall
                depth = BOARD_OFF_M
            elif model in HANGING:  # hung from the ceiling, out from the wall (as in the houses)
                depth = HANG_OUT_M
            c = (line[0] + n[0] * depth, line[1] + n[1] * depth)
            front = n
        else:
            c = (float(it["at"][0]), float(it["at"][1]))
            front = _unit(it.get("face", (0.0, 1.0)))
        x0, z0, x1, z1 = room.rect
        if not (x0 - 0.01 <= c[0] <= x1 + 0.01 and z0 - 0.01 <= c[1] <= z1 + 0.01):
            raise BurgError(f"{room.name}: {what} at {c} is outside the room")
        return c, front, kind, model

    def furnish(self, room: Room, items: Sequence[dict[str, Any]], rm: str) -> int:
        """Returns the lights set."""
        lights = 0
        y = room.floor
        for it in items:
            c, front, kind, model = self.place(it, room)
            if kind == "fp":
                self.plan.fp(model, rm, c[0], y, c[1], front)
                continue
            if kind == "table":
                lights += self.table(rm, c, front, y, bool(it.get("candle", True)))
            elif kind == "mob":
                self.plan.vob(
                    "mob",
                    self.plan.name("MOB", rm, model),
                    (c[0], y, c[1]),
                    front,
                    mesh=f"mobs/{model}.glb",
                    components={"mob": {"definition": model}},
                )
            elif kind == "prop":
                h = y + float(it.get("y", 0.0))
                if model in HANGING:
                    h = room.ceiling
                self.plan.vob(
                    "mesh",
                    self.plan.name("PROP", rm, model),
                    (c[0], h, c[1]),
                    front,
                    mesh=f"props/{model}.glb",
                )
                if model == "weapon_board":  # the weapons on its pegs, as in the houses
                    self.weapons(rm, c, front, y)
                if model in ("hearth", "oven"):
                    self.light(rm, "hearth", c, front, (0.0, 0.9, 0.1), y)
                    lights += 1
                if it.get("light"):
                    top = CANDLE_TOP + 0.1 if it["light"] == "candle" else 0.3
                    self.light(rm, str(it["light"]), c, front, (0.0, top, 0.0), h)
                    lights += 1
            elif kind == "light":
                self.plan.vob(
                    "mesh",
                    self.plan.name("PROP", rm, model),
                    (c[0], y, c[1]),
                    front,
                    mesh=f"props/{model}.glb",
                )
                at = (0.0, LANTERN_Y, 0.2) if model == "lantern" else (0.0, 1.95, 0.25)
                self.light(rm, "lantern" if model == "lantern" else "torch", c, front, at, y)
                lights += 1
            elif kind == "arms":
                h = y + float(it.get("y", 2.6))
                self.plan.vob(
                    "mesh",
                    self.plan.name("WAPPEN", rm, "arms"),
                    (c[0] + front[0] * 0.03, h, c[1] + front[1] * 0.03),
                    front,
                    mesh="@wappen",
                )
            elif kind == "lever":
                comp = {
                    "definition": "lever",
                    "targets": list(it["targets"]),
                    "action": str(it.get("action", "toggle")),
                }
                self.plan.vob(
                    "mob",
                    str(it["name"]),
                    (c[0], y, c[1]),
                    front,
                    mesh=LEVER,
                    components={"mob": comp},
                )
            else:
                raise BurgError(f"{room.name}: unknown {it['what']!r}")
            if it.get("fp"):
                typ = str(it["fp"])
                d = SIZE.get(model, (0.5, 0.5))[1] / 2 + FP_GAP.get(typ, 0.5)
                if model in ON_WALL:
                    d = FP_GAP.get(typ, 0.5)
                self.plan.fp(
                    typ, rm, c[0] + front[0] * d, y, c[1] + front[1] * d, (-front[0], -front[1])
                )
        return lights

    def weapons(self, rm: str, c: Pt, front: Pt, y: float) -> None:
        """Swords and an axe hanging blade down from the weapon board's pegs (uses.inside)."""
        from gothar_worldgen.mobs import WEAPON_ITEMS, WEAPON_PEGS
        from gothar_worldgen.uses.inside import _matrix_quat

        nx, nz = front
        ux, uz = nz, -nx
        # columns: item X -> (nx, 0, nz), item Y -> (0, -1, 0), item Z -> (ux, 0, uz)
        rot = _matrix_quat(((nx, 0.0, ux), (0.0, -1.0, 0.0), (nz, 0.0, uz)))
        for (px, py), item in zip(WEAPON_PEGS, WEAPON_ITEMS, strict=True):
            pos = (c[0] + ux * px + nx * 0.03, y + py, c[1] + uz * px + nz * 0.03)
            self.plan.vob("mesh", self.plan.name("PROP", rm, "waffe"), pos, front, mesh=item,
                          rot=rot)  # fmt: skip

    def light(
        self, rm: str, kind: str, c: Pt, front: Pt, at: tuple[float, float, float], y: float
    ) -> None:
        fx, fz = front
        rx, rz = fz, -fx
        pos = (c[0] + rx * at[0] + fx * at[2], y + at[1], c[1] + rz * at[0] + fz * at[2])
        word = {
            "hearth": "HERD",
            "candle": "KERZE",
            "lantern": "LATERNE",
            "torch": "FACKEL",
            "window": "FENSTER",
        }[kind]
        self.plan.vob(
            "light",
            self.plan.name("LIGHT", rm, word),
            pos,
            front,
            components={"light": dict(LIGHTS[kind])},
        )

    def table(self, rm: str, c: Pt, n: Pt, y: float, candle: bool) -> int:
        """A table along the axis across ``n`` with a bench on either side, set: a rug, the
        tableware, mugs, bread and an apple, a candle."""
        ax = (abs(n[1]), abs(n[0]))
        self.plan.vob(
            "mob",
            self.plan.name("MOB", rm, "table"),
            (c[0], y, c[1]),
            n,
            mesh="mobs/table.glb",
            components={"mob": {"definition": "table"}},
        )
        for sgn in (1.0, -1.0):
            bc = (c[0] + n[0] * BENCH_OFF_M * sgn, c[1] + n[1] * BENCH_OFF_M * sgn)
            self.plan.vob(
                "mob",
                self.plan.name("MOB", rm, "bench"),
                (bc[0], y, bc[1]),
                (n[0] * sgn, n[1] * sgn),
                mesh="mobs/bench.glb",
                components={"mob": {"definition": "bench"}},
            )
        top = y + 0.75
        self.plan.vob(
            "mesh", self.plan.name("PROP", rm, "rug"), (c[0], y, c[1]), n, mesh="props/rug.glb"
        )
        self.plan.vob(
            "mesh",
            self.plan.name("PROP", rm, "tableware"),
            (c[0], top, c[1]),
            n,
            mesh="props/tableware.glb",
        )
        k = self.plan.counts.get(f"TISCH:{rm}", 0) + 1
        self.plan.counts[f"TISCH:{rm}"] = k
        for j, (item, along, across, up, rot) in enumerate(TABLE_ITEMS):
            x = c[0] + ax[0] * along + n[0] * across
            z = c[1] + ax[1] * along + n[1] * across
            self.plan.vob(
                "mesh", f"PROP_BURG_{rm}_TISCH_{k}_{j + 1}", (x, top + up, z), n, mesh=item, rot=rot
            )
        if not candle:
            return 0
        sc = (c[0] + ax[0] * 0.05, c[1] + ax[1] * 0.05)
        self.plan.vob(
            "mesh",
            self.plan.name("PROP", rm, "candlestick"),
            (sc[0], top, sc[1]),
            n,
            mesh="props/candlestick.glb",
        )
        self.light(rm, "candle", sc, n, (0.0, CANDLE_TOP + 0.1, 0.0), top)
        return 1

    def windows(self, rm: str, room: Room, openings: Sequence[WOpen], count: int) -> int:
        """Daylight at up to ``count`` of the room's windows (the nearest to its middle first)."""
        x0, z0, x1, z1 = room.rect
        mid = ((x0 + x1) / 2, (z0 + z1) / 2)
        found = []
        for w in openings:
            if w.kind != "window" or w.y0 < room.floor or w.y1 > room.face_top:
                continue
            cx, cz = (w.a[0] + w.b[0]) / 2, (w.a[1] + w.b[1]) / 2
            d = w.depth + WINDOW_IN_M
            px, pz = cx - w.normal[0] * d, cz - w.normal[1] * d
            if x0 < px < x1 and z0 < pz < z1:
                found.append((math.dist((px, pz), mid), (px, pz), w))
        found.sort(key=lambda f: (round(f[0], 3), f[1]))
        for _, (px, pz), w in found[:count]:
            n = (-w.normal[0], -w.normal[1])
            self.light(rm, "window", (px, pz), n, (0.0, 0.0, 0.0), (w.y0 + w.y1) / 2)
        return min(count, len(found))


def room_points(
    plan: InsidePlan,
    room: str,
    wps: Sequence[Sequence[float]],
    y: float,
) -> list[str]:
    """The room's points ``WP_BURG_<RAUM>``, ``..._2`` ...: each tied to the one before, or to
    the one its third value names (an index)."""
    names: list[str] = []
    for i, wp in enumerate(wps):
        nm = f"WP_BURG_{room}" if i == 0 else f"WP_BURG_{room}_{i + 1}"
        names.append(plan.point(nm, float(wp[0]), y, float(wp[1])))
        if i > 0:
            plan.edge(names[int(wp[2])] if len(wp) > 2 else names[i - 1], nm)
    return names


def court_points(plan: InsidePlan, spec: Sequence[dict[str, Any]], level: float) -> None:
    """Extra points in the court (``inside.courtPoints``: name, at, links, ``dir`` the view)."""
    for c in spec:
        d = (float(c["dir"][0]), float(c["dir"][1])) if c.get("dir") else None
        nm = plan.point(str(c["name"]), float(c["at"][0]), level, float(c["at"][1]), d)
        for other in c.get("links", []):
            plan.edge(str(other), nm)


def room_zone(plan: InsidePlan, room: Room) -> None:
    from gothar_worldgen.uses.zones import room_boxes

    x0, z0, x1, z1 = room.rect
    top = room.face_top if room.face_top > room.ceiling + 0.01 else room.ceiling
    boxes = room_boxes(
        f"LEO_BURG_{room.name}_INNEN", [(x0, z0), (x1, z0), (x1, z1), (x0, z1)], room.floor, top
    )
    if room.spec.get("daylight") is not None:
        boxes = [{**b, "daylight": float(room.spec["daylight"])} for b in boxes]
    plan.zones += boxes


# --- halls ----------------------------------------------------------------------------------


def hall_enter(hall: Hall, spec: dict[str, Any], level: float) -> Enter:
    storeys = spec["storeys"]
    spans = [(level + float(s["floorM"]), level + float(s["ceilingM"])) for s in storeys]
    return Enter(float(spec["wallM"]), spans, spans[-1][1])


def _door(
    plan: InsidePlan,
    name: str,
    w: WOpen,
    opened: bool,
    wall_in: float | None = None,
    definition: str = "door",
) -> None:
    """A door mob in the opening ``w``: the hinge at one jamb ``DOOR_INSET_M`` inside the outer
    face (``wall_in``: inside a partition's face), the blade along the model's +X across the
    opening, its front (+Z) out."""
    nx, nz = w.normal
    xdir = (nz, -nx)  # the model's +X in the world for that turn
    hinge = w.a if (w.b[0] - w.a[0]) * xdir[0] + (w.b[1] - w.a[1]) * xdir[1] > 0 else w.b
    width = math.dist(w.a, w.b)
    off = (width - DOOR_W_M) / 2
    inset = DOOR_INSET_M if wall_in is None else wall_in
    pos = (hinge[0] + xdir[0] * off - nx * inset, w.y0, hinge[1] + xdir[1] * off - nz * inset)
    mob: dict[str, Any] = {"definition": definition}  # a script instance (lock, key) or the type
    if opened:
        mob["open"] = True
    plan.vob("mob", name, pos, (nx, nz), mesh="mobs/door.glb", components={"mob": mob})


def build_hall_inside(
    plan: InsidePlan, hall: Hall, spec: dict[str, Any], level: float, openings: Sequence[WOpen]
) -> None:
    """The rooms of one hall (``inside.halls.<hall>``) into ``plan``."""
    t = float(spec["wallM"])
    _, hz0, _, hz1 = hall.rect
    iz0, iz1 = hz0 + t, hz1 - t
    fur = Furnisher(plan)
    storeys = spec["storeys"]
    door_wp: dict[str, str] = {}  # room -> its point behind the outer door
    room_of: dict[tuple[int, str], Room] = {}
    for si, st in enumerate(storeys):
        floor = level + float(st["floorM"])
        ceiling = level + float(st["ceilingM"])
        upper = si > 0
        rooms_spec = st["rooms"]
        holes_here = [tuple(h["rect"]) for h in spec.get("holes", []) if h["storey"] == si]
        holes_above = [tuple(h["rect"]) for h in spec.get("holes", []) if h["storey"] == si + 1]
        rooms: list[Room] = []
        for rs in rooms_spec:
            xa, xb = (float(v) for v in rs["x"])
            rect = (xa, iz0, xb, iz1)
            room = Room(
                str(rs["name"]),
                rect,
                floor,
                ceiling,
                ceiling,
                floor_holes=[h for h in holes_here if h[0] < xb and h[2] > xa],  # type: ignore[misc]
                ceiling_holes=[h for h in holes_above if h[0] < xb and h[2] > xa],  # type: ignore[misc]
                floor_mat=str(st.get("floor", "ashlar")),
                wall_mat=str(spec.get("wallMat", "plaster")),
                ground=None if upper else level - 0.5,
                spec=rs,
            )
            rooms.append(room)
            room_of[(si, room.name)] = room
        # passages between neighbours
        passages: dict[str, list[tuple[str, Pt, Pt, float, float]]] = {r.name: [] for r in rooms}
        part_doors: dict[int, list[tuple[float, float, float]]] = {}
        for ps in st.get("passages", []):
            px, pz = float(ps["x"]), float(ps["z"])
            pw, ph = float(ps.get("w", 1.2)), float(ps.get("h", 2.3))
            k = next(
                (
                    i
                    for i in range(len(rooms) - 1)
                    if rooms[i].rect[2] - 0.01 <= px <= rooms[i + 1].rect[0] + 0.01
                ),
                None,
            )
            if k is None:
                raise BurgError(f"{hall.key}: passage at x {px} is in no partition")
            west, east = rooms[k], rooms[k + 1]
            z0p, z1p = pz - pw / 2, pz + pw / 2
            passages[west.name].append(
                ("e", (west.rect[2], z0p), (west.rect[2], z1p), floor, floor + ph)
            )
            passages[east.name].append(
                ("w", (east.rect[0], z0p), (east.rect[0], z1p), floor, floor + ph)
            )
            part_doors.setdefault(k, []).append((z0p, z1p, ph))
            wp = plan.point(f"WP_BURG_{west.name}_{east.name}", px, floor, pz)
            plan.edge(f"WP_BURG_{west.name}", wp)
            plan.edge(wp, f"WP_BURG_{east.name}")
            if ps.get("door"):
                w = WOpen(
                    "door",
                    (east.rect[0], z0p),
                    (east.rect[0], z1p),
                    floor,
                    floor + 2.1,
                    (1.0, 0.0) if ps.get("front", "e") == "e" else (-1.0, 0.0),
                    0.0,
                )
                if w.normal[0] < 0:
                    w = WOpen(
                        "door",
                        (west.rect[2], z0p),
                        (west.rect[2], z1p),
                        floor,
                        floor + 2.1,
                        (-1.0, 0.0),
                        0.0,
                    )
                _door(plan, str(ps["door"]), w, bool(ps.get("open", False)), 0.05)
        for k, room in enumerate(rooms):
            shape = Shape(
                ((room.rect[0] + room.rect[2]) / 2, room.floor, (room.rect[1] + room.rect[3]) / 2)
            )
            mine = [w for w in openings if room.floor - 0.01 <= w.y0 < room.ceiling]
            room_shell(shape, room, mine, passages[room.name])
            if k < len(rooms) - 1:
                nxt = rooms[k + 1]
                partition(
                    shape,
                    room.rect[2],
                    nxt.rect[0],
                    iz0,
                    iz1,
                    room.floor,
                    room.ceiling,
                    part_doors.get(k, []),
                    room.wall_mat,
                    room.floor_mat,
                    upper,
                )
            for sp in spec.get("stairs", []):
                a = (float(sp["from"][0]), float(sp["from"][1]))
                b = (float(sp["to"][0]), float(sp["to"][1]))
                if sp["storey"] == si and room.rect[0] <= a[0] <= room.rect[2]:
                    top = level + float(storeys[si + 1]["floorM"])
                    flight(
                        shape,
                        str(sp.get("mat", "boards")),
                        a,
                        b,
                        float(sp["width"]),
                        room.floor,
                        top,
                    )
            for rl in spec.get("railings", []):
                if rl["storey"] == si:
                    a = (float(rl["from"][0]), float(rl["from"][1]))
                    b = (float(rl["to"][0]), float(rl["to"][1]))
                    if room.rect[0] - 0.01 <= a[0] <= room.rect[2] + 0.01:
                        railing(shape, a, b, room.floor)
            plan.outputs.append(Output(f"raum_{room.name.lower()}", "room", [shape]))
            plan.rooms.append(room.name)
            # waypoints of the room
            wps = room.spec.get("wp") or [
                [(room.rect[0] + room.rect[2]) / 2, (room.rect[1] + room.rect[3]) / 2]
            ]
            names = room_points(plan, room.name, wps, room.floor)
            lights = fur.furnish(room, room.spec.get("items", []), room.name)
            lights += fur.windows(
                room.name,
                room,
                mine,
                min(int(room.spec.get("windowLights", 1)), ROOM_LIGHTS - lights),
            )
            if lights > ROOM_LIGHTS:
                raise BurgError(f"{room.name}: {lights} lights, at most {ROOM_LIGHTS}")
            room_zone(plan, room)
            door_wp[room.name] = names[0]
    # the outer doors: a door mob, points before and behind it
    name = str(spec.get("tag", hall.key)).upper()
    for w in openings:
        if w.kind != "door":
            continue
        cx, cz = (w.a[0] + w.b[0]) / 2, (w.a[1] + w.b[1]) / 2
        nx, nz = w.normal
        room = next(
            r
            for (si, _), r in room_of.items()
            if si == 0 and r.rect[0] <= cx - nx * (t + 0.5) <= r.rect[2]
        )
        _door(plan, f"MOB_BURG_TUER_{name}", w, bool(spec.get("doorOpen", True)))
        out = plan.point(f"WP_BURG_{name}_TUER", cx + nx * OUT_M, level, cz + nz * OUT_M)
        inn = plan.point(
            f"WP_BURG_{name}_TUER_INNEN", cx - nx * (t + IN_M), room.floor, cz - nz * (t + IN_M)
        )
        plan.chain([str(spec.get("court", COURT_WP)), out, inn, door_wp[room.name]])
    for sp in spec.get("stairs", []):
        a = (float(sp["from"][0]), float(sp["from"][1]))
        b = (float(sp["to"][0]), float(sp["to"][1]))
        si = int(sp["storey"])
        y0 = level + float(storeys[si]["floorM"])
        y1 = level + float(storeys[si + 1]["floorM"])
        u = _unit((b[0] - a[0], b[1] - a[1]))
        foot = plan.point(f"WP_BURG_{name}_TREPPE_UNTEN", a[0] - u[0] * 0.4, y0, a[1] - u[1] * 0.4)
        head = plan.point(f"WP_BURG_{name}_TREPPE_OBEN", b[0] + u[0] * 0.35, y1, b[1] + u[1] * 0.35)
        plan.chain([str(sp["below"]), foot, head, *[str(v) for v in sp["above"]]])


# --- keep -----------------------------------------------------------------------------------


@dataclass
class KeepLayout:
    centre: Pt
    inner: Rect  # the hollow inside the walls
    band: float  # the stair's width along the walls
    floors: list[tuple[str, float]]  # (name, world y of the floor) bottom up; the last the platform

    @property
    def void(self) -> list[Rect]:
        """Where the stairs run (north, east, south bands): no floor there above the bottom."""
        x0, z0, x1, z1 = self.inner
        w = self.band
        return [(x0 + w, z0, x1, z0 + w), (x1 - w, z0 + w, x1, z1 - w), (x0 + w, z1 - w, x1, z1)]


def keep_layout(k: dict[str, Any], level: float) -> KeepLayout:
    ins = k["inside"]
    cx, cz = float(k["center"][0]), float(k["center"][1])
    half = float(k["sizeM"]) / 2 - float(ins["wallM"])
    platform = level + float(k["heightM"]) - 0.8 - 1.2  # burg.build_keep
    floors = [(str(s["name"]), level + float(s["floorM"])) for s in ins["storeys"]]
    floors.append(("WEHRPLATTE", platform))
    return KeepLayout(
        (cx, cz), (cx - half, cz - half, cx + half, cz + half), float(ins.get("bandM", 0.9)), floors
    )


def keep_enter(k: dict[str, Any], level: float) -> Enter:
    lay = keep_layout(k, level)
    spans = [(a[1], b[1]) for a, b in zip(lay.floors, lay.floors[1:], strict=False)]
    return Enter(float(k["inside"]["wallM"]), spans, lay.floors[-1][1], lay.void, True)


def _keep_rails(shape: Shape, lay: KeepLayout, y: float, platform: bool) -> None:
    """Railings round the stairwell on a floor: along the centre square's north, east and south
    edges; on the platform also along the walls' inner lines and over the stair's foot."""
    x0, z0, x1, z1 = lay.inner
    w = lay.band
    cx0, cz0, cx1, cz1 = x0 + w, z0 + w, x1 - w, z1 - w
    c = START_CLEAR_M  # the corners by the landing stay open: the way turns there
    segs = [((cx0 + c, cz0), (cx1, cz0)), ((cx1, cz0), (cx1, cz1)), ((cx1, cz1), (cx0 + c, cz1))]
    if platform:
        segs += [
            ((x0 + w, z0), (x0 + w, z0 + w)),
            ((x0 + w, z0), (x1, z0)),
            ((x1, z0), (x1, z1)),
            ((x1, z1), (x0 + w, z1)),
        ]
    for a, b in segs:
        railing(shape, a, b, y)


def build_keep_inside(
    plan: InsidePlan, k: dict[str, Any], level: float, openings: Sequence[WOpen]
) -> None:
    """The keep's storeys, its stairs, the dungeon with its trapdoor and door, the walk from the
    wall walk to the high entrance."""
    ins = k["inside"]
    lay = keep_layout(k, level)
    x0, z0, x1, z1 = lay.inner
    w = lay.band
    fur = Furnisher(plan)
    storeys = ins["storeys"]
    trap = ins.get("trapdoor")
    trap_rect = None
    if trap:
        tx, tz = float(trap["at"][0]), float(trap["at"][1])  # the hole's middle
        trap_rect = (tx - 1.0, tz - 1.0, tx + 1.0, tz + 1.0)
    wpx = x0 + w / 2  # the landing's line on the west side
    corners = {
        "nw": (x0 + w / 2, z0 + w / 2),
        "ne": (x1 - w / 2, z0 + w / 2),
        "se": (x1 - w / 2, z1 - w / 2),
        "sw": (x0 + w / 2, z1 - w / 2),
    }
    for i, (name, y) in enumerate(lay.floors[:-1]):
        y_next = lay.floors[i + 1][1]
        st = storeys[i]
        has_stair_below = i >= 2  # the dungeon and the store have none beneath them
        has_stair = i >= 1  # from the store up, one stair per storey
        floor_holes = list(lay.void) if has_stair_below else []
        if st.get("trapdoor") and trap_rect is not None:
            floor_holes.append(trap_rect)
        ceil_holes = list(lay.void) if i + 1 >= 2 else []
        if i + 1 < len(storeys) and storeys[i + 1].get("trapdoor") and trap_rect is not None:
            ceil_holes.append(trap_rect)
        room = Room(
            f"BERGFRIED_{name}",
            lay.inner,
            y,
            y_next - SLAB_M,
            y_next,
            floor_holes=floor_holes,
            ceiling_holes=ceil_holes,
            floor_mat=str(st.get("floor", "boards")),
            ceiling_mat="boards",
            wall_mat="stone",
            beams=bool(st.get("beams", True)),
            ground=level - 0.6 if i == 0 else None,
            spec=st,
        )
        shape = Shape(((x0 + x1) / 2, y, (z0 + z1) / 2))
        mine = [o for o in openings if y - 0.01 <= o.y0 < y_next]
        room_shell(shape, room, mine, [])
        if has_stair:
            h = (y_next - y) / 3
            a = corners["nw"]
            # flight A along the north wall, the landing NE, flight B along the east wall,
            # landing SE, flight C along the south wall up to the SW corner of the next floor
            flight(shape, "boards", (x0 + w, a[1]), (x1 - w, a[1]), w, y, y + h)
            _landing(shape, (x1 - w, z0, x1, z0 + w), y + h)
            flight(
                shape,
                "boards",
                (corners["ne"][0], z0 + w),
                (corners["ne"][0], z1 - w),
                w,
                y + h,
                y + 2 * h,
            )
            _landing(shape, (x1 - w, z1 - w, x1, z1), y + 2 * h)
            flight(
                shape,
                "boards",
                (x1 - w, corners["se"][1]),
                (x0 + w, corners["se"][1]),
                w,
                y + 2 * h,
                y_next,
            )
            # railings on the flights' open sides (the stairwell)
            # (clear of the corners, where the way turns onto the next flight)
            run = x1 - x0 - 2 * w
            c, e = CORNER_CLEAR_M, START_CLEAR_M
            railing(
                shape,
                (x0 + w + e, z0 + w),
                (x1 - w - c, z0 + w),
                y + e * h / run,
                y + h - c * h / run,
            )
            railing(
                shape,
                (x1 - w, z0 + w + c),
                (x1 - w, z1 - w - c),
                y + h + c * h / run,
                y + 2 * h - c * h / run,
            )
            railing(
                shape,
                (x1 - w - c, z1 - w),
                (x0 + w + e, z1 - w),
                y + 2 * h + c * h / run,
                y_next - e * h / run,
            )
        if i >= 2:
            _keep_rails(shape, lay, y, False)
        plan.outputs.append(Output(f"raum_bergfried_{name.lower()}", "room", [shape]))
        plan.rooms.append(room.name)
        # waypoints: the room's point, the landing's middle, the stair's corners
        rm = room.name
        wp_room = st.get("wp", [(x0 + x1) / 2, (z0 + z1) / 2])
        if isinstance(wp_room[0], list):  # more points, chained as in the halls' rooms
            main = room_points(plan, rm, wp_room, y)[0]
        else:
            main = plan.point(f"WP_BURG_{rm}", float(wp_room[0]), y, float(wp_room[1]))
        west = plan.point(f"WP_BURG_{rm}_WEST", wpx, y, (z0 + z1) / 2)
        plan.edge(main, west)
        if has_stair:
            h = (y_next - y) / 3
            nw = plan.point(f"WP_BURG_{rm}_TREPPE_1", *_xyz(corners["nw"], y))
            ne = plan.point(f"WP_BURG_{rm}_TREPPE_2", *_xyz(corners["ne"], y + h))
            se = plan.point(f"WP_BURG_{rm}_TREPPE_3", *_xyz(corners["se"], y + 2 * h))
            plan.chain([west, nw, ne, se])
        lights = fur.furnish(room, st.get("items", []), rm)
        if lights > ROOM_LIGHTS:
            raise BurgError(f"{rm}: {lights} lights, at most {ROOM_LIGHTS}")
        room_zone(plan, room)
        if st.get("trapdoor") and trap is not None:
            # hinged on the west edge (the leaf hangs there when open, clear of the way from
            # the dungeon's door)
            plan.vob(
                "mesh",
                str(trap["name"]),
                (trap_rect[0], y, trap_rect[1] + 1.0),  # type: ignore[index]
                (1.0, 0.0),
                mesh=TRAPDOOR,
                components={"mover": dict(TRAPDOOR_MOVER)},
            )
            plan.vobs[-1]["category"] = "gameplay"
    _keep_heads(plan, lay)
    # the platform: its railings and point
    platform_y = lay.floors[-1][1]
    top = Shape(((x0 + x1) / 2, platform_y, (z0 + z1) / 2))
    _keep_rails(top, lay, platform_y, True)
    plan.outputs.append(Output("raum_bergfried_wehrplatte", "room", [top]))
    wp_top = plan.point("WP_BURG_BERGFRIED_WEHRPLATTE", (x0 + x1) / 2, platform_y, (z0 + z1) / 2)
    plan.edge(
        wp_top, plan.point("WP_BURG_BERGFRIED_WEHRPLATTE_WEST", wpx, platform_y, (z0 + z1) / 2)
    )
    for p in ins.get("platformFp", []):
        plan.fp(
            str(p["type"]),
            "BERGFRIED_WEHRPLATTE",
            float(p["at"][0]),
            platform_y,
            float(p["at"][1]),
            _unit(p["face"]),
        )
    _keep_doors(plan, k, lay, level, openings)


def _xyz(p: Pt, y: float) -> tuple[float, float, float]:
    return p[0], y, p[1]


def _keep_heads(plan: InsidePlan, lay: KeepLayout) -> None:
    """Each stair's last point (SE corner) to the SW corner of the floor above, then to that
    floor's landing."""
    x0, z0, x1, z1 = lay.inner
    w = lay.band
    for i in range(1, len(lay.floors) - 1):
        name, _ = lay.floors[i]
        above, y_above = lay.floors[i + 1]
        se = f"WP_BURG_BERGFRIED_{name}_TREPPE_3"
        sw = plan.point(f"WP_BURG_BERGFRIED_{above}_ANKUNFT", x0 + w, y_above, z1 - w / 2)
        plan.chain([se, sw, f"WP_BURG_BERGFRIED_{above}_WEST"])


def _landing(shape: Shape, r: Rect, y: float) -> None:
    shape.box("boards", (r[0], y - 0.12, r[1]), (r[2], y, r[3]), "xXzZyY")
    shape.body_box((r[0], y - SLAB_M, r[1]), (r[2], y, r[3]))


def _keep_doors(
    plan: InsidePlan, k: dict[str, Any], lay: KeepLayout, level: float, openings: Sequence[WOpen]
) -> None:
    """The high entrance (open) and the dungeon's door (closed), their points."""
    ins = k["inside"]
    x0, z0, x1, z1 = lay.inner
    t = float(ins["wallM"])
    for w in openings:
        if w.kind != "door":
            continue
        cx, cz = (w.a[0] + w.b[0]) / 2, (w.a[1] + w.b[1]) / 2
        nx, nz = w.normal
        if w.y0 < level + 1.0:  # the dungeon's door at the court
            _door(
                plan,
                "MOB_BURG_TUER_VERLIES",
                w,
                False,
                definition=str(ins.get("verliesDoor", "door")),
            )
            out = plan.point(
                "WP_BURG_BERGFRIED_VERLIES_TUER", cx + nx * OUT_M, level, cz + nz * OUT_M
            )
            inn = plan.point(
                "WP_BURG_BERGFRIED_VERLIES_TUER_INNEN",
                cx - nx * (t + 0.7),
                level,
                cz - nz * (t + 0.7),
            )
            plan.chain(
                [str(ins.get("verliesFrom", COURT_WP)), out, inn, "WP_BURG_BERGFRIED_VERLIES"]
            )
        else:  # the high entrance from the landing
            _door(plan, "MOB_BURG_TUER_BERGFRIED", w, True)
            land = plan.point("WP_BURG_BERGFRIED_AUSTRITT", cx + nx * 0.8, w.y0, cz + nz * 0.8)
            door = plan.point(
                "WP_BURG_BERGFRIED_EINGANG_TUER", cx - nx * t / 2, w.y0, cz - nz * t / 2
            )
            name = next(n for n, y in lay.floors if abs(y - w.y0) < 0.05)
            plan.chain([land, door, f"WP_BURG_BERGFRIED_{name}_WEST"])


def build_gallery(plan: InsidePlan, k: dict[str, Any], level: float, walk_y: float) -> None:
    """The wooden walk from the wall walk along the keep's south face, then a short stair along
    its west face up to the landing of the high entrance (``inside.gallery``)."""
    g = k["inside"]["gallery"]
    cx, cz = float(k["center"][0]), float(k["center"][1])
    h = float(k["sizeM"]) / 2
    kx0, kz1 = cx - h, cz + h  # the keep's west and south faces
    width = float(g.get("widthM", 1.3))
    east = float(g["eastX"])  # where it meets the wall walk
    y = walk_y
    door_y = level + float(k["entranceM"])
    land_z = cz + 1.4  # the landing's south edge (burg.build_keep: half width 1.4)
    wx0 = kx0 - float(g.get("stairW", 1.4))  # the stair's outer side
    outs: list[Shape] = []
    for lod in (0, 1):
        s = Shape((cx, y, kz1))
        # the deck along the south face
        s.box("boards", (wx0, y - 0.1, kz1), (east, y, kz1 + width), "xXzZyY")
        if lod == 0:
            s.body_box((wx0, y - SLAB_M, kz1), (east, y, kz1 + width))
            # beams out of the wall every 1.6 m with a strut
            n = max(2, round((east - wx0) / 1.6))
            for i in range(n + 1):
                bx = wx0 + 0.15 + (east - wx0 - 0.3) * i / n
                s.box(
                    "timber", (bx - 0.09, y - 0.32, kz1), (bx + 0.09, y - 0.1, kz1 + width), "xXyZ"
                )
                strut = [
                    (bx - 0.06, y - 1.5, kz1),
                    (bx + 0.06, y - 1.5, kz1),
                    (bx + 0.06, y - 0.32, kz1 + width - 0.15),
                    (bx - 0.06, y - 0.32, kz1 + width - 0.15),
                ]
                s.poly("timber", strut, (0.0, -1.0, 1.0))
                s.poly("timber", strut, (0.0, 1.0, -1.0))
            railing(s, (wx0, kz1 + width - 0.05), (east, kz1 + width - 0.05), y)
            railing(s, (wx0 + 0.05, kz1), (wx0 + 0.05, kz1 + width - 0.05), y)
        # the stair up along the west face to the landing
        mid = (wx0 + kx0) / 2
        flight(s, "boards", (mid, kz1), (mid, land_z), kx0 - wx0, y, door_y, collide=lod == 0)
        if lod == 0:
            railing(s, (wx0 + 0.05, kz1), (wx0 + 0.05, land_z), y, door_y)
        outs.append(s)
    plan.outputs.append(Output("bergfried_steg", "gallery", outs))
    # on the wall walk beside the walk's end (the walk runs along the keep's east face)
    a = plan.point("WP_BURG_BERGFRIED_STEG_OST", east + 0.5, y, kz1 + width / 2)
    b = plan.point("WP_BURG_BERGFRIED_STEG_WEST", mid, y, kz1 + width / 2)
    c = plan.point("WP_BURG_BERGFRIED_STEG_OBEN", mid, door_y, land_z - 0.4)
    for r in g.get("ring", []):
        plan.edge(str(r), a)
    plan.chain([a, b, c, "WP_BURG_BERGFRIED_AUSTRITT"])


# --- the open forge -------------------------------------------------------------------------


def build_shed(plan: InsidePlan, key: str, spec: dict[str, Any], level: float) -> None:
    """An open lean-to against the ring wall (``inside.sheds.<key>``): posts, a sloping roof,
    the things under it; its zone (ambient), its point tied to the court."""
    x0, z0, x1, z1 = (float(v) for v in spec["rect"])
    hi, lo = level + float(spec["highM"]), level + float(spec["lowM"])
    wall_side = str(spec.get("wall", "n"))
    if wall_side != "n":
        raise BurgError(f"shed {key}: only against a north wall")
    shapes = []
    for lod in (0, 1):
        s = Shape(((x0 + x1) / 2, level, (z0 + z1) / 2))
        over = 0.3
        roof = [
            (x0 - over, hi, z0),
            (x1 + over, hi, z0),
            (x1 + over, lo, z1 + over),
            (x0 - over, lo, z1 + over),
        ]
        s.poly("roof", roof, (0.0, 1.0, 0.3))
        if lod == 0:
            s.poly("boards", [(p[0], p[1] - 0.08, p[2]) for p in roof], (0.0, -1.0, 0.0))
            s.prism(roof, [(p[0], p[1] + 0.1, p[2]) for p in roof])
        n = max(2, round((x1 - x0) / 2.5))
        for i in range(n + 1):
            px = x0 + 0.1 + (x1 - x0 - 0.2) * i / n
            s.box("timber", (px - 0.09, level, z1 - 0.18), (px + 0.09, lo, z1), "xXzZ")
            if lod == 0:
                s.body_box((px - 0.09, level, z1 - 0.18), (px + 0.09, lo, z1))
        s.box("timber", (x0 - over, lo - 0.25, z1 - 0.2), (x1 + over, lo, z1 + 0.02), "xXzZy")
        shapes.append(s)
    plan.outputs.append(Output(key, "shed", shapes))
    name = str(spec["name"])
    room = Room(name, (x0, z0, x1, z1), level, lo, lo, beams=False, spec=spec)
    fur = Furnisher(plan)
    lights = fur.furnish(room, spec.get("items", []), name)
    if lights > ROOM_LIGHTS:
        raise BurgError(f"{name}: {lights} lights")
    room_zone(plan, room)
    wps = spec.get("wp") or [[(x0 + x1) / 2, z1 - 0.8]]
    names = room_points(plan, name, wps, level)
    plan.edge(str(spec.get("court", COURT_WP)), names[0])


def build_yard(plan: InsidePlan, name: str, spec: dict[str, Any], level: float) -> None:
    """Things in an open part of the castle (``inside.yards.<key>``: ``name``, ``rect``,
    ``items`` as in a room; no model, no zone), e.g. the chopping block in the Zwinger."""
    x0, z0, x1, z1 = (float(v) for v in spec["rect"])
    room = Room(name, (x0, z0, x1, z1), level, level + 3.0, level + 3.0, beams=False, spec=spec)
    Furnisher(plan).furnish(room, spec.get("items", []), name)


def build_winch(plan: InsidePlan, spec: dict[str, Any], level: float) -> Output:
    """The portcullis' winch (``inside.winch``): a wooden frame with a drum and two cranks on
    the court side of the gatehouse; a lever mob (``targets`` the portcullis, ``toggle``), its
    model ``winde.glb`` (front +Z: the hero stands there)."""
    s = Shape((0.0, 0.0, 0.0))
    for x in (-0.55, 0.55):  # the two side frames
        s.box("timber", (x - 0.06, 0.0, -0.3), (x + 0.06, 1.1, -0.18))
        s.box("timber", (x - 0.06, 0.0, 0.18), (x + 0.06, 1.1, 0.3))
        s.box("timber", (x - 0.06, 0.0, -0.3), (x + 0.06, 0.1, 0.3))
        s.box("timber", (x - 0.07, 0.85, -0.3), (x + 0.07, 0.95, 0.3))
    s.box("boards", (-0.5, 0.75, -0.16), (0.5, 1.05, 0.14))  # the drum
    s.box("iron", (-0.5, 0.86, -0.18), (0.5, 0.94, 0.16), "yYzZ")  # the chain wound on it
    for x in (-0.68, 0.68):  # cranks
        s.box("iron", (x - 0.02, 0.88, -0.02), (x + 0.02, 0.92, 0.3))
        s.box(
            "timber", (x - 0.12 if x < 0 else x, 0.86, 0.26), (x if x < 0 else x + 0.12, 0.94, 0.34)
        )
    s.box("iron", (-0.03, 0.95, -0.03), (0.03, 3.6, 0.03), "xXzZ")  # chain up into the gatehouse
    s.body_box((-0.62, 0.0, -0.3), (0.62, 1.1, 0.3))
    x, z = float(spec["at"][0]), float(spec["at"][1])
    face = _unit(spec["face"])
    comp = {
        "definition": "lever",
        "targets": [str(t) for t in spec["targets"]],
        "action": str(spec.get("action", "toggle")),
    }
    plan.vob("mob", str(spec["name"]), (x, level, z), face, mesh="@winde", components={"mob": comp})
    return Output("winde", "winch_model", [s], category=None)
