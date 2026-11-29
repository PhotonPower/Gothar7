"""The castle on the Engelberg, outside (W9-2; ``engelberg.json`` "castle", design in
docs/design/engelberg-burg.md): a Staufer castle, lived in, the Engelberg tower its keep.

``streetworks`` builds it on the final heightmap into ``generated/burg`` (one ``.glb`` per piece,
the index ``generated/burg_index.json``); ``assemble`` places the pieces, ``waynet`` adds the
points on the wall walk. Mechanics here, measures in the data file.

- **Ring wall** with wall walk and crenellated parapet, the **gatehouse** with its pointed-arch
  passage, stone stairs up to the walk on both sides of it, a **postern** into the **Zwinger** and
  the Zwinger's lower wall: the city wall's machinery (``walls/citywall.py``) with the castle's
  measures (``ringWall`` over ``cityWall`` of ``building_rules.json``; no flank towers, as on a
  Staufer castle). Rubble stone, the gatehouse in Buckelquader; the wall chunks have a coarser
  level without merlons (``_lod1``).
- **Portcullis** (``portcullis``): iron-shod oak bars in the gatehouse's passage on its field
  side, a ``mover`` ``gate`` (open: lifted into the vault, its spikes ``showM`` down in the
  arch).
- **Keep** (``keep``): ``sizeM`` square, ``heightM`` to the top of its merlons, Buckelquader on a
  battered plinth, slits, a crenellated platform; the high entrance (``entranceM`` over the court)
  on the court side with a wooden landing (the way up follows inside, W9-3).
- **Palas** and the **buildings** round the court (``halls``): closed hulls with doors and
  windows (rooms follow in W9-3): rubble ground floor, the upper floor of the Palas in stone, of
  the service buildings half-timbered; the chapel with an apse and a bell turret; chimneys.
- **Banners** (``banners``): the figuren texture ``items/textures/heraldry/engelberg_banner.png``
  on a cloth, alphaMode MASK (the swallow tail), double-sided, ``hanging`` in the wind (M17).
- **Vines** (``vines``): rows of stakes and leaves along the vineyard's terraces, in chunks.
- **Waypoints** on the wall walk ``WP_BURG_PATROL_<ROUTE>_<NN>`` (contract with engine for the
  guards' rounds: routes ``RING`` on the walk, ``ZWINGER`` in the Zwinger), tied to the court
  (``WP_BURG_HOF_TOR``) and the castle road's plateau point.

Every piece has up to three levels (``<key>``, ``<key>_lod1``, ``<key>_lod2``; asset.md) and its
collision (``COL_HULL_``); texture coordinates are projected from world metres (u along the face,
v up; flat faces x/z), so neighbouring pieces continue.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box

from gothar_worldgen.buildings.gltf import (
    CollisionPart,
    MeshData,
    Part,
    Primitive,
    glass_extras,
    glb_bytes_multi,
)
from gothar_worldgen.buildings.massing import _Builder
from gothar_worldgen.buildings.medieval import (
    Frame,
    Opening,
    Rules,
    _flat_opening,
    _reveal,
    _wall,
    make_frame,
)
from gothar_worldgen.engelberg import Spec
from gothar_worldgen.textures.apply import textured
from gothar_worldgen.walls.citywall import (
    Course,
    Gate,
    Path2,
    Piece,
    Profile,
    Stair,
    WallSpec,
    _Frame3,
    _origin,
    build_stair,
    build_wall,
    gate_tower,
    plan_stair,
    plan_wall,
    stair_footprint,
    walk_height,
)

INDEX_FORMAT = "gothar-burg-index"
INDEX_VERSION = 1
Vec3 = tuple[float, float, float]
Pt = tuple[float, float]
Height = Callable[[float, float], float]
GENERATED_TEX = "../textures"  # worlds/<site>/generated/textures (buildings writes them)
SHARED_TEX = "../../../../furniture/textures"  # assets/source/furniture/textures
BANNER_TEX = "../../../../items/textures/heraldry/engelberg_banner.png"  # figuren (#536)
LODS = ("", "_lod1", "_lod2")

# material -> (texture kind or None, linear colour, texture folder)
MATERIALS: dict[str, tuple[str | None, tuple[float, float, float], str]] = {
    "bossage": ("bossage", (0.4, 0.37, 0.29), GENERATED_TEX),  # Buckelquader, sandstone
    "stone": ("stone", (0.45, 0.4, 0.33), GENERATED_TEX),  # rubble (palette "stone")
    "ashlar": ("ashlar", (0.47, 0.43, 0.35), GENERATED_TEX),  # dressed corners, sills
    "plaster": ("plaster", (0.609, 0.5497, 0.4549), GENERATED_TEX),  # palette "plaster_white"
    "timber": ("timber", (0.045, 0.024, 0.013), GENERATED_TEX),  # palette "timber_dark"
    "boards": ("boards", (0.085, 0.052, 0.03), GENERATED_TEX),  # doors, the landing
    "roof": ("roof", (0.094, 0.0506, 0.0437), GENERATED_TEX),  # palette "roof_old"
    "iron": ("iron", (0.05, 0.05, 0.055), SHARED_TEX),
    "leaves": ("leaves", (0.055, 0.085, 0.028), SHARED_TEX),  # vine leaves
    "vine": ("bark", (0.06, 0.045, 0.03), SHARED_TEX),  # the vineyard's stakes
    "dark": (None, (0.012, 0.011, 0.01), ""),  # slits and window panes from afar
    "glass": (None, (0.03, 0.033, 0.032), ""),  # W9-3: panes of the enterable halls (M17 glass)
}
SLIT_MAX_W = 0.3  # narrower windows (the keep's slits) stay open, without a pane
GLASS = glass_extras("bullseye", (0.8, 0.93, 0.82))  # forest glass, as the church and the Schloss
CITYWALL_ROLES = {"wall": "stone", "roof": "roof", "frame": "dark", "timber": "boards"}


class BurgError(ValueError):
    """Inconsistent castle data; the message is meant for the user."""


@dataclass(frozen=True)
class WOpen:
    """An opening of an outer wall in world terms (W9-3): its ends on the outer face, its sill
    and head, the wall's outward normal; ``depth`` how deep it goes (the wall when through)."""

    kind: str  # window | door
    a: tuple[float, float]
    b: tuple[float, float]
    y0: float
    y1: float
    normal: tuple[float, float]
    depth: float = 0.0


@dataclass
class Enter:
    """An enterable building (W9-3): its outer walls ``wall`` thick, the storeys' spans (world
    y) where windows go through, the top ceiling (above it the building stays closed), holes in
    the keep's platform (the stairwell) and the dungeon's door at the keep's foot."""

    wall: float
    spans: list[tuple[float, float]]
    top: float
    holes: list[tuple[float, float, float, float]] = field(default_factory=list)
    verlies: bool = False

    def through(self, w: WOpen) -> float | None:
        if w.kind == "door" or any(a - 0.01 <= w.y0 and w.y1 <= b + 0.01 for a, b in self.spans):
            return self.wall
        return None


def slab(shape: Shape, lo: Vec3, hi: Vec3, gaps: Sequence[tuple[float, float, float, float]],
         along_x: bool) -> None:  # fmt: skip
    """A wall's collision box with gaps (doors: ``(a0, a1, y0, y1)`` along its long axis): the
    pieces beside each gap and above it."""
    a_lo, a_hi = (lo[0], hi[0]) if along_x else (lo[2], hi[2])
    cuts = sorted(g for g in gaps if g[1] > a_lo and g[0] < a_hi)

    def put(a0: float, a1: float, y0: float, y1: float) -> None:
        if a1 - a0 < 1e-3 or y1 - y0 < 1e-3:
            return
        if along_x:
            shape.body_box((a0, y0, lo[2]), (a1, y1, hi[2]))
        else:
            shape.body_box((lo[0], y0, a0), (hi[0], y1, a1))

    a = a_lo
    for g0, g1, gy0, gy1 in cuts:
        put(a, g0, lo[1], hi[1])
        put(g0, g1, lo[1], gy0)
        put(g0, g1, gy1, hi[1])
        a = g1
    put(a, a_hi, lo[1], hi[1])


def rects_minus(r: tuple[float, float, float, float],
                holes: Sequence[tuple[float, float, float, float]],
                ) -> list[tuple[float, float, float, float]]:  # fmt: skip
    """The rectangle ``r`` (x0, z0, x1, z1) without the axis-aligned ``holes``, as rectangles
    (rows of cells between all the edges, merged along x)."""
    x0, z0, x1, z1 = r
    hs = [(max(h[0], x0), max(h[1], z0), min(h[2], x1), min(h[3], z1)) for h in holes]
    hs = [h for h in hs if h[2] - h[0] > 1e-6 and h[3] - h[1] > 1e-6]
    if not hs:
        return [r]
    xs = sorted({x0, x1, *(h[0] for h in hs), *(h[2] for h in hs)})
    zs = sorted({z0, z1, *(h[1] for h in hs), *(h[3] for h in hs)})
    out = []
    for za, zb in zip(zs, zs[1:], strict=False):
        zm = (za + zb) / 2
        run: float | None = None
        for xa, xb in zip(xs, xs[1:], strict=False):
            xm = (xa + xb) / 2
            free = not any(h[0] < xm < h[2] and h[1] < zm < h[3] for h in hs)
            if free and run is None:
                run = xa
            elif not free and run is not None:
                out.append((run, za, xa, zb))
                run = None
        if run is not None:
            out.append((run, za, xs[-1], zb))
    return out


def door_gaps(log: Sequence[WOpen], along_x: bool, at: float, tol: float = 0.05,
              ) -> list[tuple[float, float, float, float]]:  # fmt: skip
    """The doors of ``log`` in the wall whose outer face lies at x (or z) = ``at``."""
    out = []
    for w in log:
        if w.kind != "door":
            continue
        across = w.a[1] if along_x else w.a[0]
        if abs(across - at) > tol:
            continue
        lo, hi = sorted((w.a[0], w.b[0]) if along_x else (w.a[1], w.b[1]))
        out.append((lo, hi, w.y0, w.y1))
    return out


# --- shapes ---------------------------------------------------------------------------------


def world_uvs(pos: np.ndarray, nrm: np.ndarray) -> np.ndarray:
    """Texture coordinates in metres from world positions: walls u along the face (to the right
    seen from outside), v up; faces looking up or down x and z."""
    flat = np.abs(nrm[:, 1]) > 0.7
    t = np.stack([-nrm[:, 2], nrm[:, 0]], axis=1)
    ln = np.linalg.norm(t, axis=1, keepdims=True)
    t = np.where(ln > 1e-6, t / np.maximum(ln, 1e-9), np.array([1.0, 0.0]))
    u = pos[:, 0] * t[:, 0] + pos[:, 2] * t[:, 1]
    return np.where(
        flat[:, None],
        np.stack([pos[:, 0], -pos[:, 2]], axis=1),
        np.stack([u, pos[:, 1]], axis=1),
    )


@dataclass
class Shape:
    """One level of one output piece: builders per material and collision bodies, relative to
    ``origin`` (world metres)."""

    origin: Vec3
    builders: dict[str, _Builder] = field(default_factory=dict)
    collision: list[CollisionPart] = field(default_factory=list)
    # W9-3, enterable buildings: how deep an opening goes through its wall (None: recessed as
    # before), and the openings that go through (for the rooms' inner faces)
    through: Callable[[WOpen], float | None] | None = None
    log: list[WOpen] = field(default_factory=list)

    def b(self, material: str) -> _Builder:
        if material not in MATERIALS:
            raise BurgError(f"material {material} unknown")
        if material not in self.builders:
            self.builders[material] = _Builder(self.origin)
        return self.builders[material]

    def poly(self, material: str, pts: Sequence[Vec3], want: Vec3) -> None:
        """A planar convex polygon facing ``want`` (texture coordinates come later)."""
        self.b(material).polygon(list(pts), [(0.0, 0.0)] * len(pts), want)

    def box(self, material: str, lo: Vec3, hi: Vec3, faces: str = "xXyYzZ") -> None:
        """Axis-aligned box; ``faces``: which of -x +x -y +y -z +z to draw."""
        x0, y0, z0 = lo
        x1, y1, z1 = hi
        quads = {
            "x": ([(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)], (-1.0, 0.0, 0.0)),
            "X": ([(x1, y0, z0), (x1, y0, z1), (x1, y1, z1), (x1, y1, z0)], (1.0, 0.0, 0.0)),
            "y": ([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], (0.0, -1.0, 0.0)),
            "Y": ([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], (0.0, 1.0, 0.0)),
            "z": ([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)], (0.0, 0.0, -1.0)),
            "Z": ([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], (0.0, 0.0, 1.0)),
        }
        for f in faces:
            pts, want = quads[f]
            self.poly(material, pts, want)

    def obox(
        self,
        material: str,
        c: Pt,
        u: Pt,
        hu: float,
        hn: float,
        y0: float,
        y1: float,
        sides_only: bool = False,
    ) -> None:
        """A box oriented along ``u`` (unit) round ``c``: ``hu`` half along, ``hn`` half across."""
        n = (-u[1], u[0])
        corners = [
            (c[0] + u[0] * a + n[0] * b, c[1] + u[1] * a + n[1] * b)
            for a, b in ((-hu, -hn), (hu, -hn), (hu, hn), (-hu, hn))
        ]
        mid = (c[0], (y0 + y1) / 2, c[1])
        for i in range(4):
            a, b = corners[i], corners[(i + 1) % 4]
            want = ((a[0] + b[0]) / 2 - mid[0], 0.0, (a[1] + b[1]) / 2 - mid[2])
            self.poly(
                material,
                [(a[0], y0, a[1]), (b[0], y0, b[1]), (b[0], y1, b[1]), (a[0], y1, a[1])],
                want,
            )
        if not sides_only:
            self.poly(material, [(p[0], y1, p[1]) for p in corners], (0.0, 1.0, 0.0))

    def facade(
        self,
        material: str,
        a: Pt,
        b: Pt,
        normal: Pt,
        y0: float,
        outline: Sequence[tuple[float, float]] | Polygon,
        holes: Sequence[Opening] = (),
        lod: int = 0,
        depth: float = 0.3,
        reveal: str | None = None,
    ) -> None:
        """A vertical wall on the line a-b (facade coordinates: u from the left seen from
        outside, v up from ``y0``) with openings: lod 0 recessed (windows dark panes, doors
        boards), lod 1 flat panels in front of the closed wall, lod 2 none."""
        f = make_frame(a, b, normal, y0)
        if lod == 0:
            _wall(self.b(material), f, outline, list(holes))
            for op in holes:
                deep = None
                if self.through is not None:
                    pa, pb = f.point(op.u, op.v), f.point(op.u + op.w, op.v)
                    w = WOpen(op.kind, (pa[0], pa[2]), (pb[0], pb[2]), pa[1], pa[1] + op.h,
                              (f.nx, f.nz))  # fmt: skip
                    deep = self.through(w)
                    if deep is not None:
                        self.log.append(replace(w, depth=deep))
                if deep is not None:  # through the wall: doors open, windows a glass pane
                    _reveal(self.b(reveal or material), f, op, deep, panel=False)
                    if op.kind == "window" and op.w >= SLIT_MAX_W:
                        u0, u1, v0, v1 = op.u, op.u + op.w, op.v, op.v + op.h
                        quad = [f.point(u0, v0, -deep / 2), f.point(u1, v0, -deep / 2),
                                f.point(u1, v1, -deep / 2), f.point(u0, v1, -deep / 2)]  # fmt: skip
                        self.b("glass").polygon(quad, [(0.0, 0.0)] * 4, f.n3())
                    continue
                pane = self.b("boards" if op.kind == "door" else "dark")
                _reveal(self.b(reveal or material), f, op, depth, pane=pane)
        else:
            _wall(self.b(material), f, outline, [])
            if lod == 1:
                for op in holes:
                    _flat_opening(self.b("boards" if op.kind == "door" else "dark"), f, op)

    def prism(self, bottom: Sequence[Vec3], top: Sequence[Vec3]) -> None:
        """A convex collision body from a bottom and a top ring (same order)."""
        n = len(bottom)
        pts = np.asarray([*bottom, *top], dtype=np.float64)
        centre = pts.mean(axis=0)
        tris = [(0, k, k + 1) for k in range(1, n - 1)]
        tris += [(n, n + k + 1, n + k) for k in range(1, n - 1)]
        for i in range(n):
            j = (i + 1) % n
            tris += [(i, n + i, n + j), (i, n + j, j)]
        out: list[int] = []
        for t in tris:
            pa, pb, pc = pts[list(t)]
            normal = np.cross(pb - pa, pc - pa)
            if np.linalg.norm(normal) < 1e-9:
                continue
            if np.dot(normal, (pa + pb + pc) / 3 - centre) < 0:
                t = (t[0], t[2], t[1])
            out += t
        pos = np.round(pts - np.asarray(self.origin), 4).astype(np.float32)
        name = f"COL_HULL_{len(self.collision)}"
        self.collision.append(CollisionPart(name, pos, np.asarray(out, dtype=np.uint32)))

    def body_box(self, lo: Vec3, hi: Vec3) -> None:
        ring = [(lo[0], lo[2]), (hi[0], lo[2]), (hi[0], hi[2]), (lo[0], hi[2])]
        self.prism([(x, lo[1], z) for x, z in ring], [(x, hi[1], z) for x, z in ring])

    def primitives(self) -> list[Primitive]:
        out = []
        o = np.asarray(self.origin, dtype=np.float64)
        for material, (kind, colour, folder) in MATERIALS.items():  # fixed order
            b = self.builders.get(material)
            if b is None or not b.idx:
                continue
            mesh = b.mesh()
            uv = world_uvs(mesh.positions.astype(np.float64) + o, mesh.normals.astype(np.float64))
            mesh = replace(mesh, uvs=uv.astype(np.float32))
            if material == "glass":  # seen from both sides: from the court and the room
                out.append(Primitive("window_glass", (*colour, 1.0), mesh, extras=dict(GLASS),
                                     double_sided=True))  # fmt: skip
                continue
            prim = Primitive(material, (*colour, 1.0), mesh)
            out.append(textured(prim, folder, kind=kind) if kind else prim)
        return out

    @property
    def triangles(self) -> int:
        return sum(len(b.idx) // 3 for b in self.builders.values())


@dataclass
class Output:
    """One file: its levels (finest first), placed at ``origin``."""

    key: str
    kind: str  # wall | gate | stair | zwinger | keep | hall | portcullis | banner | vines
    levels: list[Shape]
    category: str | None = "gameplay"
    rot: list[float] | None = None
    name: str | None = None
    components: dict[str, Any] | None = None
    place: Vec3 | None = None  # the vob's position when not the origin (models round 0)
    banner: tuple[float, float] | None = None  # a banner model: its cloth's width and length
    decal: tuple[str, float, float] | None = None  # W9-3: a picture (texture, width, height)

    @property
    def origin(self) -> Vec3:
        return self.place if self.place is not None else self.levels[0].origin


def _from_piece(piece: Piece, wall: str = "stone") -> Shape:
    shape = Shape(piece.origin)
    for role, b in piece.builders.items():
        if b.idx:
            material = wall if role == "wall" else CITYWALL_ROLES[role]
            target = shape.b(material)
            base = len(target.pos)
            target.pos += b.pos
            target.nrm += b.nrm
            target.uv += b.uv
            target.idx += [i + base for i in b.idx]
    shape.collision = list(piece.collision)
    return shape


def _hash01(*parts: object) -> float:
    h = hashlib.sha256(":".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(h[:4], "little") / 2**32


def _yaw_quat(dx: float, dz: float) -> list[float]:
    """Rotation about +Y that turns local +Z towards (dx, dz)."""
    yaw = math.atan2(dx, dz)
    return [0.0, round(math.sin(yaw / 2), 6), 0.0, round(math.cos(yaw / 2), 6)]


# --- ring wall ------------------------------------------------------------------------------


def castle_rules(rules: Rules, ring: dict[str, Any], missing: float | None = None) -> Rules:
    """``cityWall`` of the house rules with the castle's measures over it."""
    data = copy.deepcopy(rules.data)

    def merge(a: dict[str, Any], b: dict[str, Any]) -> None:
        for k, v in b.items():
            if isinstance(v, dict) and isinstance(a.get(k), dict):
                merge(a[k], v)
            elif k != "note":
                a[k] = v

    merge(data["cityWall"], ring)
    if missing is not None:
        data["cityWall"]["missingMerlons"] = missing
    return Rules(data)


def course_of(c: dict[str, Any]) -> Course:
    ring = [(float(x), float(z)) for x, z in c["ring"]]
    area = sum(ring[i - 1][0] * ring[i][1] - ring[i][0] * ring[i - 1][1] for i in range(len(ring)))
    if area < 0:
        ring.reverse()
    g = c["gate"]
    gates = [
        Gate(
            str(g["key"]),
            "tower",
            str(g.get("name", g["key"])),
            (float(g["at"][0]), float(g["at"][1])),
        )
    ]
    for p in c.get("posterns", []):
        gates.append(
            Gate(
                str(p["key"]),
                "pforte",
                str(p.get("name", p["key"])),
                (float(p["at"][0]), float(p["at"][1])),
            )
        )
    zwinger = [[(float(x), float(z)) for x, z in line] for line in c.get("zwinger", [])]
    return Course(ring, zwinger, gates)


@dataclass
class Ring:
    outputs: list[Output]
    path: Path2
    prof: Profile
    spec: WallSpec
    free: list[tuple[float, float]]
    gate_s: float
    stairs: list[Stair]
    pforte_s: list[float]


def build_ring(
    c: dict[str, Any], rules: Rules, height: Height, footprints: Sequence[Polygon]
) -> Ring:
    course = course_of(c)
    r0 = castle_rules(rules, c["ringWall"])
    r1 = castle_rules(rules, c["ringWall"], missing=1.0)
    pieces, plan = build_wall(course, footprints, height, r0)
    coarse = {p.key: p for p in build_wall(course, footprints, height, r1)[0]}
    plan2, prof, spec = plan_wall(course, footprints, height, r0)
    path = plan2.path
    if not plan2.gates:
        raise BurgError("castle: the gate is not on the ring")
    gate, gate_s = plan2.gates[0]
    outputs: list[Output] = []
    for p in pieces:
        if p.kind == "gate":
            continue
        levels = [_from_piece(p)]
        if p.key in coarse and p.kind == "wall":
            levels.append(_from_piece(coarse[p.key]))
        outputs.append(Output(p.key, p.kind, levels))
    # the gatehouse in Buckelquader; its stairs of rubble, one on each side
    gp = Piece(f"gate_{gate.key}", "gate", _origin(path, prof, gate_s, spec))
    gate_tower(gp, path, prof, r0, gate_s)
    outputs.append(Output(gp.key, "gate", [_from_piece(gp, "bossage")]))
    cw = r0.get("cityWall")
    gate_al = float(cw["gate"]["alongM"])
    width = float(cw["stairs"]["width"])
    stairs: list[Stair] = []
    for d in (1, -1):
        placed = None
        for k in range(8):
            s_top = (gate_s + d * (gate_al / 2 + 0.3 + 2.0 * k)) % path.length  # in [0, ring)
            st = plan_stair(path, prof, spec, r0, s_top, d)
            a0, a1 = sorted((s_top, s_top + d * st.steps * st.run))
            fp = stair_footprint(path, spec, st, width)
            on_wall = any(iv[0] <= a0 and a1 <= iv[1] for iv in plan2.free)
            straight = all(path.bend_deg(v) < 10.0 for v in path.vertices_between(a0, a1))
            free = all(not fp.intersects(f) for f in footprints)
            clear_pf = all(not (s - 2.5 < a1 and a0 < s + 2.5) for _, s in plan2.pfortes)
            if on_wall and straight and free and clear_pf:
                placed = st
                break
        if placed is None:
            raise BurgError(f"castle: no room for the stair {'+' if d > 0 else '-'} of the gate")
        sp = Piece(f"stair_{len(stairs) + 1}", "stair", _origin(path, prof, placed.s_top, spec))
        build_stair(sp, path, prof, spec, r0, placed)
        outputs.append(Output(sp.key, "stair", [_from_piece(sp)]))
        stairs.append(placed)
    return Ring(
        outputs, path, prof, spec, plan2.free, gate_s, stairs, [s for _, s in plan2.pfortes]
    )


def build_portcullis(c: dict[str, Any], ring: Ring, rules: Rules) -> Output:
    """The portcullis in the gatehouse's passage, on its field side; origin at the bottom in
    the middle, the bars across local X (the vob turns X along the wall)."""
    cw = castle_rules(rules, c["ringWall"]).get("cityWall")
    g = cw["gate"]
    pc = c["portcullis"]
    w = float(g["passageW"]) + 0.3
    h = float(g["apexH"]) + 0.3
    f = _Frame3(ring.path, ring.gate_s)
    at = f.p(0.0, float(g["depthM"]) / 2 - float(pc.get("insetM", 1.0)))
    ground = ring.prof.ground(ring.gate_s)
    shape = Shape((0.0, 0.0, 0.0))
    t = 0.06
    n = max(3, int(w / 0.32))
    for k in range(n):
        x = -w / 2 + 0.12 + k * (w - 0.24) / (n - 1)
        shape.box("boards", (x - 0.05, 0.25, -t), (x + 0.05, h, t))
        shape.box("iron", (x - 0.035, 0.0, -0.035), (x + 0.035, 0.25, 0.035))  # the spike
    for y in np.linspace(0.6, h - 0.35, 5):
        shape.box("boards", (-w / 2, float(y) - 0.06, -t - 0.04), (w / 2, float(y) + 0.06, -t))
        shape.box("iron", (-w / 2, float(y) - 0.02, t), (w / 2, float(y) + 0.02, t + 0.02))
    shape.body_box((-w / 2, 0.0, -t - 0.04), (w / 2, h, t + 0.02))
    coarse = Shape((0.0, 0.0, 0.0))
    coarse.box("boards", (-w / 2, 0.0, -t), (w / 2, h, t))
    # open, its foot stays ``showM`` down in the arch (the spikes show), not lifted out of sight
    lift = h - float(pc.get("showM", 0.5))
    mover = {
        "kind": "gate",
        "open": bool(pc.get("open", True)),
        "seconds": float(pc.get("seconds", 3.0)),
        "offset": [0.0, round(lift, 3), 0.0],
        "crush": str(pc.get("crush", "stop")),
    }
    pos = (round(float(at[0]), 3), round(ground, 3), round(float(at[1]), 3))
    return Output(
        "portcullis",
        "portcullis",
        [shape, coarse],
        rot=_yaw_quat(-f.u[1], f.u[0]),
        name=str(pc["name"]),
        components={"mover": mover},
        place=pos,
    )


# --- keep -----------------------------------------------------------------------------------


def build_keep(k: dict[str, Any], level: float, lod: int, enter: Enter | None = None) -> Shape:
    """The keep: Buckelquader on a battered plinth, slits, a crenellated platform, the high
    entrance on the court side (``entranceSide``) with a wooden landing."""
    cx, cz = float(k["center"][0]), float(k["center"][1])
    size, top = float(k["sizeM"]), level + float(k["heightM"])
    merlon_h = 0.8
    par_top = top - merlon_h
    platform = par_top - 1.2
    h = size / 2
    base = level - 0.6
    shape = Shape((cx, base, cz))
    if enter is not None and lod == 0:
        shape.through = enter.through
    x0, x1, z0, z1 = cx - h, cx + h, cz - h, cz + h
    plinth = 0.35
    vd = 0.55 if enter is not None and enter.verlies else 0.0  # the dungeon's door, half width
    # plinth: a battered band round the foot
    pts = [(x0, z0), (x1, z0), (x1, z1), (x0, z1)]
    out_pts = [
        (x0 - plinth, z0 - plinth),
        (x1 + plinth, z0 - plinth),
        (x1 + plinth, z1 + plinth),
        (x0 - plinth, z1 + plinth),
    ]
    py = level + 1.0
    bands = []
    for i in range(4):
        a, b = out_pts[i], out_pts[(i + 1) % 4]
        ia, ib = pts[i], pts[(i + 1) % 4]
        if i == 0 and vd > 0:  # north: the band stops at the dungeon's door
            bands += [(a, (cx - vd, a[1]), ia, (cx - vd, ia[1])),
                      ((cx + vd, a[1]), b, (cx + vd, ib[1]), ib)]  # fmt: skip
            for sx in (cx - vd, cx + vd):  # the cut faces the door's jambs
                sgn = 1.0 if sx < cx else -1.0
                shape.poly("bossage", [(sx, base, z0 - plinth), (sx, base, z0),
                                       (sx, py, z0), (sx, level + 0.4, z0 - plinth)],
                           (sgn, 0.0, 0.0))  # fmt: skip
        else:
            bands.append((a, b, ia, ib))
    for a, b, ia, ib in bands:
        nx, nz = (b[1] - a[1]), -(b[0] - a[0])
        ln = math.hypot(nx, nz)
        want = (nx / ln, 0.0, nz / ln)
        if want[0] * ((a[0] + b[0]) / 2 - cx) + want[2] * ((a[1] + b[1]) / 2 - cz) < 0:
            want = (-want[0], 0.0, -want[2])
        shape.poly(
            "bossage",
            [
                (a[0], base, a[1]),
                (b[0], base, b[1]),
                (b[0], level + 0.4, b[1]),
                (a[0], level + 0.4, a[1]),
            ],
            want,
        )
        shape.poly(
            "bossage",
            [
                (a[0], level + 0.4, a[1]),
                (b[0], level + 0.4, b[1]),
                (ib[0], py, ib[1]),
                (ia[0], py, ia[1]),
            ],
            (want[0], 0.6, want[2]),
        )
    # the four faces (seen from outside: u from the left); openings by side
    side = str(k.get("entranceSide", "w"))
    entrance = float(k["entranceM"])
    hgt = par_top - py
    faces = {
        "s": ((x0, z1), (x1, z1), (0.0, 1.0)),
        "n": ((x1, z0), (x0, z0), (0.0, -1.0)),
        "w": ((x0, z0), (x0, z1), (-1.0, 0.0)),
        "e": ((x1, z1), (x1, z0), (1.0, 0.0)),
    }
    slit_w, slit_h = 0.22, 1.1
    for key, (a, b, nrm) in faces.items():
        holes = []
        for j, v in enumerate((5.5, 11.5, 17.5, 23.5)):
            if key == side and abs(v - (entrance - (py - level))) < 3.0:
                continue
            u = size / 2 + (1.6 if (j + "nesw".index(key)) % 2 else -1.6) - slit_w / 2
            if v + slit_h < hgt - 1.0:
                holes.append(Opening("window", u, v, slit_w, slit_h))
        if key == side:
            holes.append(Opening("door", size / 2 - 0.6, entrance - (py - level), 1.2, 2.2))
        if key == "n" and vd > 0:  # W9-3: the dungeon's door at the court, through the plinth
            holes.append(Opening("door", size / 2 - vd, level - py, 2 * vd, 2.1))
        outline = [(0.0, 0.0), (size, 0.0), (size, hgt), (0.0, hgt)]
        shape.facade("bossage", a, b, nrm, py, outline, holes, lod, depth=0.6)
    # the platform: the parapet's top, its inner faces, the floor
    inn = 0.7
    ix0, ix1, iz0, iz1 = x0 + inn, x1 - inn, z0 + inn, z1 - inn
    ring_o = [(x0, z0), (x1, z0), (x1, z1), (x0, z1)]
    ring_i = [(ix0, iz0), (ix1, iz0), (ix1, iz1), (ix0, iz1)]
    for i in range(4):
        a, b = ring_o[i], ring_o[(i + 1) % 4]
        c, d = ring_i[(i + 1) % 4], ring_i[i]
        shape.poly(
            "bossage",
            [
                (a[0], par_top, a[1]),
                (b[0], par_top, b[1]),
                (c[0], par_top, c[1]),
                (d[0], par_top, d[1]),
            ],
            (0.0, 1.0, 0.0),
        )
        want = (cx - (c[0] + d[0]) / 2, 0.0, cz - (c[1] + d[1]) / 2)
        shape.poly(
            "bossage",
            [
                (d[0], platform, d[1]),
                (c[0], platform, c[1]),
                (c[0], par_top, c[1]),
                (d[0], par_top, d[1]),
            ],
            want,
        )
    for rx0, rz0, rx1, rz1 in rects_minus((ix0, iz0, ix1, iz1), enter.holes if enter else []):
        shape.poly(
            "stone",
            [
                (rx0, platform, rz0),
                (rx1, platform, rz0),
                (rx1, platform, rz1),
                (rx0, platform, rz1),
            ],
            (0.0, 1.0, 0.0),
        )
    # merlons (lod 0 and 1): along each side, the corners solid
    if lod < 2:
        mw, gap = 1.0, 0.75
        n = max(2, int((size - mw) / (mw + gap)) + 1)
        step = (size - mw) / (n - 1)
        for i in range(n):
            u0 = x0 + i * step
            shape.box("bossage", (u0, par_top, z0), (u0 + mw, top, z0 + inn), "xXzZY")
            shape.box("bossage", (u0, par_top, z1 - inn), (u0 + mw, top, z1), "xXzZY")
            w0 = z0 + i * step
            if 0 < i < n - 1:
                shape.box("bossage", (x0, par_top, w0), (x0 + inn, top, w0 + mw), "xXzZY")
                shape.box("bossage", (x1 - inn, par_top, w0), (x1, top, w0 + mw), "xXzZY")
    # the wooden landing before the high entrance
    if lod < 2:
        nx, nz = faces[side][2]
        ux, uz = -nz, nx
        door_y = level + entrance
        mid = (
            (faces[side][0][0] + faces[side][1][0]) / 2,
            (faces[side][0][1] + faces[side][1][1]) / 2,
        )
        depth_l, half_w = 1.6, 1.4
        cx_l, cz_l = mid[0] + nx * depth_l / 2, mid[1] + nz * depth_l / 2
        shape.obox("boards", (cx_l, cz_l), (ux, uz), half_w, depth_l / 2, door_y - 0.12, door_y)
        for sgn in (-1.0, 1.0):  # two beams out of the wall, struts under them
            bx, bz = mid[0] + ux * sgn * (half_w - 0.2), mid[1] + uz * sgn * (half_w - 0.2)
            shape.obox(
                "timber",
                (bx + nx * depth_l / 2, bz + nz * depth_l / 2),
                (nx, nz),
                depth_l / 2,
                0.09,
                door_y - 0.34,
                door_y - 0.12,
            )
            if lod == 0:
                for t in (0.15, depth_l - 0.1):  # railing posts at the outer corners
                    px, pz = bx + nx * t, bz + nz * t
                    if t > 0.2:
                        shape.obox("timber", (px, pz), (nx, nz), 0.05, 0.05, door_y, door_y + 1.0)
                strut = [
                    (bx + nx * 0.02, door_y - 1.6, bz + nz * 0.02),
                    (bx + nx * 0.02, door_y - 1.45, bz + nz * 0.02),
                    (bx + nx * (depth_l - 0.3), door_y - 0.34, bz + nz * (depth_l - 0.3)),
                    (bx + nx * (depth_l - 0.45), door_y - 0.34, bz + nz * (depth_l - 0.45)),
                ]
                shape.poly("timber", strut, (ux * sgn, 0.0, uz * sgn))
                shape.poly("timber", strut, (-ux * sgn, 0.0, -uz * sgn))
        if lod == 0:  # the rail along the outer edge
            ex, ez = mid[0] + nx * (depth_l - 0.05), mid[1] + nz * (depth_l - 0.05)
            shape.obox(
                "timber", (ex, ez), (ux, uz), half_w - 0.1, 0.04, door_y + 0.94, door_y + 1.04
            )
        if lod == 0:
            shape.body_box(
                (
                    min(mid[0], cx_l + nx * depth_l / 2) - abs(ux) * half_w - 0.05,
                    door_y - 0.4,
                    min(mid[1], cz_l + nz * depth_l / 2) - abs(uz) * half_w - 0.05,
                ),
                (
                    max(mid[0], cx_l + nx * depth_l / 2) + abs(ux) * half_w + 0.05,
                    door_y,
                    max(mid[1], cz_l + nz * depth_l / 2) + abs(uz) * half_w + 0.05,
                ),
            )
    if lod == 0 and enter is not None:  # hollow: four walls, the dungeon's floor, the platform
        t = enter.wall
        gaps_n = door_gaps(shape.log, True, z0)
        if vd > 0:
            shape.body_box((x0 - plinth, base, z0 - plinth), (cx - vd, level + 0.4, z0))
            shape.body_box((cx + vd, base, z0 - plinth), (x1 + plinth, level + 0.4, z0))
        else:
            shape.body_box((x0 - plinth, base, z0 - plinth), (x1 + plinth, level + 0.4, z0))
        shape.body_box((x0 - plinth, base, z1), (x1 + plinth, level + 0.4, z1 + plinth))
        shape.body_box((x0 - plinth, base, z0), (x0, level + 0.4, z1))
        shape.body_box((x1, base, z0), (x1 + plinth, level + 0.4, z1))
        slab(shape, (x0, base, z0), (x1, platform, z0 + t), gaps_n, True)
        slab(shape, (x0, base, z1 - t), (x1, platform, z1), door_gaps(shape.log, True, z1), True)
        slab(shape, (x0, base, z0 + t), (x0 + t, platform, z1 - t),
             door_gaps(shape.log, False, x0), False)  # fmt: skip
        slab(shape, (x1 - t, base, z0 + t), (x1, platform, z1 - t),
             door_gaps(shape.log, False, x1), False)  # fmt: skip
        shape.body_box((x0 + t, base, z0 + t), (x1 - t, level + 0.02, z1 - t))
        for rx0, rz0, rx1, rz1 in rects_minus((x0 + t, z0 + t, x1 - t, z1 - t), enter.holes):
            shape.body_box((rx0, platform - 0.3, rz0), (rx1, platform, rz1))
    elif lod == 0:
        shape.body_box((x0 - plinth, base, z0 - plinth), (x1 + plinth, level + 0.4, z1 + plinth))
        shape.body_box((x0, base, z0), (x1, platform, z1))
    if lod == 0:
        for a0, a1, b0, b1 in (
            (x0, x1, z0, iz0),
            (x0, x1, iz1, z1),
            (x0, ix0, iz0, iz1),
            (ix1, x1, iz0, iz1),
        ):
            shape.body_box((a0, platform - 0.01, b0), (a1, par_top, b1))
    return shape


# --- halls: palas, service buildings, chapel ------------------------------------------------


@dataclass
class Hall:
    key: str
    rect: tuple[float, float, float, float]  # x0, z0, x1, z1 (z0 north)
    eave: float  # above the court
    roof_deg: float
    court: str  # n | s: the side towards the court (doors, windows)
    lower: float  # height of the stone ground floor
    upper: str  # stone | timber: the floors above
    door_u: float  # door's middle along the court side, from its west end
    windows: int  # per floor on the court side
    twin: bool = False  # the upper windows in pairs (Palas)
    chimney: float | None = None  # x of a chimney on the ridge
    apse: float = 0.0  # radius of an apse at the east end (chapel)
    turret: bool = False  # a bell turret on the west end of the ridge
    door_w: float = 1.4
    gable_windows: bool = True
    door_h: float | None = None  # W9-3: the door's height (a door mob fits); else by the floors

    @classmethod
    def load(cls, key: str, d: dict[str, Any]) -> Hall:
        r = d["rect"]
        return cls(
            key,
            (float(r[0]), float(r[1]), float(r[2]), float(r[3])),
            float(d["eaveM"]),
            float(d.get("roofDeg", 45.0)),
            str(d["court"]),
            float(d.get("lowerM", 3.2)),
            str(d.get("upper", "stone")),
            float(d["doorU"]),
            int(d.get("windows", 3)),
            bool(d.get("twin", False)),
            None if d.get("chimneyX") is None else float(d["chimneyX"]),
            float(d.get("apseM", 0.0)),
            bool(d.get("turret", False)),
            float(d.get("doorW", 1.4)),
            bool(d.get("gableWindows", True)),
            None if d.get("doorH") is None else float(d["doorH"]),
        )

    @property
    def footprint(self) -> Polygon:
        x0, z0, x1, z1 = self.rect
        poly = box(x0, z0, x1, z1)
        if self.apse > 0:
            zc = (z0 + z1) / 2
            poly = poly.union(Point(x1, zc).buffer(self.apse, quad_segs=4))
        return poly


def _spread(width: float, count: int, avoid: tuple[float, float] | None, w: float) -> list[float]:
    """``count`` positions (left edges of openings ``w`` wide) spread over ``width``, none in
    ``avoid`` (an interval kept free, e.g. the door)."""
    if count <= 0:
        return []
    out = []
    for i in range(count):
        u = width * (i + 0.5) / count - w / 2
        if avoid and u < avoid[1] and u + w > avoid[0]:
            continue
        out.append(u)
    return out


def build_hall(hall: Hall, level: float, lod: int, enter: Enter | None = None) -> Shape:
    """A hall with a gable roof (ridge along x): stone ground floor, upper floors in stone or
    half-timbered, door and windows on the court side, windows in the gables, eaves on the wall
    side without overhang (the wall walk passes there), a chimney, an apse and a bell turret."""
    x0, z0, x1, z1 = hall.rect
    base = level - 0.5
    shape = Shape(((x0 + x1) / 2, base, (z0 + z1) / 2))
    if enter is not None and lod == 0:
        shape.through = enter.through
    eave = level + hall.eave
    depth = z1 - z0
    rise = math.tan(math.radians(hall.roof_deg)) * depth / 2
    ridge = eave + rise
    zc = (z0 + z1) / 2
    width = x1 - x0
    lower = level + hall.lower
    gy = level - base  # the court's level in facade coordinates (from ``base``)
    timber = hall.upper == "timber"
    upper_mat = "plaster" if timber else "stone"
    # long sides: (a, b) from the left seen from outside
    south = ((x0, z1), (x1, z1), (0.0, 1.0))
    north = ((x1, z0), (x0, z0), (0.0, -1.0))
    court, back = (south, north) if hall.court == "s" else (north, south)
    door_u = (
        hall.door_u if hall.court == "n" else width - hall.door_u
    )  # from the left seen from outside
    door_h = hall.door_h if hall.door_h is not None else (2.5 if not timber else 2.2)
    door = Opening("door", door_u - hall.door_w / 2, gy, hall.door_w, door_h)
    win_w, win_h = (0.7, 1.1) if not hall.twin else (0.55, 1.5)
    ground_wins = [
        Opening("window", u, gy + 1.3, 0.6, 0.9)
        for u in _spread(width, hall.windows, (door.u - 0.6, door.u + door.w + 0.6), 0.6)
    ]
    upper_wins: list[Opening] = []
    v_up = (lower - base) + (1.0 if not hall.twin else 1.4)
    for u in _spread(width, hall.windows, None, win_w * (2.3 if hall.twin else 1.0)):
        if hall.twin:
            upper_wins += [
                Opening("window", u, v_up, win_w, win_h),
                Opening("window", u + win_w * 1.3, v_up, win_w, win_h),
            ]
        else:
            upper_wins.append(Opening("window", u, v_up, win_w, win_h))
    if eave - lower < 1.6:
        upper_wins = []
    # court side: stone up to ``lower``, then the upper material
    h_low = lower - base
    h_all = eave - base
    a, b, nrm = court
    shape.facade(
        "stone",
        a,
        b,
        nrm,
        base,
        [(0, 0), (width, 0), (width, h_low), (0, h_low)],
        [door, *ground_wins],
        lod,
        depth=0.35,
    )
    up_outline = [(0.0, h_low), (width, h_low), (width, h_all), (0.0, h_all)]
    shape.facade(
        upper_mat,
        a,
        b,
        nrm,
        base,
        up_outline,
        upper_wins,
        lod,
        depth=0.25,
        reveal="stone" if not timber else "timber",
    )
    a, b, nrm = back
    shape.facade(
        "stone", a, b, nrm, base, [(0, 0), (width, 0), (width, h_all), (0, h_all)], (), lod
    )
    # gables (west, east): stone below, upper material above, the triangle
    for (ga, gb, gn), east in (
        (((x0, z0), (x0, z1), (-1.0, 0.0)), False),
        (((x1, z1), (x1, z0), (1.0, 0.0)), True),
    ):
        holes = []
        if hall.gable_windows and not (east and hall.apse > 0):
            holes.append(Opening("window", depth / 2 - 0.35, h_low + 1.0, 0.7, 1.0))
            holes.append(Opening("window", depth / 2 - 0.25, h_all + rise * 0.35, 0.5, 0.7))
        low = [(0.0, 0.0), (depth, 0.0), (depth, h_low), (0.0, h_low)]
        shape.facade("stone", ga, gb, gn, base, low, [], lod)
        tri = [
            (0.0, h_low),
            (depth, h_low),
            (depth, h_all),
            (depth / 2, h_all + rise),
            (0.0, h_all),
        ]
        shape.facade(
            upper_mat,
            ga,
            gb,
            gn,
            base,
            tri,
            holes,
            lod,
            depth=0.25,
            reveal="stone" if not timber else "timber",
        )
        if timber and lod < 2:
            _framing(shape, make_frame(ga, gb, gn, base), depth, h_low, h_all, holes, rise)
    if timber and lod < 2:
        a, b, nrm = court
        _framing(shape, make_frame(a, b, nrm, base), width, h_low, h_all, upper_wins, 0.0)
    # roof: two slopes with their undersides, eaves on the court side overhanging
    over_c, over_g = 0.4, 0.25
    zn = z0 - (over_c if hall.court == "n" else 0.0)
    zs = z1 + (over_c if hall.court == "s" else 0.0)
    drop_n = (z0 - zn) * rise / (depth / 2)
    drop_s = (zs - z1) * rise / (depth / 2)
    xa, xb = x0 - over_g, x1 + over_g
    for zz, yy, want in (
        (zn, eave - drop_n, (0.0, 1.0, -1.0)),
        (zs, eave - drop_s, (0.0, 1.0, 1.0)),
    ):
        slope = [(xa, yy, zz), (xb, yy, zz), (xb, ridge, zc), (xa, ridge, zc)]
        shape.poly("roof", slope, want)
        if lod < 2:
            under = [(p[0], p[1] - 0.15, p[2]) for p in slope]
            shape.poly("boards", under, (0.0, -1.0, 0.0))
            shape.poly(
                "boards",
                [(xa, yy - 0.15, zz), (xb, yy - 0.15, zz), (xb, yy, zz), (xa, yy, zz)],
                (0.0, 0.0, want[2]),
            )
    if lod < 2:
        for xx, sgn in ((xa, -1.0), (xb, 1.0)):  # the verges
            shape.poly(
                "boards",
                [
                    (xx, eave - drop_n - 0.15, zn),
                    (xx, eave - drop_n, zn),
                    (xx, ridge, zc),
                    (xx, ridge - 0.15, zc),
                ],
                (sgn, 0.0, 0.0),
            )
            shape.poly(
                "boards",
                [
                    (xx, eave - drop_s - 0.15, zs),
                    (xx, eave - drop_s, zs),
                    (xx, ridge, zc),
                    (xx, ridge - 0.15, zc),
                ],
                (sgn, 0.0, 0.0),
            )
    if hall.chimney is not None:
        cxm = hall.chimney
        top = ridge + 1.2
        shape.box(
            "stone", (cxm - 0.45, ridge - 1.5, zc - 0.35), (cxm + 0.45, top, zc + 0.35), "xXzZ"
        )
        shape.box("ashlar", (cxm - 0.55, top, zc - 0.45), (cxm + 0.55, top + 0.15, zc + 0.45))
        if lod == 0:
            shape.box(
                "dark", (cxm - 0.3, top + 0.15, zc - 0.2), (cxm + 0.3, top + 0.16, zc + 0.2), "Y"
            )
    if hall.apse > 0:
        _apse(shape, hall, base, level, eave, zc, lod)
    if hall.turret and lod < 2:
        tx = x0 + 1.2
        ty = ridge - 0.6
        shape.box("boards", (tx - 0.7, ty, zc - 0.7), (tx + 0.7, ty + 2.2, zc + 0.7), "xXzZ")
        if lod == 0:
            for sgn in (-1.0, 1.0):  # the sound openings
                shape.box(
                    "dark",
                    (tx - 0.3, ty + 1.0, zc + sgn * 0.7 - 0.01),
                    (tx + 0.3, ty + 1.8, zc + sgn * 0.71),
                    "zZ",
                )
        apex = (tx, ty + 4.0, zc)
        cs = [
            (tx - 0.85, zc - 0.85),
            (tx + 0.85, zc - 0.85),
            (tx + 0.85, zc + 0.85),
            (tx - 0.85, zc + 0.85),
        ]
        for i in range(4):
            p, q = cs[i], cs[(i + 1) % 4]
            want = ((p[0] + q[0]) / 2 - tx, 0.6, (p[1] + q[1]) / 2 - zc)
            shape.poly("roof", [(p[0], ty + 2.2, p[1]), (q[0], ty + 2.2, q[1]), apex], want)
    if lod == 0 and enter is not None:  # hollow: the outer walls, the closed attic over the rooms
        t = enter.wall
        slab(shape, (x0, base, z0), (x1, eave, z0 + t), door_gaps(shape.log, True, z0), True)
        slab(shape, (x0, base, z1 - t), (x1, eave, z1), door_gaps(shape.log, True, z1), True)
        slab(shape, (x0, base, z0 + t), (x0 + t, eave, z1 - t), door_gaps(shape.log, False, x0),
             False)  # fmt: skip
        slab(shape, (x1 - t, base, z0 + t), (x1, eave, z1 - t), door_gaps(shape.log, False, x1),
             False)  # fmt: skip
        shape.body_box((x0 + t, enter.top, z0 + t), (x1 - t, eave, z1 - t))
    elif lod == 0:
        shape.body_box((x0, base, z0), (x1, eave, z1))
    if lod == 0:
        shape.prism(
            [(x0, eave, z0), (x1, eave, z0), (x1, eave, z1), (x0, eave, z1)],
            [
                (x0, ridge, zc - 0.05),
                (x1, ridge, zc - 0.05),
                (x1, ridge, zc + 0.05),
                (x0, ridge, zc + 0.05),
            ],
        )
    return shape


def _framing(
    shape: Shape,
    f: Frame,
    width: float,
    v0: float,
    v1: float,
    holes: Sequence[Opening],
    rise: float,
) -> None:
    """Half-timbering on a plastered upper floor (facade ``f``): sill and head plates, posts
    about every 1.3 m and beside the windows, braces in the bays without a window; ``rise``: a
    gable above ``v1`` gets its posts up to the roof line."""
    d = 0.03
    bw = 0.18

    def beam(u0: float, va: float, u1: float, vb: float, wdt: float = bw) -> None:
        du, dv = u1 - u0, vb - va
        ln = math.hypot(du, dv) or 1.0
        pu, pv = -dv / ln * wdt / 2, du / ln * wdt / 2
        pts = [
            f.point(u0 - pu, va - pv, d),
            f.point(u1 - pu, vb - pv, d),
            f.point(u1 + pu, vb + pv, d),
            f.point(u0 + pu, va + pv, d),
        ]
        shape.poly("timber", pts, f.n3())

    beam(0.0, v0 + bw / 2, width, v0 + bw / 2)
    beam(0.0, v1 - bw / 2, width, v1 - bw / 2)
    posts = {0.0 + bw / 2, width - bw / 2}
    for op in holes:
        if op.v < v1:
            posts |= {op.u - bw / 2 - 0.05, op.u + op.w + bw / 2 + 0.05}
    n = max(1, round(width / 1.3))
    for i in range(1, n):
        u = width * i / n
        if all(abs(u - p) > 0.6 for p in posts) and all(
            not (op.u - 0.15 < u < op.u + op.w + 0.15) for op in holes if op.v < v1
        ):
            posts.add(u)
    ps = sorted(posts)
    for u in ps:
        beam(u, v0 + bw, u, v1 - bw)
    for i, (ua, ub) in enumerate(zip(ps, ps[1:], strict=False)):
        if ub - ua < 0.7 or any(ua < op.u + op.w / 2 < ub for op in holes if op.v < v1):
            continue
        if i % 2:
            beam(ua + bw / 2, v0 + bw, ub - bw / 2, v1 - bw)
        else:
            beam(ua + bw / 2, v1 - bw, ub - bw / 2, v0 + bw)
    if rise > 0:  # the gable: a collar beam and a king post
        beam(width * 0.2, v1 + rise * 0.4, width * 0.8, v1 + rise * 0.4)
        beam(width / 2, v1, width / 2, v1 + rise * 0.4 - bw / 2)


def _apse(
    shape: Shape, hall: Hall, base: float, level: float, eave: float, zc: float, lod: int
) -> None:
    """A half-round apse at the east end, stone, small windows, a half cone roof."""
    x1 = hall.rect[2]
    r = hall.apse
    n = 6 if lod < 2 else 3
    a_eave = eave - 1.0
    pts = [
        (
            x1 + r * math.cos(math.pi / 2 - math.pi * i / n),
            zc - r * math.sin(math.pi / 2 - math.pi * i / n),
        )
        for i in range(n + 1)
    ]
    for i in range(n):
        a, b = pts[i], pts[i + 1]
        mx, mz = (a[0] + b[0]) / 2 - x1, (a[1] + b[1]) / 2 - zc
        ln = math.hypot(mx, mz)
        seg = math.dist(a, b)
        h = a_eave - base
        holes = (
            [Opening("window", seg / 2 - 0.25, level - base + 2.4, 0.5, 1.2)]
            if i in (1, n - 2)
            else []
        )
        shape.facade(
            "stone",
            a,
            b,
            (mx / ln, mz / ln),
            base,
            [(0, 0), (seg, 0), (seg, h), (0, h)],
            holes,
            lod,
            depth=0.4,
        )
    apex = (x1, a_eave + r * 0.9, zc)
    for i in range(n):
        a, b = pts[i], pts[i + 1]
        want = ((a[0] + b[0]) / 2 - x1, 0.8, (a[1] + b[1]) / 2 - zc)
        shape.poly("roof", [(a[0], a_eave, a[1]), (b[0], a_eave, b[1]), apex], want)
    if lod == 0:
        ring = [(x, base, z) for x, z in pts]
        shape.prism(ring, [(x, a_eave, z) for x, z in pts])


# --- banners --------------------------------------------------------------------------------


def build_banner(width: float, length: float, standoff: float) -> Shape:
    """A hanging banner: the cloth (local XY, facing +Z, its top at the origin, the pivot) on an
    iron rod with two brackets back to the wall (at z = -``standoff``)."""
    del length  # the cloth comes in ``banner_primitives``
    shape = Shape((0.0, 0.0, 0.0))
    hw = width / 2
    shape.box("iron", (-hw - 0.08, -0.02, -0.02), (hw + 0.08, 0.02, 0.02))
    for x in (-hw + 0.1, hw - 0.1):
        shape.box("iron", (x - 0.015, -0.015, -standoff), (x + 0.015, 0.015, 0.0))
    return shape


def banner_primitives(shape: Shape, width: float, length: float) -> list[Primitive]:
    hw = width / 2
    pos = np.array(
        [(-hw, 0.0, 0.0), (hw, 0.0, 0.0), (hw, -length, 0.0), (-hw, -length, 0.0)], dtype=np.float32
    )
    nrm = np.tile(np.array([0.0, 0.0, 1.0], dtype=np.float32), (4, 1))
    uvs = np.array([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], dtype=np.float32)
    idx = np.array([0, 3, 2, 0, 2, 1], dtype=np.uint32)
    cloth = Primitive(
        "banner",
        (1.0, 1.0, 1.0, 1.0),
        MeshData(pos, nrm, uvs, idx),
        (BANNER_TEX, ""),
        extras={"wind": "hanging", "wind_strength": 0.15, "wind_pivot": [0.0, 0.0, 0.0]},
        alpha_cutoff=0.5,
        double_sided=True,
    )
    return [cloth, *shape.primitives()]


# --- vines ----------------------------------------------------------------------------------


def vine_rows(
    walls: Sequence[dict[str, Any]], height: Height, area: Polygon, spec: dict[str, Any]
) -> list[list[Vec3]]:
    """Rows of vines on the vineyard's treads: lines ``firstM`` + k ``rowM`` behind each riser
    wall on its upper tread (the ground still at the tread's level, ``clearM`` before the next
    riser), stocks every ``stockM``; (x, ground, z) per stock."""
    first, row_m = float(spec.get("firstM", 1.0)), float(spec.get("rowM", 1.6))
    clear, stock = float(spec.get("clearM", 0.8)), float(spec.get("stockM", 1.1))
    tol = float(spec.get("levelTolM", 0.3))
    inner = area.buffer(-0.6)
    rows: list[list[Vec3]] = []
    for w in walls:
        pts, out = w["points"], w["outward"]
        if len(pts) < 3:
            continue
        for k in range(12):
            d = first + k * row_m
            line: list[Pt | None] = []
            for (x, z), (ox, oz), tp in zip(pts, out, w["top"], strict=True):
                up = tp - 0.1
                q = (x + ox * d, z + oz * d)
                r = (x + ox * (d + clear), z + oz * (d + clear))
                ok = (
                    inner.contains(Point(q))
                    and abs(height(*q) - up) < tol
                    and abs(height(*r) - up) < tol
                )
                line.append(q if ok else None)
            if not any(line):
                break
            j = 0
            while j < len(line):
                if line[j] is None:
                    j += 1
                    continue
                e = j
                while e + 1 < len(line) and line[e + 1] is not None:
                    e += 1
                run = [p for p in line[j : e + 1] if p is not None]
                ls = LineString(run) if len(run) > 1 else None
                if ls is not None and ls.length >= 3.0:
                    n = max(2, int(ls.length / stock) + 1)
                    rows.append(
                        [
                            (c[0], height(c[0], c[1]), c[1])
                            for c in (
                                ls.interpolate(ls.length * i / (n - 1)).coords[0] for i in range(n)
                            )
                        ]
                    )
                j = e + 1
    return rows


def build_vines(
    rows: Sequence[Sequence[Vec3]], chunk_m: float
) -> dict[tuple[int, int], list[Shape]]:
    """The rows in chunks of ``chunk_m``: lod 0 stakes and the leaf wall (sides and top), lod 1
    the leaf wall, lod 2 the leaf wall over every third stock."""
    chunks: dict[tuple[int, int], list[Shape]] = {}

    def shapes(x: float, z: float) -> list[Shape]:
        key = (math.floor(x / chunk_m), math.floor(z / chunk_m))
        if key not in chunks:
            o = ((key[0] + 0.5) * chunk_m, 0.0, (key[1] + 0.5) * chunk_m)
            chunks[key] = [Shape(o), Shape(o), Shape(o)]
        return chunks[key]

    for ri, row in enumerate(rows):
        for lod, stride in ((0, 1), (1, 1), (2, 3)):
            sel = list(row[::stride])
            if sel[-1] != row[-1]:
                sel.append(row[-1])
            for i, (a, b) in enumerate(zip(sel, sel[1:], strict=False)):
                sh = shapes(a[0], a[2])[lod]
                dx, dz = b[0] - a[0], b[2] - a[2]
                ln = math.hypot(dx, dz) or 1.0
                nx, nz = -dz / ln * 0.2, dx / ln * 0.2
                ha = 1.2 + 0.15 * _hash01("vine", ri, i)
                hb = 1.2 + 0.15 * _hash01("vine", ri, i + 1)
                lo_a, lo_b = a[1] + 0.45, b[1] + 0.45
                for sgn in (1.0, -1.0):
                    pa = (a[0] + nx * sgn, a[2] + nz * sgn)
                    pb = (b[0] + nx * sgn, b[2] + nz * sgn)
                    sh.poly(
                        "leaves",
                        [
                            (pa[0], lo_a, pa[1]),
                            (pb[0], lo_b, pb[1]),
                            (pb[0], b[1] + hb, pb[1]),
                            (pa[0], a[1] + ha, pa[1]),
                        ],
                        (nx * sgn, 0.0, nz * sgn),
                    )
                sh.poly(
                    "leaves",
                    [
                        (a[0] + nx, a[1] + ha, a[2] + nz),
                        (b[0] + nx, b[1] + hb, b[2] + nz),
                        (b[0] - nx, b[1] + hb, b[2] - nz),
                        (a[0] - nx, a[1] + ha, a[2] - nz),
                    ],
                    (0.0, 1.0, 0.0),
                )
                if lod == 0:
                    sh.obox(
                        "vine",
                        (a[0], a[2]),
                        (dx / ln, dz / ln),
                        0.025,
                        0.025,
                        a[1] - 0.05,
                        a[1] + 1.55,
                        sides_only=True,
                    )
            if lod == 0:
                last = sel[-1]
                shapes(last[0], last[2])[0].obox(
                    "vine",
                    (last[0], last[2]),
                    (1.0, 0.0),
                    0.025,
                    0.025,
                    last[1] - 0.05,
                    last[1] + 1.55,
                    sides_only=True,
                )
    return chunks


# --- waypoints ------------------------------------------------------------------------------


def patrol_points(
    ring: Ring, c: dict[str, Any], level: float, plateau_point: str, rules: Rules
) -> dict[str, Any]:
    """The points of the guards' rounds (contract with engine): ``WP_BURG_PATROL_RING_NN`` on
    the wall walk from one side of the gatehouse round to the other, ``..._ZWINGER_NN`` in the
    Zwinger; the stairs, the postern and the court (``WP_BURG_HOF_TOR``) tie them to the castle
    road's plateau point."""
    pc = c.get("patrol", {})
    step = float(pc.get("stepM", 8.0))
    cw = castle_rules(rules, c["ringWall"]).get("cityWall")
    gate_al = float(cw["gate"]["alongM"])
    pm = float(cw["parapetM"])
    t = float(cw["thicknessM"])
    path, prof, spec = ring.path, ring.prof, ring.spec
    points: list[dict[str, Any]] = []
    edges: list[tuple[str, str]] = []

    def add(name: str, x: float, y: float, z: float, d: Pt | None = None) -> str:
        p: dict[str, Any] = {"name": name, "pos": [round(x, 3), round(y, 3), round(z, 3)]}
        if d is not None:
            ln = math.hypot(*d) or 1.0
            p["dir"] = [round(d[0] / ln, 4), 0.0, round(d[1] / ln, 4)]
        points.append(p)
        return name

    def walk_at(s: float) -> tuple[float, float, float]:
        p = path.point(s) + path.miter(s) * (-pm / 2)
        return float(p[0]), walk_height(prof, spec, s), float(p[1])

    s0 = ring.gate_s + gate_al / 2 + 1.0
    s1 = ring.gate_s + path.length - gate_al / 2 - 1.0
    marks = sorted({s0, s1, *(v for v in path.vertices_between(s0, s1))})
    ss: list[float] = []
    for a, b in zip(marks, marks[1:], strict=False):
        n = max(1, round((b - a) / step))
        ss += [a + (b - a) * i / n for i in range(n)]
    ss.append(s1)
    names = []
    for i, s in enumerate(ss):
        x, y, z = walk_at(s)
        d = path.direction(s)
        names.append(add(f"WP_BURG_PATROL_RING_{i:02d}", x, y, z, (float(d[0]), float(d[1]))))
    edges += list(zip(names, names[1:], strict=False))
    f = _Frame3(path, ring.gate_s)
    court = f.p(0.0, -float(cw["gate"]["depthM"]) / 2 - 2.0)
    hof = add(
        "WP_BURG_HOF_TOR", float(court[0]), level, float(court[1]), (float(-f.n[0]), float(-f.n[1]))
    )
    edges.append((hof, plateau_point))
    width = float(cw["stairs"]["width"])
    for k, st in enumerate(ring.stairs, 1):
        # on the top tread, past the foot on the stair's axis, then out into the court beside
        # it (the way to the gate passes clear of the stair's open side)
        sf = _Frame3(path, st.s_top)
        end = st.direction * (st.steps * st.run + 0.8)
        top = sf.p(st.direction * st.run * 0.5, spec.inner - width / 2)
        foot = sf.p(end, spec.inner - width / 2)
        yard = sf.p(end, spec.inner - width - 1.3)
        a = add(f"WP_BURG_TREPPE_{k}_OBEN", float(top[0]), st.top, float(top[1]))
        b = add(f"WP_BURG_TREPPE_{k}_UNTEN", float(foot[0]), st.bottom, float(foot[1]))
        y = add(f"WP_BURG_TREPPE_{k}_HOF", float(yard[0]), st.bottom, float(yard[1]))
        near = min(range(len(ss)), key=lambda i: _ring_gap(ss[i], st.s_top, path.length))
        edges += [(names[near], a), (a, b), (b, y), (y, hof)]
    for k, s in enumerate(ring.pforte_s, 1):
        pf = _Frame3(path, s)
        inn = pf.p(0.0, -t / 2 - 1.2)
        out = pf.p(0.0, t / 2 + 1.2)
        a = add(f"WP_BURG_PFORTE_{k}_INNEN", float(inn[0]), level, float(inn[1]))
        b = add(f"WP_BURG_PFORTE_{k}_AUSSEN", float(out[0]), level, float(out[1]))
        edges += [(plateau_point, a), (a, b)]
        zw = pc.get("zwinger")
        if zw:
            line = LineString(zw)
            n = max(1, round(line.length / step))
            zn = []
            for i in range(n + 1):
                q = line.interpolate(line.length * i / n)
                zn.append(add(f"WP_BURG_PATROL_ZWINGER_{i:02d}", q.x, level, q.y))
            edges += list(zip(zn, zn[1:], strict=False))
            at = {p["name"]: (p["pos"][0], p["pos"][2]) for p in points}
            near_z = min(zn, key=lambda nm: math.dist(at[nm], (float(out[0]), float(out[1]))))
            edges.append((b, near_z))
    return {"points": points, "edges": [list(e) for e in edges]}


def _ring_gap(a: float, b: float, length: float) -> float:
    """Distance of two arc lengths on a closed ring."""
    d = abs(a - b) % length
    return min(d, length - d)


# --- the whole castle -----------------------------------------------------------------------


@dataclass
class Castle:
    outputs: list[Output]
    waypoints: dict[str, Any]
    stats: dict[str, Any]
    vobs: list[dict[str, Any]] = field(default_factory=list)  # W9-3: mobs, props, lights inside
    zones: list[dict[str, Any]] = field(default_factory=list)  # W9-3: the rooms' indoor zones


def decal_primitives(tex: str, width: float, height: float) -> list[Primitive]:
    """A picture (the castle's arms): a quad facing +Z, its foot's middle at the origin, the
    texture's alpha cut out (MASK)."""
    hw = width / 2
    pos = np.array([(-hw, 0.0, 0.0), (hw, 0.0, 0.0), (hw, height, 0.0), (-hw, height, 0.0)],
                   dtype=np.float32)  # fmt: skip
    nrm = np.tile(np.array([0.0, 0.0, 1.0], dtype=np.float32), (4, 1))
    uvs = np.array([(0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0)], dtype=np.float32)
    idx = np.array([0, 1, 2, 0, 2, 3], dtype=np.uint32)
    return [Primitive("arms", (1.0, 1.0, 1.0, 1.0), MeshData(pos, nrm, uvs, idx), (tex, ""),
                      alpha_cutoff=0.5)]  # fmt: skip


def build_castle(
    spec: Spec, rules: Rules, height: Height, vineyard_walls: Sequence[dict[str, Any]] = ()
) -> Castle:
    c = spec.castle
    if c is None:
        raise BurgError("engelberg.json has no castle")
    plateau = spec.plateau
    mid = plateau.centroid
    level = round(height(mid.x, mid.y), 3)
    k = spec.data["keep"]
    keep_fp = box(
        float(k["center"][0]) - float(k["sizeM"]) / 2,
        float(k["center"][1]) - float(k["sizeM"]) / 2,
        float(k["center"][0]) + float(k["sizeM"]) / 2,
        float(k["center"][1]) + float(k["sizeM"]) / 2,
    )
    halls = [Hall.load(key, d) for key, d in c["halls"].items()]
    footprints = [keep_fp, *(h.footprint for h in halls)]
    ring = build_ring(c, rules, height, footprints)
    outputs = list(ring.outputs)
    outputs.append(build_portcullis(c, ring, rules))
    prefix = spec.data["road"].get("waypointPrefix", "WP_LEO_BURGWEG")
    wp = patrol_points(ring, c, level, f"{prefix}_PLATEAU", rules)
    ins = c.get("inside")  # W9-3: the rooms
    if ins:
        from gothar_worldgen import burg_inside as bi

        plan = bi.InsidePlan()
        bi.court_points(plan, ins.get("courtPoints", []), level)
    if ins and k.get("inside"):
        keep_in = bi.keep_enter(k, level)
        keep_levels = [build_keep(k, level, lod, keep_in) for lod in range(3)]
        bi.build_keep_inside(plan, k, level, keep_levels[0].log)
        if k["inside"].get("gallery"):
            ring_y = max(p["pos"][1] for p in wp["points"]
                         if p["name"].startswith("WP_BURG_PATROL_RING"))  # fmt: skip
            bi.build_gallery(plan, k, level, ring_y)
    else:
        keep_levels = [build_keep(k, level, lod) for lod in range(3)]
    outputs.append(Output("bergfried", "keep", keep_levels))
    for h in halls:
        hs = ins.get("halls", {}).get(h.key) if ins else None
        if hs:
            enter = bi.hall_enter(h, hs, level)
            levels = [
                build_hall(h, level, 0, enter),
                *(build_hall(h, level, lod) for lod in (1, 2)),
            ]
            bi.build_hall_inside(plan, h, hs, level, levels[0].log)
        else:
            levels = [build_hall(h, level, lod) for lod in range(3)]
        outputs.append(Output(f"halle_{h.key}", "hall", levels))
    if ins:
        for key, sp in ins.get("sheds", {}).items():
            bi.build_shed(plan, key, sp, level)
        for f in ins.get("court", []):
            plan.fp(str(f["type"]), str(f.get("room", "HOF")), float(f["at"][0]), level,
                    float(f["at"][1]), bi._unit(f["face"]))  # fmt: skip
        for yard in ins.get("yards", {}).values():
            bi.build_yard(plan, str(yard["name"]), yard, level)
        if ins.get("winch"):  # W9-4: the portcullis' winch
            plan.outputs.append(bi.build_winch(plan, ins["winch"], level))
        outputs += plan.outputs
        arms = ins.get("arms")
        if arms:
            outputs.append(Output("wappen", "decal_model", [Shape((0.0, 0.0, 0.0))], category=None,
                                  decal=(bi.ARMS_TEX, float(arms[0]), float(arms[1]))))  # fmt: skip
        wp["points"] += plan.points
        wp["edges"] += plan.edges
        wp["freepoints"] = plan.freepoints
    # banners: the cloth (figuren), its rod; placed on the faces named in the data
    banners = c.get("banners", {})
    sizes = {name: (float(v[0]), float(v[1])) for name, v in banners.get("sizes", {}).items()}
    standoff = float(banners.get("standoffM", 0.4))
    for size_name, (bw, bl) in sizes.items():
        outputs.append(
            Output(
                f"banner_{size_name}",
                "banner_model",
                [build_banner(bw, bl, standoff)],
                category=None,
                banner=(bw, bl),
            )
        )
    places = []
    for i, bp in enumerate(banners.get("places", [])):
        if bp["size"] not in sizes:
            raise BurgError(f"banner {i}: size {bp['size']} unknown")
        nx, nz = float(bp["facing"][0]), float(bp["facing"][1])
        x, z = float(bp["at"][0]) + nx * standoff, float(bp["at"][1]) + nz * standoff
        places.append(
            {
                "id": f"banner_{i:02d}",
                "model": f"banner_{bp['size']}",
                "pos": [round(x, 3), round(level + float(bp["topM"]), 3), round(z, 3)],
                "rot": _yaw_quat(nx, nz),
            }
        )
    # vines on the terraces
    vy = spec.vineyard()
    rows: list[list[Vec3]] = []
    if vy is not None and c.get("vines") and vineyard_walls:
        corridor = spec.road_line.buffer(spec.road_half + 2.0)
        rows = vine_rows(vineyard_walls, height, vy.difference(corridor), c["vines"])
        for (cx, cz), levels in sorted(
            build_vines(rows, float(c["vines"].get("chunkM", 32.0))).items()
        ):
            key = f"reben_{cx}_{cz}".replace("-", "m")
            outputs.append(Output(key, "vines", levels, category=None))
    wp["banners"] = places
    stats = {
        "level": level,
        "pieces": len(outputs),
        "ringPieces": sum(1 for o in ring.outputs if o.kind == "wall"),
        "stairs": len(ring.stairs),
        "posterns": len(ring.pforte_s),
        "banners": len(places),
        "vineRows": len(rows),
        "vineM": round(sum(LineString([(p[0], p[2]) for p in r]).length for r in rows), 1),
        "waypoints": len(wp["points"]),
    }
    if ins:
        stats.update(rooms=len(plan.rooms), insideVobs=len(plan.vobs),
                     freepoints=len(plan.freepoints), zones=len(plan.zones))  # fmt: skip
        return Castle(outputs, wp, stats, plan.vobs, plan.zones)
    return Castle(outputs, wp, stats)


def write_castle(castle: Castle, out_dir: Path, vfs_dir: str) -> dict[str, Any]:
    """One ``.glb`` per output (levels as ``_lod1``/``_lod2`` nodes), the index; stale files go."""
    out_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    models: dict[str, str] = {}
    tris = {0: 0, 1: 0, 2: 0}
    for o in castle.outputs:
        if o.banner is not None:
            bw, bl = o.banner
            prims = banner_primitives(o.levels[0], bw, bl)
            parts: list[Part] = []
        elif o.decal is not None:
            prims = decal_primitives(*o.decal)
            parts = []
        else:
            prims = o.levels[0].primitives()
            parts = [
                Part(f"{o.key}{LODS[i]}", (0.0, 0.0, 0.0), lv.primitives())
                for i, lv in enumerate(o.levels[1:], 1)
                if lv.triangles
            ]
        if not prims:
            continue
        node = f"{o.key}{LODS[0]}" if not parts else o.key
        data = glb_bytes_multi(prims, node, o.levels[0].collision, parts)
        path = out_dir / f"{o.key}.glb"
        if not path.is_file() or path.read_bytes() != data:
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        mesh = f"{vfs_dir}/{o.key}.glb"
        models[o.key] = mesh
        for i, lv in enumerate(o.levels):
            tris[i] += lv.triangles
        if o.kind in ("banner_model", "decal_model", "winch_model"):
            continue
        pos = o.origin
        e: dict[str, Any] = {
            "id": o.key,
            "kind": o.kind,
            "mesh": mesh,
            "pos": [round(float(v), 4) for v in pos],
            "triangles": o.levels[0].triangles,
        }
        if o.rot:
            e["rot"] = o.rot
        if o.name:
            e["name"] = o.name
        if o.category:
            e["category"] = o.category
        if o.components:
            e["components"] = o.components
        entries.append(e)
    for bp in castle.waypoints.get("banners", []):
        entries.append(
            {
                "id": bp["id"],
                "kind": "banner",
                "mesh": models[bp["model"]],
                "pos": bp["pos"],
                "rot": bp["rot"],
                "triangles": 0,
            }
        )
    referenced = {f"{k}.glb" for k in models}
    for stale in out_dir.glob("*.glb"):
        if stale.name not in referenced:
            stale.unlink()
    stats = dict(
        castle.stats,
        triangles=tris[0],
        trianglesLod1=tris[1],
        trianglesLod2=tris[2],
        collision=sum(len(o.levels[0].collision) for o in castle.outputs),
    )
    waypoints = {k: v for k, v in castle.waypoints.items() if k != "banners"}
    out: dict[str, Any] = {
        "format": INDEX_FORMAT,
        "version": INDEX_VERSION,
        "entries": entries,
        "waypoints": waypoints,
        "stats": stats,
    }
    if castle.vobs:  # W9-3: what stands in the rooms (the arms' model by its file)

        def model(v: dict[str, Any]) -> dict[str, Any]:  # "@<key>": the model castle writes
            m = str(v.get("mesh", ""))
            return dict(v, mesh=models[m[1:]]) if m.startswith("@") else v

        out["vobs"] = [model(v) for v in castle.vobs]
    if castle.zones:
        out["zones"] = castle.zones
    return out


def roofed(data_dir: Path) -> list[dict[str, Any]]:
    """The castle's enterable buildings as footprints (W9-3; for the grass mask: no grass grows
    through their floors): the halls with rooms, the keep, the sheds."""
    spec = Spec.load(data_dir)
    c = spec.castle if spec is not None else None
    if c is None or not c.get("inside"):
        return []
    out = []
    for key, d in c["halls"].items():
        if key in c["inside"].get("halls", {}):
            x0, z0, x1, z1 = (float(v) for v in d["rect"])
            out.append({"footprint": [[x0, z0], [x1, z0], [x1, z1], [x0, z1]]})
    k = spec.data["keep"]  # type: ignore[union-attr]
    if k.get("inside"):
        h = float(k["sizeM"]) / 2
        cx, cz = float(k["center"][0]), float(k["center"][1])
        out.append({"footprint": [[cx - h, cz - h], [cx + h, cz - h], [cx + h, cz + h],
                                  [cx - h, cz + h]]})  # fmt: skip
    for sh in c["inside"].get("sheds", {}).values():
        x0, z0, x1, z1 = (float(v) for v in sh["rect"])
        out.append({"footprint": [[x0, z0], [x1, z0], [x1, z1], [x0, z1]]})
    return out


def write_index(path: Path, index: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8", newline="\n")


def load_index(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("format") != INDEX_FORMAT or doc.get("version") != INDEX_VERSION:
        raise BurgError(f"{path.name}: not a {INDEX_FORMAT} v{INDEX_VERSION} file")
    return doc
