"""Inside the enterable houses (W7 C2): mobs, table with benches, hearth and light, freepoints,
the room's waypoint and its private area.

The room comes from the buildings index (``interior``: floor, ceiling, ring, door). What stands
inside: per use (``uses.json`` ``uses.<use>.inside``) beds and chests against the walls, a table
with a bench on both long sides in the open floor, an open hearth against a wall with a warm
light over it, freepoints on free floor, then household props (``props``: barrels, shelves,
crates, sacks, a counter with a shelf behind it, the smithy's tools beside the hearth, sausages
and herbs hanging from the ceiling); the way from the door to the middle of the room, the way to
the hearth and the straight walks to every place inside stay clear. A waypoint just inside the
door is linked to the house's routine waypoint outside; a box trigger over the room marks it
private once ``uses.json`` names its ``owner``.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import nearest_points, unary_union
from shapely.prepared import prep

from gothar_worldgen.uses.places import FP_TYPES, MOB_TYPES, House, UsesError, door_hinge
from gothar_worldgen.uses.suggest import short_id
from gothar_worldgen.waynet.generate import name_part

# footprint (along the wall or the table axis, depth) of what stands in a room, and the slot
SIZE = {"bed": (2.0, 0.9), "chest": (0.9, 0.6), "bench": (1.5, 0.35), "table": (1.6, 0.8),
        "anvil": (0.8, 0.5), "hearth": (1.2, 0.9)}  # fmt: skip
SLOT = {"bed": 0.75, "chest": 0.65, "bench": 0.38, "anvil": 0.6, "hearth": 0.6,
        "barrel_rack": 0.6}  # fmt: skip
# household props (W7 B, assets/source/props): footprint along the wall, depth; how they stand
PROP_SIZE = {"barrel": (0.62, 0.62), "barrel_rack": (1.62, 0.95), "shelf": (1.22, 0.37),
             "crate": (0.64, 0.54), "crate_stack": (1.26, 0.58), "sacks": (0.9, 0.58),
             "workbench": (1.82, 0.67), "quench_trough": (1.02, 0.52), "bellows": (1.2, 0.46),
             "tool_board": (1.2, 0.1), "weapon_board": (1.2, 0.1),
             "sausages": (1.0, 0.1), "herbs": (0.9, 0.1),
             # denser rooms (W7 step 4)
             "stool": (0.36, 0.36), "bucket": (0.34, 0.34), "basket": (0.5, 0.5),
             "broom": (0.3, 0.25), "wall_hanging": (1.4, 0.1), "firewood": (0.82, 0.44),
             "fur": (1.5, 0.96),
             # bedrooms upstairs (owner 2026-10-08)
             "washstand": (0.55, 0.4), "clothes_hooks": (1.04, 0.1),
             # workshops and shops (W7 phase 1)
             "chopping_block": (0.6, 0.6), "potter_wheel": (0.7, 0.75),
             "cloth_shelf": (1.22, 0.4), "bathtub": (1.62, 0.87)}  # fmt: skip
WALL_BOARDS = {"tool_board", "weapon_board", "wall_hanging", "clothes_hooks"}  # nothing below
LOW_BOARDS = {"clothes_hooks"}  # what hangs from them reaches down to a metre: free floor below
HANGING = {"sausages": 0.55, "herbs": 0.45}  # from the ceiling: how far they hang down
HANG_OUT_M = 0.45  # hanging things this far from the wall
FLAT = {"fur"}  # lies on the floor: a figure walks over it
HEAD_M = 2.0  # hanging things end above this (over the floor)
BY_HEARTH = {"bellows", "quench_trough", "firewood"}  # beside the hearth, on either side
PROP_GAP_M = 0.12  # props stand this close to each other (furniture keeps MOVE_M)
# the counter group (a trader's): shelf at the wall, an aisle, the counter; the open end of the
# aisle gets a waypoint, the trader stands behind the counter
GROUP_L, GROUP_D = 3.0, 1.9  # along the wall, depth
AISLE_M = 0.9
COUNTER_ALONG_M = 0.6  # counter and shelf off the middle: the aisle opens at the other end
STAND_BEHIND_M = 0.45  # the trader's place in front of the shelf
BENCH_OFF_M = 0.62  # bench middles beside the table axis (engine's table slots, #197)
WALL_GAP_M = 0.05
PATH_W_M = 1.3  # the way from the door to the middle of the room stays this wide
DOOR_ZONE_M = 1.4  # nothing within this distance inside the door
DOOR_SWEEP_EXTRA_M = 0.3  # the door's sweep stays free and this much round it (engine #232)
MOVE_M = 0.45  # room to walk past furniture
STEP_M = 0.25  # placement search step
INSIDE_WP_M = 1.2  # the room's waypoint this far inside the door
ENTRY_CLEAR_M = 0.35  # and at least this far from the room's walls
REACH_R_M = 0.4  # straight walks keep this clear (engine: 0.3 m spheres, ai.md; models overhang)
DOOR_WP_IN_M = 0.15  # the door's waypoint in the middle of the opening (half the wall)
OUTSIDE_WP_M = 0.9  # the waypoint in front of the door, outside
LIGHT = {
    "hearth": {"color": [1.0, 0.62, 0.32], "range": 6.5, "intensity": 2.6, "flicker": 0.3},
    "candle": {"color": [1.0, 0.75, 0.45], "range": 4.0, "intensity": 1.4, "flicker": 0.15},
    "lantern": {"color": [1.0, 0.72, 0.4], "range": 5.0, "intensity": 1.6, "flicker": 0.12},
    # the day falling in at a window: the engine takes colour and brightness from the sky
    # (``daylight``, world.md), so it is dark at night; no flicker
    "window": {"color": [1.0, 1.0, 1.0], "range": 4.5, "intensity": 1.4, "daylight": True},
}
WINDOW_LIGHTS = 1  # per room (W7 phase 3: the frame budget of lights; the engine: 8 per object)
ROOM_LIGHTS = 4  # lights of a room at most (W7 phase 3, before 6)
NIGHT_M2 = 25.0  # a light burning at night per this much floor (W7 phase 3, before 15)
LANTERN_APART_M = 2.5  # lanterns this far from other lights at least
LANTERN_CLEAR_M = 1.2  # and this far from doors, passages and windows
WINDOW_LIGHT_IN_M = 0.8  # the window's light this far inside
WINDOW_FREE_M = 0.8  # tall things keep this far from a window (into the room), and 0.3 beside it
TALL = {"hearth", "shelf", "barrel_rack", "tool_board", "weapon_board", "crate_stack",
        "wall_hanging", "cloth_shelf"}  # fmt: skip
WORK_AT = {"workbench": "REPAIR", "potter_wheel": "REPAIR", "chopping_block": "CHOP"}
WORK_PROPS = ("workbench", "potter_wheel", "chopping_block", "cloth_shelf", "bathtub")  # first
SLOT_ON_WAY = {"counter_group", "workbench"}  # customers, a craftsman may stand on the way
HEARTHS = {"hearth", "oven"}  # what stands where the fire is (the baker's, the potter's oven)
OVEN_STAND_M = 1.0  # the baker's STAND beside the place before the oven
# what is set out on every table: (item, along the table, across it, height over the top, rot)
TABLE_ITEMS = (("items/it_mug.glb", 0.45, 0.2, 0.05, None),
               ("items/it_mug.glb", -0.45, -0.2, 0.05, None),
               ("items/it_bread.glb", -0.2, -0.28, 0.068, [0.0, 0.0, 0.70711, 0.70711]),
               ("items/it_apple.glb", 0.25, 0.26, 0.0, None))  # fmt: skip
BROOM_GRIP_M = 1.2  # the broom hangs bristles down from its grip (it_broom: grip at the origin)
BIG_ROOM_M2 = 60.0  # a second light in rooms bigger than this
Pt = tuple[float, float]
# divided ground storeys (index ``interior.rooms``): what goes into the chambers, round the rooms
CHAMBER_MOBS = {"bed", "chest"}
# the chambers upstairs are bedrooms (owner 2026-10-08): besides the beds and chests a stool with
# a candle on it, a washstand, clothes on hooks, a fur on the floor; a clothes chest where none is;
# the room at the head of the stairs a stool with a candle and a fur
BEDROOM_PROPS = (("stool", 1), ("washstand", 1), ("clothes_hooks", 1), ("fur", 1))
HALL_PROPS = (("stool", 1), ("fur", 1))
CHAMBER_PROPS = {"barrel", "crate", "crate_stack", "sacks", "basket", "fur", "wall_hanging"}


@dataclass
class InsideSpec:
    mobs: list[tuple[str, str]] = field(default_factory=list)  # (type, count or "R" residents)
    freepoints: list[tuple[str, int]] = field(default_factory=list)
    hearth: bool = False
    props: list[tuple[str, int]] = field(default_factory=list)  # (prop or "counter", count)
    bedside: bool = False  # a candle on a stool (the bedrooms upstairs)
    hearth_model: str = "hearth"  # what the fire is: an open hearth or an oven
    stock: list[tuple[str, int]] = field(default_factory=list)  # each chamber's, as many as fit


def inside_spec(spec: dict[str, Any], where: str) -> InsideSpec:
    """``uses.<use>.inside`` checked: mobs ``type:N`` (``N`` may be ``R``: the residents, at most
    3), freepoints ``TYPE:N``, ``hearth``, props ``prop:N`` (``PROP_SIZE`` or ``counter``),
    ``chamber``: props ``prop:N`` every chamber of a divided ground storey gets besides its
    share (the trade's stores and tools; as many as fit, no failure for the rest)."""
    fire = spec.get("hearth", False)
    if isinstance(fire, str) and fire not in HEARTHS:
        raise UsesError(f"{where}: hearth {fire!r} must be true or one of {sorted(HEARTHS)}")
    out = InsideSpec(hearth=bool(fire), hearth_model=fire if isinstance(fire, str) else "hearth")
    for item in spec.get("mobs", []):
        kind, _, n = str(item).partition(":")
        if kind not in MOB_TYPES | {"table"} or not (n.isdigit() or n == "R"):
            raise UsesError(f"{where}: {item!r} must be type:N or type:R")
        out.mobs.append((kind, n))
    for item in spec.get("freepoints", []):
        kind, _, n = str(item).partition(":")
        if kind.upper() not in FP_TYPES or not n.isdigit():
            raise UsesError(f"{where}: {item!r} must be TYPE:N")
        out.freepoints.append((kind.upper(), int(n)))
    for item in spec.get("props", []):
        kind, _, n = str(item).partition(":")
        if kind not in {*PROP_SIZE, "counter"} or not n.isdigit():
            raise UsesError(
                f"{where}: {item!r} must be prop:N (one of {sorted(PROP_SIZE)}, counter)"
            )
        out.props.append((kind, int(n)))
    for item in spec.get("chamber", []):
        kind, _, n = str(item).partition(":")
        if kind not in PROP_SIZE or not n.isdigit():
            raise UsesError(f"{where}: chamber {item!r} must be prop:N ({sorted(PROP_SIZE)})")
        out.stock.append((kind, int(n)))
    return out


def _rect(cx: float, cz: float, ax: float, az: float, length: float, depth: float) -> Polygon:
    """Rectangle centred at (cx, cz), ``length`` along (ax, az), ``depth`` across."""
    r = box(-length / 2, -depth / 2, length / 2, depth / 2)
    return affinity.translate(affinity.rotate(r, math.atan2(az, ax), use_radians=True), cx, cz)


def _matrix_quat(m: tuple[tuple[float, float, float], ...]) -> list[float]:
    """Unit quaternion (x, y, z, w) of a rotation matrix given by rows."""
    tr = m[0][0] + m[1][1] + m[2][2]
    if tr > 0:
        s4 = math.sqrt(tr + 1.0) * 2
        q = ((m[2][1] - m[1][2]) / s4, (m[0][2] - m[2][0]) / s4, (m[1][0] - m[0][1]) / s4, s4 / 4)
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s4 = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2
        q = (s4 / 4, (m[0][1] + m[1][0]) / s4, (m[0][2] + m[2][0]) / s4, (m[2][1] - m[1][2]) / s4)
    elif m[1][1] > m[2][2]:
        s4 = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2
        q = ((m[0][1] + m[1][0]) / s4, s4 / 4, (m[1][2] + m[2][1]) / s4, (m[0][2] - m[2][0]) / s4)
    else:
        s4 = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2
        q = ((m[0][2] + m[2][0]) / s4, (m[1][2] + m[2][1]) / s4, s4 / 4, (m[1][0] - m[0][1]) / s4)
    if q[3] < 0:
        q = (-q[0], -q[1], -q[2], -q[3])
    return [round(c, 5) + 0.0 for c in q]


def _quat(fx: float, fz: float) -> list[float]:
    """Rotation about +Y turning the model's front (+Z) into (fx, fz)."""
    a = math.atan2(fx, fz)
    return [0.0, round(math.sin(a / 2), 5) + 0.0, 0.0, round(math.cos(a / 2), 5) + 0.0]


@dataclass
class _Room:
    poly: Polygon
    floor: float
    ceiling: float
    keep: Polygon  # the way from the door and the door zone
    door_mid: tuple[float, float]
    inward: tuple[float, float]
    taken: list[Polygon] = field(default_factory=list)
    stands: list[tuple[tuple[float, float], tuple[float, float]]] = field(default_factory=list)
    spots: list[Polygon] = field(default_factory=list)  # freepoints: kept apart, walked through
    windows: list[dict[str, Any]] = field(default_factory=list)  # index ``interior.windows``
    exits: list[tuple[float, float]] = field(default_factory=list)  # passages to the chambers
    tall: list[Polygon] = field(default_factory=list)  # shelves, boards, ...: no lantern above
    props: list[Polygon] = field(default_factory=list)  # household props: close to each other
    hanging: list[Polygon] = field(default_factory=list)  # under the ceiling
    flat: list[Polygon] = field(default_factory=list)  # on the floor (furs): walked over
    boards: list[Polygon] = field(default_factory=list)  # on the walls (no collision): passed
    rail: list[Polygon] = field(default_factory=list)  # the stairwell's opening and its rail
    cover: Polygon | None = field(default=None, repr=False)  # its indoor boxes (zones), lazily
    steps: Polygon | None = None  # the stairs rising in this room (their footprint)

    def covered(self, p: Pt) -> bool:
        """``p`` lies in the room's indoor boxes (as ``indoor_zones`` writes them): a figure
        there counts as inside (a sharp corner of the room may lie outside them)."""
        if self.cover is None:
            from gothar_worldgen.uses.zones import room_boxes

            ring = list(self.poly.exterior.coords)[:-1]
            self.cover = unary_union([_box_foot(z) for z in room_boxes("", ring, 0.0, 1.0)])
        return self.cover.buffer(-COVER_IN_M).contains(Point(p))

    def clamped(self, p: Pt) -> Pt:
        """``p``, or the nearest point ``COVER_IN_M`` inside the room's indoor boxes when it
        lies outside them (a window light in a slanted strip of a chamber: engine assigns a
        window light to the room whose box holds it)."""
        self.covered(p)  # builds ``cover``
        assert self.cover is not None
        if self.cover.contains(Point(p)):
            return p
        inner = self.cover.buffer(-COVER_IN_M)
        if inner.is_empty:
            return p
        q = nearest_points(inner, Point(p))[0]
        return (round(q.x, 3), round(q.y, 3))

    @property
    def entry(self) -> tuple[float, float]:
        """The room's waypoint just inside the door: ``INSIDE_WP_M`` straight in, nearer where
        that would come to a wall (a slanted strip of a chamber), off the walls by a figure."""
        clear = self.poly.buffer(-ENTRY_CLEAR_M)
        for t in (INSIDE_WP_M, 1.0, 0.8, 0.6):
            p = (self.door_mid[0] + self.inward[0] * t, self.door_mid[1] + self.inward[1] * t)
            if clear.is_empty or clear.contains(Point(p)):
                return p
        p = (self.door_mid[0] + self.inward[0] * INSIDE_WP_M,
             self.door_mid[1] + self.inward[1] * INSIDE_WP_M)  # fmt: skip
        q = clear.exterior.interpolate(clear.exterior.project(Point(p))) if isinstance(
            clear, Polygon) else Point(p)  # fmt: skip
        return (q.x, q.y)

    def reachable(self, p: tuple[float, float]) -> bool:
        """A straight walk from the room's waypoint to ``p`` past all furniture."""
        lane = LineString([self.entry, p]).buffer(REACH_R_M)
        return not any(lane.intersects(t) for t in [*self.taken, *self.props])

    def on_wall_free(self, shape: Polygon) -> bool:
        """A wall-mounted ``shape`` (boards, hangings): on the wall, off the door and the passages
        and away from other tall or wall-mounted things."""
        if not self.poly.buffer(-0.02).contains(shape):
            return False
        if shape.distance(Point(self.door_mid)) < DOOR_ZONE_M:
            return False
        if any(shape.distance(Point(e)) < DOOR_ZONE_M for e in self.exits):  # the passages
            return False
        if any(shape.distance(q) < 0.45 for q in self.spots):  # a figure leaning there
            return False
        return not any(shape.distance(q) < 0.15 for q in self.tall)

    def before_window(self, shape: Polygon) -> bool:
        """``shape`` stands in front of one of the room's windows (keeping out the day)."""
        for w in self.windows:
            (fx, fz), (tx, tz) = w["from"], w["to"]
            nx, nz = w["normal"]
            d = WINDOW_FREE_M
            inside = [(fx, fz), (tx, tz), (tx - nx * d, tz - nz * d), (fx - nx * d, fz - nz * d)]
            zone = Polygon(inside).buffer(0.3)  # in front of it and 0.3 m beside it
            if shape.intersects(zone):
                return True
        return False

    def reachable_from(self, a: tuple[float, float], p: tuple[float, float]) -> bool:
        lane = LineString([a, p]).buffer(REACH_R_M)
        return not any(lane.intersects(t) for t in [*self.taken, *self.props])

    def fits(self, shape: Polygon, margin: float = MOVE_M) -> bool:
        if not self.poly.buffer(-0.02).contains(shape) or shape.intersects(self.keep):
            return False
        if any(shape.distance(t) < PROP_GAP_M for t in self.props):
            return False
        return not any(shape.distance(t) < margin for t in [*self.taken, *self.spots])


def _clip(poly: Polygon, obstacles: Sequence[Polygon], near: Point) -> Polygon:
    """``poly`` without other bodies reaching into it (their face is the room's wall there); of
    several parts the one nearest ``near``."""
    inside = [o for o in obstacles if o.intersects(poly)]
    if not inside:
        return poly
    rest = poly.difference(unary_union(inside).buffer(WALL_GAP_M))
    parts = [g for g in getattr(rest, "geoms", [rest]) if isinstance(g, Polygon)]
    return orient(min(parts, key=lambda g: g.distance(near)), sign=1.0) if parts else poly


def _chamber(r: dict[str, Any], ring: Sequence[Sequence[float]], mid: tuple[float, float],
             axis: tuple[float, float], obstacles: Sequence[Polygon] = ()) -> _Room:  # fmt: skip
    """A chamber of a divided ground storey, entered through the open passage at ``mid`` in a
    partition across ``axis``: the passage zone and the way to the middle stay clear."""
    poly = Polygon(ring)
    c = poly.centroid
    sign = 1.0 if (c.x - mid[0]) * axis[0] + (c.y - mid[1]) * axis[1] > 0 else -1.0
    inward = (axis[0] * sign, axis[1] * sign)
    poly = _clip(poly, obstacles, Point(mid[0] + inward[0], mid[1] + inward[1]))
    c = poly.centroid
    path = LineString([mid, (c.x, c.y)]).buffer(PATH_W_M / 2, cap_style="flat")
    keep = path.union(Point(mid).buffer(DOOR_ZONE_M))
    room = _Room(poly, float(r["floor"]), float(r["ceiling"]), keep, mid, inward)
    room.windows = _windows_of(r, poly)
    return room


def _room(e: dict[str, Any], obstacles: Sequence[Polygon] = (),
          ring: Sequence[Sequence[float]] | None = None) -> _Room:  # fmt: skip
    """The room of an index entry (or of its ``ring``: the room with the door of a divided
    storey); ``obstacles`` (other bodies reaching into it, such as a town wall the house leans
    against) are cut off: their face is the room's wall there."""
    r = e["interior"]
    poly = Polygon(r["ring"] if ring is None else ring)
    d = r["door"]
    mid = ((d["from"][0] + d["to"][0]) / 2, (d["from"][1] + d["to"][1]) / 2)
    inward = (-d["normal"][0], -d["normal"][1])
    poly = _clip(poly, obstacles, Point(mid[0] + inward[0] * INSIDE_WP_M,
                                        mid[1] + inward[1] * INSIDE_WP_M))  # fmt: skip
    c = poly.centroid
    path = LineString([mid, (c.x, c.y)]).buffer(PATH_W_M / 2, cap_style="flat")
    zone = Point(mid).buffer(DOOR_ZONE_M)
    # the door swings into the room: its sweep stays free, the open blade is in the way
    hx, hz = door_hinge(d)
    w = math.dist(d["from"], d["to"])
    ux, uz = (mid[0] - hx) / (w / 2), (mid[1] - hz) / (w / 2)
    quarter = Polygon([(hx, hz), (hx + ux * w, hz + uz * w),
                       (hx + (ux + inward[0]) * w, hz + (uz + inward[1]) * w),
                       (hx + inward[0] * w, hz + inward[1] * w)])  # fmt: skip
    sweep = (
        Point(hx, hz)
        .buffer(w + DOOR_SWEEP_EXTRA_M)
        .intersection(quarter.buffer(DOOR_SWEEP_EXTRA_M))
    )
    blade = LineString([(hx, hz), (hx + inward[0] * w, hz + inward[1] * w)]).buffer(0.06)
    keep = path.union(zone).union(sweep)
    room = _Room(poly, float(r["floor"]), float(r["ceiling"]), keep, mid, inward, [blade])
    room.windows = _windows_of(r, poly)
    return room


def _windows_of(r: dict[str, Any], poly: Polygon) -> list[dict[str, Any]]:
    """The windows (index ``interior.windows``) on the walls of the room ``poly``."""
    edge = poly.exterior.buffer(0.1)
    return [w for w in r.get("windows", [])
            if edge.contains(Point((w["from"][0] + w["to"][0]) / 2,
                                   (w["from"][1] + w["to"][1]) / 2))]  # fmt: skip


def _walls(room: _Room) -> list[tuple[tuple[float, float], tuple[float, float], float]]:
    """Room edges, longest first: (start, unit along, length); the ring is counter-clockwise."""
    ring = list(room.poly.exterior.coords)[:-1]
    out = []
    for k, a in enumerate(ring):
        b = ring[(k + 1) % len(ring)]
        length = math.dist(a, b)
        if length > 1.0:
            out.append((a, ((b[0] - a[0]) / length, (b[1] - a[1]) / length), length))
    return sorted(out, key=lambda w: -w[2])


def _against_wall(
    room: _Room,
    kind: str,
    facing: tuple[float, float] | None = None,
    size: tuple[float, float] | None = None,
    accept: Callable[[Polygon, tuple[float, float], tuple[float, float]], bool] | None = None,
) -> tuple[Polygon, tuple[float, float], tuple[float, float]] | None:
    """A spot with the back to a wall: (footprint, centre, front direction into the room); the
    first along the longest walls, or with ``facing`` the one turned most towards that point
    (the hearth towards the door: seen on coming in) and reached from the room's waypoint;
    ``size`` overrides the footprint, ``accept`` may turn a spot down."""
    length, depth = size or SIZE.get(kind) or PROP_SIZE[kind]
    best: tuple[float, Polygon, tuple[float, float], tuple[float, float]] | None = None
    for a, (ux, uz), wall_len in _walls(room):
        nx, nz = -uz, ux  # into the room (counter-clockwise ring)
        t = length / 2 + 0.1
        while t <= wall_len - length / 2 - 0.1:
            cx = a[0] + ux * t + nx * (WALL_GAP_M + depth / 2)
            cz = a[1] + uz * t + nz * (WALL_GAP_M + depth / 2)
            t += STEP_M
            shape = _rect(cx, cz, ux, uz, length, depth)
            if kind in WALL_BOARDS:  # above heads: only the wall must be free (no floor room)
                low = kind in LOW_BOARDS and any(  # clothes down to a metre: not over furniture
                    shape.buffer(0.35).intersects(t) for t in [*room.taken, *room.props]
                )
                if room.on_wall_free(shape) and not room.before_window(shape) and not low:
                    return shape, (cx, cz), (nx, nz)
                continue
            reach = depth / 2 + SLOT.get(kind, 0.6)
            slot = (cx + nx * reach, cz + nz * reach)
            if not (room.fits(shape) and room.poly.contains(Point(slot))):
                continue
            if room.keep.contains(Point(slot)) and kind not in SLOT_ON_WAY:
                continue
            if accept is not None and not accept(shape, (cx, cz), (nx, nz)):
                continue
            if kind in TALL and room.before_window(shape):
                continue
            if facing is None:
                return shape, (cx, cz), (nx, nz)
            if not room.reachable(slot):
                continue
            dx, dz = facing[0] - cx, facing[1] - cz
            score = (nx * dx + nz * dz) / max(math.hypot(dx, dz), 1e-6)
            if best is None or score > best[0] + 1e-9:
                best = (score, shape, (cx, cz), (nx, nz))
    return None if best is None else best[1:]


def table_seats(c: Pt, axis: Pt) -> list[Pt]:
    """Where an NPC walks to sit at the table at ``c`` (``axis`` along it): each slot of
    ``data/mobs.toml`` and ``SLOT_OUT_M`` further out from the table's middle (EngineNpcMobs)."""
    (ax, az), out = axis, []
    for along, across in TABLE_SLOTS:
        x, z = ax * along - az * across, az * along + ax * across  # across: n = (-az, ax)
        f = 1.0 + SLOT_OUT_M / math.hypot(along, across)
        out.append((c[0] + x * f, c[1] + z * f))
    return out


def _seat_free(room: _Room, seat: Pt) -> bool:
    """A figure fits at ``seat`` with room to spare: off the walls, the stairs and the furniture."""
    disc = Point(seat).buffer(FP_LANE_M + SEAT_SPARE_M)
    steps = [room.steps] if room.steps is not None else []
    props = [t for t in room.props if t not in room.boards]
    return room.poly.contains(disc) and not any(
        disc.intersects(t) for t in [*steps, *room.taken, *props, *room.rail]
    )


def _table_spot(room: _Room, all_seats: bool = False,
                ) -> tuple[Polygon, tuple[float, float], tuple[float, float]] | None:  # fmt: skip
    """The table with its benches in the open floor, along the room's long side, nearest the
    middle where a figure fits at all its seats; else across the room where more of them are
    free that way, else where the most are; with ``all_seats`` None unless all are (another
    room takes it): (block, centre, axis)."""
    (_, (ux, uz), _) = _walls(room)[0]
    length = SIZE["table"][0] + 0.1
    depth = 2 * (BENCH_OFF_M + SIZE["bench"][1] / 2)
    c = room.poly.centroid
    minx, minz, maxx, maxz = room.poly.bounds
    best: tuple[tuple[int, int, float], Polygon, Pt, Pt] | None = None
    for turned, axis in enumerate(((ux, uz), (-uz, ux))):
        x = minx
        while x <= maxx:
            z = minz
            while z <= maxz:
                block = _rect(x, z, *axis, length, depth)
                if room.fits(block, MOVE_M + 0.2):
                    free = sum(_seat_free(room, s) for s in table_seats((x, z), axis))
                    key = (-free, turned, math.dist((x, z), (c.x, c.y)))
                    if best is None or key < best[0]:
                        best = (key, block, (x, z), axis)
                z += STEP_M
            x += STEP_M
    if best is None or (all_seats and best[0][0] > -len(TABLE_SLOTS)):
        return None
    return best[1:]


GridNode = tuple[int, int]
_Walks = tuple[dict[GridNode, float], dict[GridNode, GridNode], dict[GridNode, int]]


class _Grid:
    """Points ``SEAT_STEP_M`` apart over a room where a figure fits (its radius off the walls,
    with ``SEAT_SPARE_M`` to spare off the stairs and the furniture, its radius off the rail),
    walked between eight neighbours."""

    def __init__(self, room: _Room) -> None:
        inner = room.poly.buffer(-FP_LANE_M)
        steps = [room.steps] if room.steps is not None else []
        props = [t for t in room.props if t not in room.flat and t not in room.boards]
        reach = FP_LANE_M + SEAT_SPARE_M
        blocked = prep(unary_union([t.buffer(reach) for t in [*steps, *room.taken, *props]
                                    if t not in room.rail]
                                   + [t.buffer(FP_LANE_M) for t in room.rail]))  # fmt: skip
        inside = prep(inner)
        self.x0, self.z0, x1, z1 = inner.bounds if not inner.is_empty else (0.0, 0.0, 0.0, 0.0)
        self.step = SEAT_STEP_M
        self.nodes = [(i, k) for i in range(int((x1 - self.x0) / self.step) + 1)
                      for k in range(int((z1 - self.z0) / self.step) + 1)
                      if inside.contains(Point(self.point((i, k))))]  # fmt: skip
        self.free = {n for n in self.nodes if not blocked.intersects(Point(self.point(n)))}

    def point(self, n: GridNode) -> Pt:
        return (round(self.x0 + n[0] * self.step, 3), round(self.z0 + n[1] * self.step, 3))

    def nearest(self, p: Pt) -> GridNode | None:
        """The free point nearest ``p``, if it is within two steps."""
        n = min(self.free, key=lambda n: (math.dist(self.point(n), p), n), default=None)
        return n if n is not None and math.dist(self.point(n), p) <= 2 * self.step else None

    def dijkstra(self, starts: dict[GridNode, tuple[float, int]]) -> _Walks:
        """From ``starts`` (point: (distance, which start)) over the free points: distance,
        the point before and which start for every point reached."""
        dist = {n: d for n, (d, _) in starts.items()}
        root = {n: k for n, (_, k) in starts.items()}
        before: dict[GridNode, GridNode] = {}
        heap = sorted((d, n) for n, d in dist.items())
        while heap:
            d, n = heapq.heappop(heap)
            if d > dist[n]:
                continue
            for di in (-1, 0, 1):
                for dk in (-1, 0, 1):
                    m = (n[0] + di, n[1] + dk)
                    if m == n or m not in self.free:
                        continue
                    nd = d + self.step * math.hypot(di, dk)
                    if nd < dist.get(m, math.inf) - 1e-9:
                        dist[m], before[m], root[m] = nd, n, root[n]
                        heapq.heappush(heap, (nd, m))
        return dist, before, root

    def path(self, n: GridNode, before: dict[GridNode, GridNode]) -> list[Pt]:
        """The points from the start to ``n``."""
        out = [self.point(n)]
        while n in before:
            n = before[n]
            out.append(self.point(n))
        return out[::-1]


@dataclass
class InsidePlan:
    vobs: list[dict[str, Any]] = field(default_factory=list)  # specs for assemble
    places: list[dict[str, Any]] = field(default_factory=list)  # waypoints, freepoints
    failed: list[dict[str, Any]] = field(default_factory=list)


def room_tag(h: House) -> str:
    """The room's name in places, mobs and its indoor zone: ``LEO_<USE>_<SHORT>_INNEN``."""
    return f"LEO_{h.token}_{name_part(short_id(h.id))}_INNEN"


class _House:
    """Places in the room of one house."""

    def __init__(self, plan: InsidePlan, h: House, room: _Room, tag: str | None = None) -> None:
        self.plan, self.h, self.room = plan, h, room
        self.tag = tag or room_tag(h)
        self.counts: dict[str, int] = {}
        self.tables: list[tuple[float, float]] = []
        self.table_axes: list[tuple[float, float]] = []
        self.beds: list[tuple[tuple[float, float], tuple[float, float]]] = []
        self.seats: list[tuple[str, Pt]] = []  # (BED_1 ...) where an NPC walks to
        self.seats_done = 0  # those given their waypoints
        # what finds no room here goes on to another room; a table also where a figure does
        # not fit at all its seats
        self.passes_on = False
        self.stools: list[tuple[float, float]] = []  # stools against a wall (a candle on one)

    def vob(self, kind: str, name: str, pos: tuple[float, float], front: tuple[float, float],
            height: float | None = None, **comp: object) -> None:  # fmt: skip
        y = self.room.floor if height is None else height
        spec = {
            "key": f"use:{name}",
            "name": name,
            "type": kind,
            "pos": [pos[0], y, pos[1]],
            "rot": _quat(*front),
        }
        self.plan.vobs.append({**spec, **comp})

    def mob(self, kind: str, pos: tuple[float, float], front: tuple[float, float]) -> None:
        self.counts[kind] = self.counts.get(kind, 0) + 1
        name = f"MOB_{self.tag}_{name_part(kind)}_{self.counts[kind]}"
        self.vob("mob", name, pos, front, mesh=f"mobs/{kind}.glb",
                 components={"mob": {"definition": kind}})  # fmt: skip

    def fp(self, kind: str, pos: tuple[float, float], d: tuple[float, float]) -> None:
        key = f"FP_{kind}"
        self.counts[key] = self.counts.get(key, 0) + 1
        name = f"FP_{kind}_{self.tag}_{self.counts[key]:02d}"
        self.plan.places.append({"kind": "fp", "name": name,
                                 "house": self.h.id, "pos": [pos[0], pos[1]], "dir": [d[0], d[1]],
                                 "y": self.room.floor})  # fmt: skip
        self.room.spots.append(Point(pos).buffer(0.3))

    def fail(self, what: str) -> None:
        self.plan.failed.append({"house": self.h.id, "what": what, "reason": "no room"})

    def taps_reached(self, _shape: Polygon, c: tuple[float, float], n: tuple[float, float]) -> bool:
        """The innkeeper's place at the taps of a rack is reached from the room's waypoint."""
        reach = PROP_SIZE["barrel_rack"][1] / 2 + SLOT["barrel_rack"]
        return self.room.reachable((c[0] + n[0] * reach, c[1] + n[1] * reach))

    def lights_so_far(self) -> list[tuple[float, float]]:
        prefix = f"LIGHT_{self.tag}_"
        return [(v["pos"][0], v["pos"][2]) for v in self.plan.vobs
                if v["type"] == "light" and v["name"].startswith(prefix)]  # fmt: skip

    def candles(self) -> None:
        """A candlestick on every table; lanterns on the walls until the room has a light at
        night per ``NIGHT_M2`` (the hearth counts), within ``ROOM_LIGHTS`` and spread out."""
        from gothar_worldgen.mobs import CANDLE_TOP, LANTERN_Y

        room = self.room
        for k, (x, z) in enumerate(self.tables):
            self.prop("candlestick", (x, z), (0.0, 1.0), None, height=room.floor + 0.75)
            self.vob("light", f"LIGHT_{self.tag}_KERZE_{k + 1}", (x, z), (0.0, 1.0),
                     height=room.floor + 0.75 + CANDLE_TOP + 0.1,
                     components={"light": dict(LIGHT["candle"])})  # fmt: skip
        lights = self.lights_so_far()
        windows = sum(
            1 for v in self.plan.vobs if v["name"].startswith(f"LIGHT_{self.tag}_FENSTER")
        )
        night = len(lights) - windows
        want = max(1, round(room.poly.area / NIGHT_M2))
        n = max(0, min(want - night, ROOM_LIGHTS - len(lights)))
        clear = [room.door_mid, *room.exits] + [
            ((w["from"][0] + w["to"][0]) / 2, (w["from"][1] + w["to"][1]) / 2) for w in room.windows
        ]
        spots = []
        for a, (ux, uz), wall_len in _walls(room):
            nx, nz = -uz, ux
            t = 0.4
            while t <= wall_len - 0.4:
                p = (a[0] + ux * t, a[1] + uz * t)
                t += STEP_M
                if any(math.dist(p, q) < LANTERN_CLEAR_M for q in clear):
                    continue
                if any(Point(p).distance(q) < 0.4 for q in room.tall):
                    continue
                spots.append((p, (nx, nz)))
        for k in range(n):  # the spot farthest from every light so far
            best = max(spots, key=lambda sp: min((math.dist(sp[0], q) for q in lights),
                                                 default=1e9), default=None)  # fmt: skip
            if best is None or (lights and min(math.dist(best[0], q) for q in lights)
                                < LANTERN_APART_M):  # fmt: skip
                break
            (px, pz), (nx, nz) = best
            self.prop("lantern", (px, pz), (nx, nz), None, height=room.floor)
            at = (px + nx * 0.2, pz + nz * 0.2)
            self.vob(
                "light",
                f"LIGHT_{self.tag}_LATERNE_{k + 1}",
                at,
                (nx, nz),
                height=room.floor + LANTERN_Y,
                components={"light": dict(LIGHT["lantern"])},
            )
            lights.append(at)

    def bedside_candle(self) -> None:
        """A tallow candle on a stool by the wall: the bedroom's light at night (it counts, so
        no lantern goes up where it is enough)."""
        from gothar_worldgen.mobs import CANDLE_TOP

        if not self.stools:
            return
        x, z = self.stools[0]
        seat = self.room.floor + 0.45
        self.prop("candlestick", (x, z), (0.0, 1.0), None, height=seat)
        light = {"light": dict(LIGHT["candle"])}
        self.vob("light", f"LIGHT_{self.tag}_TALGLICHT", (x, z), (0.0, 1.0),
                 height=seat + CANDLE_TOP + 0.1, components=light)  # fmt: skip

    def window_lights(self) -> None:
        """Daylight in at up to ``WINDOW_LIGHTS`` windows, on different walls where it can."""
        chosen: list[dict[str, Any]] = []
        for w in sorted(self.room.windows, key=lambda w: (w["normal"], w["from"])):
            if len(chosen) < WINDOW_LIGHTS and all(c["normal"] != w["normal"] for c in chosen):
                chosen.append(w)
        for w in self.room.windows:
            if len(chosen) < WINDOW_LIGHTS and w not in chosen:
                chosen.append(w)
        for k, w in enumerate(chosen):
            nx, nz = w["normal"]
            mx = (w["from"][0] + w["to"][0]) / 2 - nx * WINDOW_LIGHT_IN_M
            mz = (w["from"][1] + w["to"][1]) / 2 - nz * WINDOW_LIGHT_IN_M
            mx, mz = self.room.clamped((mx, mz))  # engine finds the room by its boxes
            self.vob("light", f"LIGHT_{self.tag}_FENSTER_{k + 1}", (mx, mz), (-nx, -nz),
                     height=(w["sill"] + w["top"]) / 2,
                     components={"light": dict(LIGHT["window"])})  # fmt: skip

    def keep_way(self, p: tuple[float, float]) -> None:
        """The straight walk from the room's waypoint to ``p`` (and a figure at it) stays free."""
        room = self.room
        lane = LineString([room.entry, p]).buffer(REACH_R_M).union(Point(p).buffer(0.35))
        room.keep = room.keep.union(lane)

    def prop(self, kind: str, centre: tuple[float, float], front: tuple[float, float],
             shape: Polygon | None, height: float | None = None) -> str:  # fmt: skip
        """A household prop (a plain mesh vob, ``props/<kind>.glb``)."""
        key = f"PROP_{kind}"
        self.counts[key] = self.counts.get(key, 0) + 1
        name = f"PROP_{self.tag}_{name_part(kind)}_{self.counts[key]}"
        self.vob("mesh", name, centre, front, height=height, mesh=f"props/{kind}.glb")
        if shape is not None:
            self.room.props.append(shape)
            if kind in FLAT:
                self.room.flat.append(shape)
            if kind in WALL_BOARDS:
                self.room.boards.append(shape)
            if kind in TALL or kind in WALL_BOARDS:
                self.room.tall.append(shape)
        return name

    def set_tables(self, stools: int) -> int:
        """A rug under every table, plates, mugs, bread and an apple on it, stools at its ends;
        returns the stools that found no place there."""
        room = self.room
        top = room.floor + 0.75
        for t, ((cx, cz), (ax, az)) in enumerate(zip(self.tables, self.table_axes, strict=True)):
            nx, nz = -az, ax
            self.prop("rug", (cx, cz), (nx, nz), None)
            self.prop("tableware", (cx, cz), (nx, nz), None, height=top)
            for k, (item, along, across, up, rot) in enumerate(TABLE_ITEMS):
                x, z = cx + ax * along + nx * across, cz + az * along + nz * across
                name = f"PROP_{self.tag}_TISCH_{t + 1}_{k + 1}"
                spec = {"key": f"use:{name}", "name": name, "type": "mesh",
                        "pos": [x, top + up, z], "rot": rot or _quat(nx, nz),
                        "mesh": item}  # fmt: skip
                self.plan.vobs.append(spec)
            for sign in (1.0, -1.0):  # at the table's ends
                if stools <= 0:
                    break
                reach = SIZE["table"][0] / 2 + 0.35
                x, z = cx + ax * reach * sign, cz + az * reach * sign
                spot = Point(x, z).buffer(0.2)
                free = room.poly.buffer(-0.05).contains(spot) and not spot.intersects(room.keep)
                if free and not any(spot.intersects(t) for t in [*room.props, *room.spots]):
                    self.prop("stool", (x, z), (ax * sign, az * sign), spot)
                    stools -= 1
        return stools

    def free_floor_rect(self, length: float, depth: float) -> tuple[Pt, Pt] | None:
        """Free floor for something flat (a fur): nearest the room's middle, on nothing."""
        room = self.room
        (_, (ux, uz), _) = _walls(room)[0]
        c = room.poly.centroid
        x0, z0, x1, z1 = room.poly.bounds
        best = None
        for x in np.arange(x0, x1, STEP_M):
            for z in np.arange(z0, z1, STEP_M):
                shape = _rect(float(x), float(z), ux, uz, length, depth)
                if not room.poly.buffer(-0.1).contains(shape):
                    continue
                if any(shape.intersects(q) for q in [*room.taken, *room.props]):
                    continue
                d = math.dist((x, z), (c.x, c.y))
                if best is None or d < best[0]:
                    best = (d, (float(x), float(z)))
        return None if best is None else (best[1], (-uz, ux))

    def place_prop(self, kind: str, hearth_at: Any) -> tuple[Pt, Pt] | None:  # noqa: ANN401
        """Places a prop; returns (centre, front) of one standing against a wall."""
        room = self.room
        if kind == "fur":  # before a bed, else on free floor: flat, walked over
            if self.beds:
                (bx, bz), (fx, fz) = self.beds.pop(0)
                reach = SIZE["bed"][1] / 2 + PROP_SIZE["fur"][1] / 2 + 0.05
                self.prop("fur", (bx + fx * reach, bz + fz * reach), (fx, fz), None)
                return
            spot = self.free_floor_rect(*PROP_SIZE["fur"])
            if spot is None:
                self.fail(f"prop {kind}")
                return
            self.prop("fur", spot[0], spot[1], None)
            return
        if kind == "broom":  # figuren's broom, leaning on a wall bristles down
            spot = _against_wall(room, "broom")
            if spot is None:
                self.fail(f"prop {kind}")
                return
            shape, (x, z), _ = spot
            self.counts["BESEN"] = self.counts.get("BESEN", 0) + 1
            name = f"PROP_{self.tag}_BESEN_{self.counts['BESEN']}"
            self.plan.vobs.append({"key": f"use:{name}", "name": name, "type": "mesh",
                                   "pos": [x, room.floor + BROOM_GRIP_M, z],
                                   "rot": [0.0, 0.0, 1.0, 0.0],
                                   "mesh": "items/it_broom.glb"})  # fmt: skip
            room.props.append(shape)
            return
        if kind in HANGING:
            self.hang(kind, hearth_at)
            return
        if kind in BY_HEARTH and hearth_at is not None and self.by_hearth(kind, hearth_at):
            return
        if kind == "bellows":  # only where it can blow into the fire
            self.fail(f"prop {kind}")
            return
        reach = PROP_SIZE[kind][1] / 2 + SLOT.get(kind, 0.6)

        def worked_at(_s: Polygon, c: Pt, n: Pt) -> bool:  # its work place reached from the door
            at = (c[0] + n[0] * reach, c[1] + n[1] * reach)  # in a straight line, not round a
            lane = LineString([room.entry, at]).buffer(REACH_R_M - 0.1)  # corner or the stairs
            return room.reachable(at) and room.poly.contains(lane)

        spot = _against_wall(room, kind, accept=worked_at if kind in WORK_AT else None)
        if spot is None:
            self.fail(f"prop {kind}")
            return
        shape, centre, front = spot
        self.prop(kind, centre, front, shape)
        if kind == "weapon_board":
            self.weapons(centre, front)
        if kind == "stool":
            self.stools.append(centre)
        return centre, front

    def beside_hearth(self, c: tuple[float, float], n: tuple[float, float]) -> bool:
        """Room for the bellows on one side of a hearth at ``c`` facing ``n``."""
        length, depth = PROP_SIZE["bellows"]
        back = SIZE["hearth"][1] / 2 - depth / 2
        ux, uz = n[1], -n[0]
        for side in (1.0, -1.0):
            off = side * (SIZE["hearth"][0] / 2 + length / 2 + 0.2)
            spot = (c[0] + ux * off - n[0] * back, c[1] + uz * off - n[1] * back)
            if self.room.fits(_rect(spot[0], spot[1], ux, uz, length, depth), PROP_GAP_M):
                return True
        return False

    def by_hearth(self, kind: str, hearth_at: Any) -> bool:  # noqa: ANN401
        """Bellows (the nozzle towards the fire) or trough beside the hearth, on either side."""
        room = self.room
        (hx, hz), (nx, nz) = hearth_at
        ux, uz = nz, -nx  # along the wall: the model's +X when its front is (nx, nz)
        length, depth = PROP_SIZE[kind]
        back = SIZE["hearth"][1] / 2 - depth / 2  # both against the same wall
        # the bellows' nozzle (its -X) points at the fire: on the -u side the bellows is turned
        # round (its front, +Z, to the wall; it looks the same from both sides)
        for side in (1.0, -1.0) if kind == "bellows" else (-1.0, 1.0):
            off = side * (SIZE["hearth"][0] / 2 + length / 2 + 0.2)
            c = (hx + ux * off - nx * back, hz + uz * off - nz * back)
            shape = _rect(c[0], c[1], ux, uz, length, depth)
            if room.fits(shape, PROP_GAP_M):
                turn = kind == "bellows" and side < 0
                self.prop(kind, c, (-nx, -nz) if turn else (nx, nz), shape)
                return True
        return False

    def hang(self, kind: str, hearth_at: Any) -> None:  # noqa: ANN401
        """Sausages or herbs from the ceiling near a wall, above head height, off the hearth's
        hood and the door."""
        room = self.room
        if room.ceiling - HANGING[kind] - room.floor < HEAD_M:
            self.fail(f"prop {kind}")
            return
        length = PROP_SIZE[kind][0]
        hood = None
        if hearth_at is not None:
            (hx, hz), (nx, nz) = hearth_at
            hood = _rect(hx, hz, nz, -nx, SIZE["hearth"][0], SIZE["hearth"][1]).buffer(0.4)
        door = Point(room.door_mid).buffer(DOOR_ZONE_M)
        for a, (ux, uz), wall_len in _walls(room):
            nx, nz = -uz, ux
            t = length / 2 + 0.3
            while t <= wall_len - length / 2 - 0.3:
                c = (a[0] + ux * t + nx * HANG_OUT_M, a[1] + uz * t + nz * HANG_OUT_M)
                t += STEP_M
                shape = _rect(c[0], c[1], ux, uz, length, 0.3)
                if not room.poly.buffer(-0.05).contains(shape) or shape.intersects(door):
                    continue
                if hood is not None and shape.intersects(hood):
                    continue
                if any(shape.distance(q) < 0.6 for q in room.hanging):
                    continue
                room.hanging.append(shape)
                self.prop(kind, c, (nx, nz), None, height=room.ceiling - 0.02)
                return
        self.fail(f"prop {kind}")

    def weapons(self, centre: tuple[float, float], front: tuple[float, float]) -> None:
        """The blades on the weapon board: the items' own models (F6), point down, flat against
        the wall (item +Y down, its flat side +X towards the room, its edge +Z along the wall)."""
        from gothar_worldgen.mobs import WEAPON_ITEMS, WEAPON_PEGS

        nx, nz = front
        ux, uz = nz, -nx
        # rotation with columns item X -> (nx, 0, nz), item Y -> (0, -1, 0), item Z -> (ux, 0, uz)
        m = ((nx, 0.0, ux), (0.0, -1.0, 0.0), (nz, 0.0, uz))
        rot = _matrix_quat(m)
        for k, ((px, py), item) in enumerate(zip(WEAPON_PEGS, WEAPON_ITEMS, strict=True)):
            pos = (centre[0] + ux * px + nx * 0.03, centre[1] + uz * px + nz * 0.03)
            name = f"PROP_{self.tag}_WAFFE_{k + 1}"
            self.plan.vobs.append({"key": f"use:{name}", "name": name, "type": "mesh",
                                   "pos": [pos[0], self.room.floor + py, pos[1]], "rot": rot,
                                   "mesh": item})  # fmt: skip

    def counter_group(self) -> None:
        """A trader's counter: a shelf at the wall, an aisle, the counter facing the room; the
        aisle opens at one end (``WP_…_THEKE``), the trader stands behind the counter. Shelf and
        counter sit off the middle towards the other end; mirrored where the shelf would stand
        before a window. Where the group has no room, the counter without the shelf (the
        trader's back to the wall)."""
        room = self.room
        sd = PROP_SIZE["shelf"][1]

        def axis(n: Pt, side: float) -> Pt:  # along the wall, towards the shelf's end
            return side * n[1], -side * n[0]

        def parts(c: Pt, n: Pt, side: float, back: float) -> tuple[Pt, float]:
            """The aisle's open end (the waypoint) and the aisle's offset behind the middle."""
            ux, uz = axis(n, side)
            aisle = (GROUP_D - sd + back) / 2 - back - AISLE_M / 2
            wp = (c[0] - ux * (GROUP_L / 2 - 0.45) - n[0] * aisle,
                  c[1] - uz * (GROUP_L / 2 - 0.45) - n[1] * aisle)  # fmt: skip
            return wp, aisle

        def shelf_at(c: Pt, n: Pt, side: float) -> Polygon:  # the tall part: off the windows
            ux, uz = axis(n, side)
            x = c[0] + ux * COUNTER_ALONG_M - n[0] * (GROUP_D / 2 - sd / 2)
            z = c[1] + uz * COUNTER_ALONG_M - n[1] * (GROUP_D / 2 - sd / 2)
            return _rect(x, z, ux, uz, *PROP_SIZE["shelf"])

        sides: dict[Pt, float] = {}  # the side that fits, by the spot's centre
        spot, back = None, sd
        for back in (sd, 0.0):  # with the shelf, else without

            def ok(_s: Polygon, c: Pt, n: Pt, back: float = back) -> bool:
                for side in (1.0, -1.0):
                    if room.reachable(parts(c, n, side, back)[0]) and not (
                        back and room.before_window(shelf_at(c, n, side))
                    ):
                        sides[c] = side
                        return True
                return False

            spot = _against_wall(room, "counter_group", facing=room.door_mid,
                                 size=(GROUP_L, GROUP_D - sd + back), accept=ok)  # fmt: skip
            if spot is not None:
                break
        if spot is None:
            self.fail("prop counter")
            return
        shape, c, (nx, nz) = spot
        depth = GROUP_D - sd + back
        side = sides[c]
        wp, aisle = parts(c, (nx, nz), side, back)
        ux, uz = axis((nx, nz), side)
        along = (c[0] + ux * COUNTER_ALONG_M, c[1] + uz * COUNTER_ALONG_M)
        if back:
            shelf_c = (along[0] - nx * (depth / 2 - sd / 2), along[1] - nz * (depth / 2 - sd / 2))
            self.prop("shelf", shelf_c, (nx, nz), _rect(*shelf_c, ux, uz, *PROP_SIZE["shelf"]))
        counter_c = (along[0] + nx * (depth / 2 - 0.32), along[1] + nz * (depth / 2 - 0.32))
        self.prop("counter", counter_c, (nx, nz), _rect(*counter_c, ux, uz, 1.82, 0.66))
        stand = (along[0] - nx * aisle, along[1] - nz * aisle)
        room.stands.insert(0, (stand, (nx, nz)))
        self.keep_way(wp)  # the way to the aisle's open end stays free of table and beds
        room.keep = room.keep.union(LineString([wp, stand]).buffer(AISLE_M / 2 - 0.05))
        name = f"WP_{self.tag}_THEKE"
        self.plan.places.append({"kind": "wp", "name": name, "house": self.h.id,
                                 "pos": [wp[0], wp[1]], "dir": [ux, uz], "y": room.floor,
                                 "link": f"WP_{self.tag}"})  # fmt: skip

    def build(self, spec: InsideSpec, routine_wp: str,
              through: tuple[str, tuple[float, float]] | None = None) -> None:  # fmt: skip
        """Furnish the room; its waypoints: through the house door (linked to ``routine_wp``) or,
        for a chamber, ``through`` the passage (the waypoint it is linked to, the passage)."""
        room, h = self.room, self.h
        hearth_at = None
        # the hearth first: the furniture keeps out of its way and out of the view on it
        if spec.hearth:
            room_beside = (
                (lambda _s, c, n: self.beside_hearth(c, n))
                if any(k == "bellows" for k, _ in spec.props)
                else None
            )  # a smithy: bellows beside it
            hearth_spot = _against_wall(room, "hearth", facing=room.door_mid, accept=room_beside)
            if hearth_spot is None and room_beside is not None:
                hearth_spot = _against_wall(room, "hearth", facing=room.door_mid)
            if hearth_spot is None:
                self.fail("hearth")
            else:
                shape, centre, front = hearth_spot
                model = spec.hearth_model
                self.vob("mesh", f"PROP_{self.tag}_HERD", centre, front, mesh=f"props/{model}.glb")
                light = {"light": dict(LIGHT["hearth"])}
                self.vob("light", f"LIGHT_{self.tag}_HERD", centre, front,
                         height=room.floor + 0.9, components=light)  # fmt: skip
                room.taken.append(shape)
                room.tall.append(shape)
                hearth_at = (centre, front)
                # keep the way to the fire and the view on it from the door free of furniture
                reach = SIZE["hearth"][1] / 2 + SLOT["hearth"]
                fire = (centre[0] + front[0] * reach, centre[1] + front[1] * reach)
                room.keep = room.keep.union(LineString([room.entry, fire]).buffer(0.6))
                if model == "oven":  # the baker sells beside the oven, facing the room
                    ux, uz = front[1], -front[0]
                    for side in (1.0, -1.0):
                        at = (
                            fire[0] + side * ux * OVEN_STAND_M,
                            fire[1] + side * uz * OVEN_STAND_M,
                        )
                        if room.poly.buffer(-0.4).contains(Point(at)) and not any(
                            t.distance(Point(at)) < 0.4 for t in room.taken
                        ):
                            room.stands.append((at, front))
                            break
        props = dict(spec.props)
        for kind in sorted(BY_HEARTH):  # the smithy's bellows and trough belong to the hearth
            for _ in range(props.pop(kind, 0)):
                self.place_prop(kind, hearth_at)
        if hearth_at is not None:  # every fire: firewood beside it, a pot on an open hearth
            from gothar_worldgen.mobs import HEARTH_H

            (hx, hz), front = hearth_at
            if spec.hearth_model == "hearth":
                self.prop("pot", (hx, hz), front, None, height=room.floor + HEARTH_H + 0.05)
            self.by_hearth("firewood", hearth_at)
        # the counter and the taps next: the shop's or tavern's heart, before table and beds
        if props.pop("counter", 0):
            self.counter_group()
        reach = PROP_SIZE["barrel_rack"][1] / 2 + SLOT["barrel_rack"]
        for _ in range(props.pop("barrel_rack", 0)):  # the innkeeper stands at the taps
            spot = _against_wall(room, "barrel_rack", accept=self.taps_reached)
            if spot is None:
                self.fail("prop barrel_rack")
                continue
            shape, centre, front = spot
            self.prop("barrel_rack", centre, front, shape)
            room.stands.insert(0, ((centre[0] + front[0] * reach, centre[1] + front[1] * reach),
                                   (-front[0], -front[1])))  # fmt: skip
            self.keep_way((centre[0] + front[0] * reach, centre[1] + front[1] * reach))
        for kind, n in spec.mobs:
            for _ in range(min(3, max(1, h.residents)) if n == "R" else int(n)):
                if kind == "table":
                    spot = _table_spot(room, self.passes_on)
                    if spot is None:
                        self.fail("table")
                        continue
                    block, (cx, cz), (ax, az) = spot
                    nx, nz = -az, ax  # across the table
                    self.mob("table", (cx, cz), (nx, nz))
                    self.mob("bench", (cx + nx * BENCH_OFF_M, cz + nz * BENCH_OFF_M), (nx, nz))
                    self.mob("bench", (cx - nx * BENCH_OFF_M, cz - nz * BENCH_OFF_M), (-nx, -nz))
                    room.taken.append(block)
                    self.tables.append((cx, cz))
                    self.table_axes.append((ax, az))
                    # the seats a figure fits at (named as the table's vob): ways to them, and
                    # what comes after keeps off them
                    seats = [
                        (f"TISCH_{self.counts['table']}_{k}", at)
                        for k, at in enumerate(table_seats((cx, cz), (ax, az)), start=1)
                        if _seat_free(room, at)
                    ]
                    self.seats += seats
                    self.keep_seat_ways((cx, cz), (ax, az), [at for _, at in seats])
                    continue
                if not self.wall_mob(kind):
                    self.fail(kind)
        if hearth_at:
            (hx, hz), (fx, fz) = hearth_at
            reach = SIZE["hearth"][1] / 2 + SLOT["hearth"]
            self.fp("CAMPFIRE", (hx + fx * reach, hz + fz * reach), (-fx, -fz))
        # the trade's work furniture before the freepoints (their ways would take its walls);
        # the work freepoint in front of it (the craftsman at the bench, the butcher at the block)
        work: dict[str, int] = {}
        for kind, n in spec.freepoints:
            work[kind] = work.get(kind, 0) + n
        for kind in WORK_PROPS:
            for _ in range(props.pop(kind, 0)):
                at = self.place_prop(kind, hearth_at)
                fp_kind = WORK_AT.get(kind)
                if at is None or fp_kind is None or work.get(fp_kind, 0) < 1:
                    continue
                (cx, cz), (nx, nz) = at
                reach = PROP_SIZE[kind][1] / 2 + SLOT.get(kind, 0.6)
                self.fp(fp_kind, (cx + nx * reach, cz + nz * reach), (-nx, -nz))
                work[fp_kind] -= 1
        for kind, _ in spec.freepoints:
            n, work[kind] = work.get(kind, 0), 0
            for _ in range(n):
                if kind == "STAND" and room.stands:
                    pos, d = room.stands.pop(0)
                    self.fp(kind, pos, d)
                    continue
                spots = _free_floor(room, kind)
                if spots is None:
                    self.fail(f"FP_{kind}")
                    continue
                for pos, d in spots:
                    self.fp(kind, pos, d)
        for place in [p for p in self.plan.places if p["house"] == h.id and p["kind"] == "fp"]:
            self.keep_way((place["pos"][0], place["pos"][1]))
        props["stool"] = self.set_tables(props.get("stool", 0))
        for kind, n in props.items():
            for _ in range(n):
                self.place_prop(kind, hearth_at)
        failed = len(self.plan.failed)
        for kind, n in spec.stock:  # a chamber's stores: as many as fit
            for _ in range(n):
                self.place_prop(kind, hearth_at)
        del self.plan.failed[failed:]
        # the lights last: windows, candles on the tables, lanterns where nothing tall stands
        self.window_lights()
        if spec.bedside:
            self.bedside_candle()
        self.candles()
        if through is not None:
            self.chamber_waypoints(*through)
            self.near_waypoints()
            return
        # waypoints: in the middle of the door (linked to the routine waypoint outside), then
        # just inside it (linked to the door's): a figure lines up before the narrow passage
        # in front of it first (on the ground outside): through the opening straight, not across
        # a jamb towards a routine waypoint off to one side
        base = f"WP_{self.tag[: -len('_INNEN')]}"
        door_name = f"{base}_TUER"
        vx = room.door_mid[0] - room.inward[0] * OUTSIDE_WP_M
        vz = room.door_mid[1] - room.inward[1] * OUTSIDE_WP_M
        self.plan.places.append({"kind": "wp", "name": f"{base}_VOR", "house": h.id,
                                 "pos": [vx, vz], "dir": [room.inward[0], room.inward[1]],
                                 "link": routine_wp})  # fmt: skip
        dx = room.door_mid[0] - room.inward[0] * DOOR_WP_IN_M
        dz = room.door_mid[1] - room.inward[1] * DOOR_WP_IN_M
        self.plan.places.append({"kind": "wp", "name": door_name, "house": h.id,
                                 "pos": [dx, dz], "dir": [room.inward[0], room.inward[1]],
                                 "y": room.floor, "link": f"{base}_VOR"})  # fmt: skip
        wx, wz = room.entry
        self.plan.places.append({"kind": "wp", "name": f"WP_{self.tag}", "house": h.id,
                                 "pos": [wx, wz], "dir": [room.inward[0], room.inward[1]],
                                 "y": room.floor, "link": door_name})  # fmt: skip
        self.near_waypoints()
        if h.owner:
            self.private_area()

    def wall_mob(self, kind: str) -> bool:
        """A mob with its back to a wall (bed, chest, ...); False if there is no room."""
        room = self.room
        wall_spot = _against_wall(room, kind)
        if wall_spot is None:
            return False
        shape, centre, front = wall_spot
        self.mob(kind, centre, front)
        room.taken.append(shape)
        if kind == "bed":
            self.beds.append((centre, front))
            out = BED_SLOT_M + SLOT_OUT_M
            at = (centre[0] + front[0] * out, centre[1] + front[1] * out)
            self.seats.append((f"BED_{self.counts['bed']}", at))  # named as the bed's vob
        reach = (SIZE.get(kind) or (0.0, 0.6))[1] / 2 + SLOT.get(kind, 0.6)
        self.keep_way((centre[0] + front[0] * reach, centre[1] + front[1] * reach))
        if kind == "chest":  # a counter: the trader stands at its slot
            reach = SIZE["chest"][1] / 2 + SLOT["chest"]
            slot = (centre[0] + front[0] * reach, centre[1] + front[1] * reach)
            room.stands.append((slot, (-front[0], -front[1])))
        return True

    def sees(self, a: Pt, b: Pt, spare: float = 0.0, seat: bool = False) -> bool:
        """A figure walks from ``a`` straight to the freepoint ``b``: inside the room, past the
        stairs and the furniture (the freepoint's own furniture just behind it does not count);
        ``spare``: more room on either side; ``seat``: ``b`` is the place beside a bed or at a
        table (its furniture stands clear of it, all else counts), from a waypoint, over the
        furs on the floor and past the boards on the walls (they have no collision)."""
        room = self.room
        line = LineString([a, b])
        if not room.poly.buffer(-0.2).contains(line):
            return False
        end = Point(b).buffer(0.0 if seat else FP_LANE_M + 0.15)
        lane = line.buffer(FP_LANE_M).difference(end)
        narrow = lane
        if spare > 0.0:  # the room to spare on the way, not where it sets off
            wide = line.buffer(FP_LANE_M + spare).difference(Point(a).buffer(FP_LANE_M + spare))
            lane = lane.union(wide.difference(end))
        steps = [room.steps] if room.steps is not None else []
        props = [t for t in room.props if not (seat and (t in room.flat or t in room.boards))]
        things = [*steps, *room.taken, *props]
        if seat:  # past the stairwell's rail (it has its allowance), from a waypoint beside it
            off = narrow.difference(Point(a).buffer(SEAT_START_M))
            return not any((off if t in room.rail else lane).intersects(t) for t in things)
        return not any(lane.intersects(t) for t in things)

    def near_waypoints(self) -> None:
        """Every freepoint of the room gets a waypoint at most ``FP_NEAR_M`` from it in a free
        line (the engine plans again from the waynet after a figure got stuck and walks to a
        freepoint only from such a waypoint): if none of the room's is near enough, one on the
        way from the room's waypoint (``WP_…_VOR_<TYPE>_<NN>``), round the stairs and the
        furniture over corners (``…_UM``) where the straight way is blocked."""
        room, h = self.room, self.h
        tag = f"_{self.tag}_"
        mine = [p for p in self.plan.places if p["house"] == h.id and p["kind"] == "wp"
                and abs(p.get("y", math.inf) - room.floor) < 0.05
                and room.poly.buffer(0.05).contains(Point(p["pos"]))]  # fmt: skip
        for place in [p for p in self.plan.places if p["kind"] == "fp" and tag in p["name"]]:
            at = (place["pos"][0], place["pos"][1])
            near = [w for w in mine if math.dist(w["pos"], at) <= FP_NEAR_M
                    and self.sees((w["pos"][0], w["pos"][1]), at)]  # fmt: skip
            if near:
                continue
            kind, nn = place["name"][3:].split("_LEO_")[0], place["name"].rsplit("_", 1)[1]
            base = f"WP_{self.tag}_VOR_{kind}_{nn}"
            start, link = room.entry, f"WP_{self.tag}"
            corners: list[Pt] = []
            if not self.sees(start, at):
                outside = room.poly.convex_hull.difference(room.poly)  # inner corners
                things = [*([room.steps] if room.steps is not None else []), *room.taken,
                          *room.props, outside]  # fmt: skip
                corners = _detour(start, at, unary_union(things), room.poly, sample=True,
                                  clear_m=FP_CLEAR_M)  # fmt: skip
            last = corners[-1] if corners else start
            d = math.dist(last, at)
            for k, c in enumerate(corners, start=1):
                name = f"{base}_UM" + (f"_{k}" if k > 1 else "")
                self.add_wp(name, c, link)
                link = name
            if d > FP_NEAR_M - 0.2:  # one more on the last leg, before the freepoint
                t = (d - (FP_NEAR_M - 0.5)) / d
                last = (last[0] + (at[0] - last[0]) * t, last[1] + (at[1] - last[1]) * t)
                self.add_wp(base, last, link)
                mine.append(self.plan.places[-1])
            if not self.sees(last, at):
                self.plan.failed.append({"house": h.id, "what": f"way to {place['name']}",
                                         "reason": "no free line"})  # fmt: skip
        self.seat_waypoints()

    def seat_waypoints(self) -> None:
        """The places beside the beds and at the tables: the engine walks there from the nearest
        waypoint it sees, a sphere of the figure's radius (here with some room to spare); where
        none of the room's waypoints sees one, a way to it (``WP_…_VOR_BED_<n>``,
        ``WP_…_VOR_TISCH_<n>_<k>``)."""
        room, h = self.room, self.h
        mine = [p for p in self.plan.places if p["house"] == h.id and p["kind"] == "wp"
                and abs(p.get("y", math.inf) - room.floor) < 0.05
                and room.poly.buffer(0.05).contains(Point(p["pos"]))]  # fmt: skip
        for what, at in self.seats[self.seats_done :]:
            if any(self.sees((w["pos"][0], w["pos"][1]), at, SEAT_SPARE_M, True) for w in mine):
                continue
            # one waypoint the room's waypoint sees and which sees the place: the shortest way
            start = room.entry
            inner = room.poly.buffer(-(FP_LANE_M + SEAT_SPARE_M))
            x0, z0, x1, z1 = inner.bounds if not inner.is_empty else (0.0, 0.0, 0.0, 0.0)
            best: tuple[float, Pt] | None = None
            for x in np.arange(x0, x1 + 1e-9, SEAT_STEP_M):
                for z in np.arange(z0, z1 + 1e-9, SEAT_STEP_M):
                    q = (round(float(x), 3), round(float(z), 3))
                    d = math.dist(start, q) + math.dist(q, at)
                    if best is not None and d >= best[0]:
                        continue
                    if not inner.contains(Point(q)):
                        continue
                    if self.sees(start, q, SEAT_SPARE_M, True) and self.sees(
                        q, at, SEAT_SPARE_M, True
                    ):
                        best = (d, q)
            link, way = f"WP_{self.tag}", [best[1]] if best is not None else []
            if best is None:  # round the furniture, from any of the room's waypoints
                sources = [(w["name"], (w["pos"][0], w["pos"][1])) for w in mine]
                link, way = self.way_round([(link, start), *sources], at)
            if not way:
                self.plan.failed.append({"house": h.id, "what": f"way to {what}",
                                         "reason": "no free line"})  # fmt: skip
                continue
            for k, q in enumerate(way, start=1):  # ``…_UM``, ``…_UM_2`` on the way
                um = "" if k == len(way) else "_UM" + (f"_{k}" if k > 1 else "")
                self.add_wp(f"WP_{self.tag}_VOR_{what}{um}", q, link)
                link = self.plan.places[-1]["name"]
                mine.append(self.plan.places[-1])
        self.seats_done = len(self.seats)

    def way_round(self, sources: Sequence[tuple[str, Pt]], at: Pt) -> tuple[str, list[Pt]]:
        """Waypoints from one of the waypoints ``sources`` (name, position) round the furniture
        to the place ``at``, all legs in free lines as ``seat_waypoints`` checks them: the
        shortest way over the room's grid (``_Grid``; its points a source sees count as free:
        beside the stairwell's rail, its allowance), then as few of its points as see each
        other; (source, points), no points if there is no way."""
        g = _Grid(self.room)

        def seen(p: Pt, first: bool) -> dict[GridNode, float]:  # grid points in a line
            near = [n for n in g.nodes if math.dist(g.point(n), p) <= SEAT_END_M]
            return {n: math.dist(g.point(n), p) for n in near
                    if self.sees(*((p, g.point(n)) if first else (g.point(n), p)),
                                 SEAT_SPARE_M, True)}  # fmt: skip

        starts: dict[GridNode, tuple[float, int]] = {}
        for k, (_, p) in enumerate(sources):
            for n, d in seen(p, True).items():
                g.free.add(n)
                if d < starts.get(n, (math.inf, 0))[0] - 1e-9:
                    starts[n] = (d, k)
        dist, before, root = g.dijkstra(starts)
        reached = [(dist[n] + d, n) for n, d in sorted(seen(at, False).items()) if n in dist]
        if not reached:
            return sources[0][0], []
        n = min(reached)[1]
        name, here = sources[root[n]]
        path = [*g.path(n, before), at]
        way: list[Pt] = []
        while not self.sees(here, at, SEAT_SPARE_M, True):
            ahead = [k for k, q in enumerate(path) if self.sees(here, q, SEAT_SPARE_M, True)]
            if not ahead or len(way) >= SEAT_MAX_WAY:
                return name, []
            here = path[max(ahead)]
            way.append(here)
            path = path[max(ahead) + 1 :]
        return name, way

    def keep_seat_ways(self, c: Pt, axis: Pt, seats: Sequence[Pt]) -> None:
        """The seats of the table at ``c`` and the walks along its sides to them, past its ends,
        stay free of what is placed after them (stores, props, beds)."""
        room, reach = self.room, FP_LANE_M + SEAT_SPARE_M
        (ax, az), along = axis, SIZE["table"][0] / 2 + SEAT_PASS_M
        for at in seats:
            side = (at[0] - c[0]) * -az + (at[1] - c[1]) * ax  # across the table
            m = (c[0] - az * side, c[1] + ax * side)
            lane = LineString([(m[0] - ax * along, m[1] - az * along),
                               (m[0] + ax * along, m[1] + az * along)])  # fmt: skip
            room.keep = room.keep.union(Point(at).buffer(reach)).union(
                lane.buffer(reach).intersection(room.poly)
            )

    def add_wp(self, name: str, pos: Pt, link: str) -> None:
        self.plan.places.append({"kind": "wp", "name": name, "house": self.h.id,
                                 "pos": [pos[0], pos[1]], "dir": [0.0, 1.0],
                                 "y": self.room.floor, "link": link})  # fmt: skip

    def chamber_waypoints(self, link: str, mid: tuple[float, float]) -> None:
        """In the passage (linked to the room before it), then just inside the chamber; up the
        stairs (``mid`` None): just inside the room, linked to the head of the stairs."""
        room, h = self.room, self.h
        name = link
        if mid is not None:
            name = f"WP_{self.tag}_DURCHGANG"
            self.plan.places.append({"kind": "wp", "name": name, "house": h.id,
                                     "pos": [mid[0], mid[1]],
                                     "dir": [room.inward[0], room.inward[1]],
                                     "y": room.floor, "link": link})  # fmt: skip
        wx, wz = room.entry
        self.plan.places.append({"kind": "wp", "name": f"WP_{self.tag}", "house": h.id,
                                 "pos": [wx, wz], "dir": [room.inward[0], room.inward[1]],
                                 "y": room.floor, "link": name})  # fmt: skip

    def private_area(self) -> None:
        """A box trigger over the room naming its owner (world.md ``trigger.owner``)."""
        room = self.room
        rect = room.poly.minimum_rotated_rectangle
        rc = list(rect.exterior.coords)[:4]
        e1 = (rc[1][0] - rc[0][0], rc[1][1] - rc[0][1])
        e2 = (rc[2][0] - rc[1][0], rc[2][1] - rc[1][1])
        ln1, ln2 = math.hypot(*e1), math.hypot(*e2)
        half_h = (room.ceiling - room.floor) / 2
        c = rect.centroid
        size = [round(ln1 / 2, 3), round(half_h, 3), round(ln2 / 2, 3)]  # local x along e1
        self.vob("trigger", f"TRIGGER_{self.tag}", (c.x, c.y), (e2[0] / ln2, e2[1] / ln2),
                 height=room.floor + half_h,
                 components={"trigger": {"shape": "box", "halfExtents": size,
                                         "owner": self.h.owner}})  # fmt: skip


def plan_inside(houses: Sequence[House], specs: dict[str, InsideSpec],
                index: dict[str, Any], routine_wps: dict[str, str],
                bodies: Sequence[tuple[str, Polygon]] = ()) -> InsidePlan:  # fmt: skip
    """Everything inside the enterable houses (those with ``interior`` in the index); ``bodies``
    (vob name, section) are the world's collision bodies: those of other vobs reaching into a room
    (a town wall, a neighbour) are cut off it, the house's own and the mobs' are not. With an
    upper storey (``interior.upper``, W7) the beds and chests go upstairs."""
    from gothar_worldgen.buildings.stairs import stair_from_json

    plan = InsidePlan()
    rooms = {e["id"]: e for e in index.get("entries", []) if e.get("interior")}
    for h in houses:
        if h.inside and h.id in rooms:
            own = f"BLD_{h.id}"
            others = [
                poly
                for owner, poly in bodies
                if owner != own and not owner.startswith(("MOB_", "PROP_"))
            ]
            spec = specs.get(f"{h.use}:{h.trade}") or specs.get(h.use, InsideSpec())
            e = rooms[h.id]
            r = e["interior"]
            st = stair_from_json(r["stairs"]) if r.get("stairs") and r.get("upper") else None
            ground, upstairs = spec, None
            if st is not None:
                ground, upstairs = _split_upstairs(spec, h.residents)
            parts = r.get("rooms")
            before = len(plan.failed)
            if not parts:
                built = {"INNEN": _room(e, others)}
                stair_way = _with_stairs(built, st, "INNEN")
                house = _House(plan, h, built["INNEN"])
                house.build(replace(ground, stock=[]), routine_wps.get(h.id, ""))  # no chamber
                stairs_room = f"WP_{room_tag(h)}"
            else:
                stairs_room, stair_way = _divided(plan, h, e, ground, routine_wps.get(h.id, ""),
                                                  others, st)  # fmt: skip
            if st is not None and upstairs is not None:
                _to_chamber(plan, h, before, upstairs, freepoints=False)  # no room below: up
                _upper(plan, h, e, upstairs, st, stairs_room, others, stair_way)
    return plan


UPSTAIRS_MOBS = {"bed", "chest"}  # with an upper storey these go up (bedrooms)
UPSTAIRS_PROPS = {"fur", "wall_hanging"}


def _split_upstairs(spec: InsideSpec, residents: int) -> tuple[InsideSpec, InsideSpec]:
    """Downstairs keeps the hearth, the tables, the freepoints and the stores; beds, chests,
    furs and hangings go upstairs."""
    down = InsideSpec(freepoints=list(spec.freepoints), hearth=spec.hearth,
                      hearth_model=spec.hearth_model, stock=list(spec.stock))  # fmt: skip
    up = InsideSpec()
    for kind, n in spec.mobs:
        (up if kind in UPSTAIRS_MOBS else down).mobs.append((kind, n))
    for kind, n in spec.props:
        (up if kind in UPSTAIRS_PROPS else down).props.append((kind, n))
    return down, up


DETOUR_CLEAR_M = 0.6  # a way round the stairs or their opening keeps this far from them (rails)
STAIRS_FRONT_M = 0.7  # the place before the stairs' foot: this far out from the steps
COVER_IN_M = 0.1  # a freepoint this far inside the room's indoor boxes
PASSAGE_FRONT_M = 0.7  # the place before a passage: this far out from it (straight through)
DETOUR_START_M = 0.2  # its first and last leg less: the waypoint at the stairs' head is at the
# edge, a passage may be close
DETOUR_CORNER_M = 1.0  # its corners this far out from them
# upstairs the opening has a rail on its edge (5 cm thick): a straight way passing nearer than
# the physics cylinder (0.3 m) plus the rail and a margin snags on the rail's end (ZjV, W7)
RAIL_CLEAR_M = 0.4
FP_NEAR_M = 3.0  # a freepoint has a waypoint this near in a free line (engine's strict replan)
FP_LANE_M = 0.3  # the engine's walkable line: spheres this wide (EngineNpcs.cpp)
FP_CLEAR_M = 0.4  # a way to a freepoint round solid steps (no rail): this far from them
SEAT_SPARE_M = 0.1  # a way to the place beside a bed or at a table: this much more room either side
SEAT_STEP_M = 0.1  # where its waypoint may go: a grid this fine over the room
SEAT_END_M = 2.5  # a way round the furniture: from the grid points this near its ends
SEAT_PASS_M = 0.6  # the walk along a table's side stays free this far past its ends
SEAT_MAX_WAY = 6  # ... over at most this many waypoints
SEAT_START_M = 0.55  # at the stairwell's rail the line counts from this far on (its allowance)
SLOT_OUT_M = 0.3  # an NPC walks to a point this far outside the slot (EngineNpcMobs.cpp)
BED_SLOT_M = 0.75  # the bed's slot this far in front of its origin (data/mobs.toml)
TABLE_SLOTS = ((-0.4, 1.1), (0.4, 1.1), (-0.4, -1.1), (0.4, -1.1))  # (along, across), mobs.toml
DETOUR_SAMPLE_M = 0.5  # without a way over the corners: places this far apart along the sides


def _detour(a: tuple[float, float], b: tuple[float, float], obstacle: Polygon,
            room: Polygon, sample: bool = False, clear_m: float = DETOUR_CLEAR_M,
            start_m: float = DETOUR_START_M) -> list[tuple[float, float]]:  # fmt: skip
    """Corners a straight way from ``a`` to ``b`` takes round ``obstacle`` (stairs, the opening
    in the floor above them) inside ``room``; empty if the straight way is clear (the engine
    walks the waynet's edges as they are, unchecked). With ``sample``, where no way over the
    corners is found, places along the sides too (a corner beyond a wall). ``clear_m``: how far
    the legs keep from it (less round solid steps than round a rail); ``start_m``: how near the
    straight way may pass before it goes round."""
    zone = obstacle.buffer(clear_m)
    near = obstacle.buffer(start_m)
    if not LineString([a, b]).intersects(near):
        return []
    inside = room.buffer(-0.3)
    grown = obstacle.buffer(DETOUR_CORNER_M, join_style="mitre")
    ring = [q for g in getattr(grown, "geoms", [grown]) for q in g.exterior.coords[:-1]]
    corners = [(x, z) for x, z in ring if inside.contains(Point(x, z))]

    # legs at the ends may pass close; an end on the obstacle's edge (the head of the stairs) is
    # left by them, so a small circle round it does not count
    keep_a = near.difference(Point(a).buffer(start_m + 0.1))
    keep_b = near.difference(Point(b).buffer(start_m + 0.1))

    def clear(p: tuple[float, float], q: tuple[float, float]) -> bool:
        seg = LineString([p, q])
        keep = keep_a if p == a else keep_b if q == b else zone
        return not seg.intersects(keep) and room.buffer(0.15).contains(seg)  # ends at passages

    best = _shortest(a, b, corners, clear)
    if best is None and sample:  # a corner beyond a wall (a head at the wall): along the sides
        out = obstacle.buffer(max(clear_m + 0.1, DETOUR_START_M + 0.3) if clear_m < DETOUR_CLEAR_M
                              else DETOUR_CORNER_M, join_style="mitre")  # fmt: skip
        along = []
        for rim in (g.exterior for g in getattr(out, "geoms", [out])):
            n = max(4, int(rim.length / DETOUR_SAMPLE_M))
            along += [rim.interpolate(k * rim.length / n) for k in range(n)]
        more = [(q.x, q.y) for q in along if inside.contains(q)]
        best = _shortest(a, b, corners + [q for q in more if q not in corners], clear)
    return [] if best is None else best


def _shortest(a: Pt, b: Pt, corners: Sequence[Pt],
              clear: Callable[[Pt, Pt], bool]) -> list[Pt] | None:  # fmt: skip
    """The shortest way from ``a`` to ``b`` over one or two of ``corners`` with ``clear`` legs."""
    best: tuple[float, list[Pt]] | None = None
    for c in corners:
        if clear(a, c) and clear(c, b):
            d = math.dist(a, c) + math.dist(c, b)
            if best is None or d < best[0]:
                best = (d, [c])
    for c in corners:
        if not clear(a, c):
            continue
        for e in corners:
            if c != e and clear(c, e) and clear(e, b):
                d = math.dist(a, c) + math.dist(c, e) + math.dist(e, b)
                if best is None or d < best[0]:
                    best = (d, [c, e])
    return None if best is None else best[1]


def _round_about(plan: InsidePlan, h: House, base: str, a: str, b: str, start: tuple[float, float],
                 mid: tuple[float, float], obstacle: Polygon | None, room: _Room,
                 floor: float, axis: Pt | None = None,
                 clear: float = DETOUR_START_M) -> str:  # fmt: skip
    """The waypoint a chamber's passage links to: the room's own, or the last of the corners
    round the ``obstacle`` (``WP_…_<a>_UM_<b>``) when the straight way would cross it, then the
    place square before the passage (``WP_…_<b>_DURCHGANG_VOR``, with its ``axis``): a figure
    goes through the opening straight, not across a jamb; the way stays clear of furniture."""
    link = f"WP_{base}_{a}"
    corners: list[tuple[float, float]] = []
    front = None
    if axis is not None:  # the axis points into b where room a lies behind the passage
        side = (
            1.0
            if room.poly.contains(Point(mid[0] - axis[0] * 0.5, mid[1] - axis[1] * 0.5))
            else -1.0
        )
        q = (mid[0] - side * axis[0] * PASSAGE_FRONT_M, mid[1] - side * axis[1] * PASSAGE_FRONT_M)
        if room.poly.buffer(-0.2).contains(Point(q)) and math.dist(q, start) > 0.3:
            front = q
    goal = front or mid
    near = obstacle.buffer(clear) if obstacle is not None else None
    if near is not None and LineString([start, goal]).intersects(near):
        s = start
        if near.contains(Point(start)):  # on the top steps: first off them onto the landing
            for k in range(1, 40):
                q = (start[0] + room.inward[0] * 0.1 * k, start[1] + room.inward[1] * 0.1 * k)
                if not obstacle.buffer(clear + 0.1).contains(Point(q)):
                    s = q
                    corners.append(q)
                    break
        corners += _detour(s, goal, obstacle, room.poly, sample=True, start_m=clear)
        last = corners[-1] if corners else start
        if LineString([last, goal]).intersects(obstacle.buffer(-0.05)):
            plan.failed.append({"house": h.id, "what": f"way {a} to {b}",
                                "reason": "round the stairs"})  # fmt: skip
    path = [start, *corners, *([front] if front else []), mid]
    for k, c in enumerate(corners, start=1):
        name = f"WP_{base}_{a}_UM_{b}" + (f"_{k}" if k > 1 else "")
        plan.places.append({"kind": "wp", "name": name, "house": h.id, "pos": [c[0], c[1]],
                            "dir": [0.0, 1.0], "y": floor, "link": link})  # fmt: skip
        link = name
    if front is not None:
        name = f"WP_{base}_{b}_DURCHGANG_VOR"
        d = (mid[0] - front[0], mid[1] - front[1])
        n = math.hypot(*d)
        plan.places.append({"kind": "wp", "name": name, "house": h.id, "pos": [front[0], front[1]],
                            "dir": [d[0] / n, d[1] / n], "y": floor, "link": link})  # fmt: skip
        link = name
    for p, q in zip(path, path[1:], strict=False):
        room.keep = room.keep.union(LineString([p, q]).buffer(REACH_R_M))
    return link


def _stairs_room(r: dict[str, Any], st: Any) -> str:  # noqa: ANN401  stairs.Stair
    """The room (index name) the stairs rise in: by the rooms' outlines in the index (the rooms
    built may be cut back at walls)."""
    parts = r.get("rooms") or [{"name": "INNEN", "ring": r["ring"]}]
    here = st.footprint.centroid
    return min(parts, key=lambda q: Polygon(q["ring"]).distance(here))["name"]


def _with_stairs(built: dict[str, _Room], st: Any,  # noqa: ANN401  stairs.Stair
                 where: str = "INNEN") -> list[tuple[str, Pt]]:  # fmt: skip
    """The stairs stand in the room ``where`` they rise in: their steps taken, the landing before
    them and the way to it kept clear. Returns the places of that way: corners (``UM``) where
    the straight one would leave the room or cross the steps, then the place square before the
    foot (``VOR``): a figure steps onto the stairs straight, not along their edge."""
    if st is None:
        return []
    foot = Point(st.foot_point)
    for name, room in built.items():
        if name == where:
            room.taken.append(st.footprint)
            room.steps = st.footprint
            room.tall.append(st.footprint)
            edge = st.footprint.exterior.interpolate(st.footprint.exterior.project(foot))
            away = (foot.x - edge.x, foot.y - edge.y)
            d = math.hypot(*away)
            away = (away[0] / d, away[1] / d) if d > 1e-6 else (-st.up[0], -st.up[1])
            # a foot beside the stairs (entered from the side) whose straight way would run along
            # their edge: a place before the foot, straight out from the steps, else across
            front = None
            brush = LineString([room.entry, st.foot_point]).buffer(REACH_R_M)
            dirs = (away, (-away[1], away[0]), (away[1], -away[0]))
            for ax, az in dirs if st.side_entry and brush.intersects(st.footprint) else ():
                q = (foot.x + ax * STAIRS_FRONT_M, foot.y + az * STAIRS_FRONT_M)
                ok = room.poly.buffer(-0.25).contains(Point(q))
                if (
                    ok
                    and st.footprint.distance(Point(q)) >= 0.3
                    and not LineString([q, st.foot_point]).intersects(st.footprint)
                ):
                    front = q
                    break
            goal = front or st.foot_point
            corners = _inside_way(room.entry, goal, room.poly, st.footprint)
            way = [("UM", c) for c in corners] + ([("VOR", front)] if front else [])
            path = [room.entry, *(c for _, c in way), st.foot_point]
            for a, b in zip(path, path[1:], strict=False):
                room.keep = room.keep.union(LineString([a, b]).buffer(REACH_R_M))
            room.keep = room.keep.union(st.foot_landing).union(foot.buffer(0.6))
            return way
    return []


def _inside_way(a: Pt, b: Pt, poly: Polygon, steps: Polygon) -> list[Pt]:
    """Corners of a way from ``a`` to the stairs' foot ``b`` inside ``poly``: round the
    ``steps`` (stairs rising towards the door) and the inner corner of an L-shaped room."""
    lane = LineString([a, b]).buffer(REACH_R_M)
    hit = [steps] if lane.intersects(steps) else []
    if not poly.buffer(-REACH_R_M).contains(LineString([a, b])):
        outside = poly.convex_hull.difference(poly)
        pieces = [g for g in getattr(outside, "geoms", [outside]) if isinstance(g, Polygon)]
        hit += [g for g in pieces if g.intersects(lane)]
    # through the flight itself (not only over its toe or edge): round it along its sides too
    through = LineString([a, b]).intersects(steps.buffer(-0.3))
    return _detour(a, b, unary_union(hit), poly, sample=through) if hit else []


def _stairs_waypoints(plan: InsidePlan, h: House, st: Any, link: str,  # noqa: ANN401
                      way: Sequence[tuple[str, Pt]] = ()) -> str:  # fmt: skip
    """Before the first step (linked to the room's waypoint, or the places of the ``way`` to it)
    and at the head of the stairs; returns the head's name."""
    base = f"WP_{room_tag(h)[: -len('_INNEN')]}"
    up = [st.up[0], st.up[1]]
    k = 0
    for kind, c in way:
        k += kind == "UM"
        name = f"{base}_TREPPE_{kind}" + (f"_{k}" if kind == "UM" and k > 1 else "")
        plan.places.append({"kind": "wp", "name": name, "house": h.id, "pos": [c[0], c[1]],
                            "dir": up, "y": st.floor, "link": link})  # fmt: skip
        link = name
    plan.places.append({"kind": "wp", "name": f"{base}_TREPPE", "house": h.id,
                        "pos": list(st.foot_point), "dir": up, "y": st.floor,
                        "link": link})  # fmt: skip
    below = f"{base}_TREPPE"
    if st.side_entry:  # from the landing beside it onto the first step, then straight up
        plan.places.append({"kind": "wp", "name": f"{base}_TREPPE_FUSS", "house": h.id,
                            "pos": list(st.at(0.1, st.width / 2)), "dir": up,
                            "y": st.floor + st.rise, "link": below})  # fmt: skip
        below = f"{base}_TREPPE_FUSS"
    head = f"{base}_TREPPE_OBEN"
    plan.places.append({"kind": "wp", "name": head, "house": h.id,
                        "pos": list(st.at(st.run + 0.35, st.width / 2)), "dir": up,
                        "y": st.top, "link": below})  # fmt: skip
    return head


def _upper(plan: InsidePlan, h: House, e: dict[str, Any], spec: InsideSpec, st: Any,  # noqa: ANN401
           link: str, others: Sequence[Polygon],
           way: Sequence[tuple[str, Pt]] = ()) -> None:  # fmt: skip
    """The upper storey: the room at the head of the stairs (the opening and its rail taken),
    its chambers through their passages; beds and chests round the rooms, chambers first."""
    r = e["interior"]
    up = dict(r["upper"])
    head = _stairs_waypoints(plan, h, st, link, way)
    parts = up["rooms"]
    order = [p["name"] for p in parts]
    base = room_tag(h)[: -len("_INNEN")]
    poly = Polygon(parts[0]["ring"])
    from gothar_worldgen.buildings.stairs import DEFAULTS

    land = DEFAULTS["landingM"]
    arrive = st.at(st.run + land / 2 - INSIDE_WP_M, st.width / 2)  # entry: the head landing
    inward = st.up
    c = poly.centroid
    path = LineString([arrive, (c.x, c.y)]).buffer(PATH_W_M / 2, cap_style="flat")
    keep = st.head_landing.union(Point(arrive).buffer(DOOR_ZONE_M)).union(path)
    hole = Polygon(r["stairs"]["opening"])
    hall = _Room(poly, float(up["floor"]), float(up["ceiling"]), keep, arrive, inward,
                 [hole.buffer(0.15)])  # fmt: skip
    hall.windows = _windows_of(up, poly)
    hall.rail = list(hall.taken)
    built: dict[str, _Room] = {order[0]: hall}
    entered: dict[str, tuple[str, Any]] = {order[0]: (head, None)}
    for p in sorted(up.get("passages", []), key=lambda q: min(order.index(n) for n in q["rooms"])):
        a, b = sorted(p["rooms"], key=order.index)
        mid = (float(p["mid"][0]), float(p["mid"][1]))
        ring = next(q["ring"] for q in parts if q["name"] == b)
        axis = (float(p["axis"][0]), float(p["axis"][1]))
        built[b] = _chamber(up, ring, mid, axis, others)
        before = built[a]
        before.exits.append(mid)
        before.keep = before.keep.union(Point(mid).buffer(DOOR_ZONE_M))
        link = _round_about(plan, h, base, a, b, before.entry, mid, hole, before,
                            float(up["floor"]), axis, RAIL_CLEAR_M)  # fmt: skip
        entered[b] = (link, mid)
    # beds and chests: the chambers first, the room at the stairs only without chambers
    rooms_for = order[1:] or order[:1]
    shares = {name: InsideSpec() for name in order}
    k = 0
    for kind, n in spec.mobs:
        count = min(3, max(1, h.residents)) if n == "R" else int(n)
        for _ in range(count):
            shares[rooms_for[k % len(rooms_for)]].mobs.append((kind, "1"))
            k += 1
    for kind, n in spec.props:
        for _ in range(n):
            shares[rooms_for[k % len(rooms_for)]].props.append((kind, 1))
            k += 1
    for k, name in enumerate(order):  # the bedrooms' set, the hall's lighter one
        sh = shares[name]
        sh.bedside = True
        if (k > 0 and name in rooms_for) or not order[1:]:  # a bedroom (or the only room)
            if any(kind == "bed" for kind, _ in sh.mobs) and not any(
                kind == "chest" for kind, _ in sh.mobs
            ):
                sh.mobs.append(("chest", "1"))  # a clothes chest
            have = {kind for kind, _ in sh.props}
            sh.props += [(kind, n) for kind, n in BEDROOM_PROPS if kind not in have]
        else:
            sh.props += [(kind, n) for kind, n in HALL_PROPS]
    for name in order:
        if name not in built:
            continue
        house = _House(plan, h, built[name], f"{base}_{name}")
        house.build(shares[name], "", entered.get(name))


def _share(spec: InsideSpec, residents: int, chambers: int) -> list[InsideSpec]:
    """The spec of the room with the door, then of each chamber: beds and chests and the stores
    (barrels, crates, sacks) go round the chambers, everything else stays in the first room."""
    first = InsideSpec(freepoints=list(spec.freepoints), hearth=spec.hearth,
                       hearth_model=spec.hearth_model)  # fmt: skip
    rest = [InsideSpec() for _ in range(chambers)]
    k = 0
    for kind, n in spec.mobs:
        count = min(3, max(1, residents)) if n == "R" else int(n)
        if kind not in CHAMBER_MOBS or not chambers:
            first.mobs.append((kind, n))
            continue
        for _ in range(count):
            rest[k % chambers].mobs.append((kind, "1"))
            k += 1
    for kind, n in spec.props:
        if kind not in CHAMBER_PROPS or not chambers:
            first.props.append((kind, n))
            continue
        for _ in range(n):
            rest[k % chambers].props.append((kind, 1))
            k += 1
    return [first, *rest]


MOVABLE_PROPS = {"workbench", "shelf", "crate", "crate_stack", "barrel", "sacks", "basket", "stool",
                 "bucket", "broom", "tool_board", "weapon_board", "wall_hanging", "cloth_shelf",
                 "clothes_hooks", "chopping_block", "potter_wheel", "bathtub"}  # fmt: skip


def _to_chamber(plan: InsidePlan, h: House, since: int, chamber: InsideSpec,
                freepoints: bool = True) -> None:  # fmt: skip
    """Tables, movable props and (with ``freepoints``) freepoints that found no room
    (``plan.failed`` from ``since``) go to the chamber instead (stairs can take much of the room
    with the door), or upstairs."""
    keep = plan.failed[:since]
    for f in plan.failed[since:]:
        what = f["what"]
        if f["house"] == h.id and what == "table":
            chamber.mobs.append(("table", "1"))
        elif f["house"] == h.id and what.startswith("prop ") and what[5:] in MOVABLE_PROPS:
            chamber.props.append((what[5:], 1))
        elif f["house"] == h.id and freepoints and what.startswith("FP_"):
            chamber.freepoints.append((what[3:], 1))
        else:
            keep.append(f)
    plan.failed[:] = keep


def _divided(plan: InsidePlan, h: House, e: dict[str, Any], spec: InsideSpec, routine_wp: str,
             others: Sequence[Polygon], st: Any = None) -> tuple[str, list[tuple[str, Pt]]]:  # noqa: ANN401  # fmt: skip
    """A divided ground storey (index ``interior.rooms``, the first with the house door): the
    passages are kept clear on both sides, each chamber is entered from the room before it.
    Returns the waypoint of the room the stairs ``st`` rise in and the way's corners to them."""
    r = e["interior"]
    parts = r["rooms"]
    order = [p["name"] for p in parts]
    base = room_tag(h)[: -len("_INNEN")]
    built: dict[str, _Room] = {parts[0]["name"]: _room(e, others, parts[0]["ring"])}
    entered: dict[str, tuple[str, tuple[float, float]]] = {}
    for p in sorted(r.get("passages", []), key=lambda q: min(order.index(n) for n in q["rooms"])):
        a, b = sorted(p["rooms"], key=order.index)  # from the room nearer the door
        mid = (float(p["mid"][0]), float(p["mid"][1]))
        ring = next(q["ring"] for q in parts if q["name"] == b)
        axis = (float(p["axis"][0]), float(p["axis"][1]))
        built[b] = _chamber(r, ring, mid, axis, others)
        before = built[a]
        before.exits.append(mid)
        before.keep = before.keep.union(Point(mid).buffer(DOOR_ZONE_M))
        steps = st.footprint if st is not None and _stairs_room(r, st) == a else None
        link = _round_about(plan, h, base, a, b, before.entry, mid, steps, before,
                            float(r["floor"]), axis)  # fmt: skip
        entered[b] = (link, mid)
    stairs_in = _stairs_room(r, st) if st is not None else order[0]
    stair_way = _with_stairs(built, st, stairs_in)
    shares = _share(spec, h.residents, len(order) - 1)
    start = len(plan.failed)
    # a table goes on to a chamber where a figure fits at all its seats (empty, as yet) if it
    # finds no such spot in a room before it (a smithy's or the watch's crowded room)
    roomy = {n: _table_spot(room, all_seats=True) is not None for n, room in built.items()}
    furnished: list[_House] = []
    for share in shares[1:]:
        share.stock = list(spec.stock)
    for k, (name, share) in enumerate(zip(order, shares, strict=True)):
        if name not in built:
            continue
        before = len(plan.failed)
        house = _House(plan, h, built[name], f"{base}_{name}")
        house.passes_on = any(roomy.get(n, False) for n in order[k + 1 :])
        house.build(share, routine_wp, entered.get(name))
        furnished.append(house)
        if k + 1 < len(shares):  # what a room had no room for: the next chamber
            _to_chamber(plan, h, before, shares[k + 1])
    # beds and chests the chambers had no room for: in the other rooms, the one with the door
    # first (the parish house: a small chamber, three beds)
    for f in [f for f in plan.failed[start:] if f["house"] == h.id and f["what"] in CHAMBER_MOBS]:
        if any(room.wall_mob(f["what"]) for room in furnished):
            plan.failed.remove(f)
    for room in furnished:  # the beds placed late
        room.seat_waypoints()
    return f"WP_{base}_{stairs_in}", stair_way


def _box_foot(z: dict[str, Any]) -> Polygon:
    """An indoor zone's footprint (local +X = (cos yaw, -sin yaw), +Z = (sin yaw, cos yaw))."""
    b = z["box"]
    a = math.radians(float(b.get("yaw", 0.0)))
    (cx, _, cz), (hx, _, hz) = b["center"], b["halfExtents"]
    ux, uz, vx, vz = math.cos(a), -math.sin(a), math.sin(a), math.cos(a)
    return Polygon([(cx + sx * hx * ux + sz * hz * vx, cz + sx * hx * uz + sz * hz * vz)
                    for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1))])  # fmt: skip


WALL_FP_M = {"LEAN": 0.4, "MUSIC": 0.6}  # freepoints at a wall: their distance from it


def _free_floor(
    room: _Room, kind: str
) -> list[tuple[tuple[float, float], tuple[float, float]]] | None:
    """Where a freepoint of ``kind`` goes: LEAN at a wall facing in, MUSIC a little off a wall
    facing in (room for a stool behind the player) where one is free and reached, else like the
    others; SMALLTALK as a pair facing each other, others on free floor facing the middle of the
    room."""
    c = room.poly.centroid
    if kind in WALL_FP_M:
        off = WALL_FP_M[kind]
        for a, (ux, uz), wall_len in _walls(room):
            nx, nz = -uz, ux
            t = 0.6
            while t <= wall_len - 0.6:
                p = (a[0] + ux * t + nx * off, a[1] + uz * t + nz * off)
                if room.fits(Point(p).buffer(0.25)) and room.covered(p) and room.reachable(p):
                    return [(p, (nx, nz))]
                t += STEP_M
        if kind == "LEAN":
            return None
    minx, minz, maxx, maxz = room.poly.bounds
    best = None
    x = minx + 0.5
    while x <= maxx - 0.5:
        z = minz + 0.5
        while z <= maxz - 0.5:
            if kind == "SMALLTALK":  # a pair facing each other, side by side along x or z
                for dx, dz in ((0.6, 0.0), (0.0, 0.6)):
                    p, q = (x - dx, z - dz), (x + dx, z + dz)
                    if (room.fits(Point(p).buffer(0.3)) and room.fits(Point(q).buffer(0.3))
                            and room.covered(p) and room.covered(q)
                            and room.reachable(p) and room.reachable(q)):  # fmt: skip
                        d = math.dist((x, z), (c.x, c.y))
                        if best is None or d < best[0]:
                            f = (dx / 0.6, dz / 0.6)
                            best = (d, [(p, f), (q, (-f[0], -f[1]))])
            elif (room.fits(Point(x, z).buffer(0.3)) and room.covered((x, z))
                  and room.reachable((x, z))):  # fmt: skip
                d = math.dist((x, z), (c.x, c.y))
                if best is None or d > best[0]:  # out of the way: away from the middle
                    dx, dz = c.x - x, c.y - z
                    ln = math.hypot(dx, dz) or 1.0
                    best = (d, [((x, z), (dx / ln, dz / ln))])
            z += STEP_M
        x += STEP_M
    return None if best is None else best[1]
