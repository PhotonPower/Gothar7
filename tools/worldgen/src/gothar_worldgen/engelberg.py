"""The Engelberg east of the town (W9-1, ``data/<site>/engelberg.json``; plan approved by the
project owner 2026-11-28: a Staufer castle, lived in, the Engelberg tower becomes its keep).

What the terrain gets here, in ``export-terrain`` after the hand-made pads:

- **Vineyard terraces** on the south-west slope (``vineyard``): the ground inside the polygon
  smoothed over ``smoothM`` and cut into treads ``riseM`` apart along its contours; a dry stone
  wall holds each riser (a wall ``high``: its face towards the lower tread). The terraces ease
  back into the slope over ``fadeM`` outside the polygon; the castle road keeps its own ground.
- **Castle road** (``road``): from the town gate in serpentines up to the plateau, ``widthM``
  wide, level across, its profile the smoothed ground limited to ``maxDeg``; the ground beside
  it eases back over ``fadeM``. It joins the streets (``street``: a gravel country road) and gets
  waypoints every ``waypointM`` (``WP_<prefix>_<NNN>``), tied to the town's waynet at its start.
- **Castle plateau** (``plateau``): the polygon levelled at ``y`` (or the mean ground in it);
  where the ground outside lies ``wallMinM`` lower or higher, a mortared retaining wall holds the
  edge (a parapet of ``parapetM`` over the plateau; the gate's gap left open). The keep's place
  (``keep``) stays free; its LoD2 tower is left out (``data/<site>/buildings``).
- **Clearing** (``clearingM`` round the plateau, the road's corridor): no vegetation; the summit
  forest round it (``forestM``) is planted near (trees, not distant clumps) by the vegetation.

The walls go into ``generated/retaining_walls.json`` beside the old town's (``streetworks``
builds them). Mechanics here, values in the data file.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from gothar_worldgen.export.retaining import FOUND_M, Wall
from gothar_worldgen.export.terrain import Grid

FILE_NAME = "engelberg.json"
FORMAT_VERSION = 1
Pt = tuple[float, float]
Height = Callable[[float, float], float]


class EngelbergError(ValueError):
    pass


@dataclass(frozen=True)
class Spec:
    data: dict[str, Any]

    @classmethod
    def load(cls, data_dir: Path) -> Spec | None:
        path = data_dir / FILE_NAME
        if not path.is_file():
            return None
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise EngelbergError(f"{path.name}: {e}") from e
        if doc.get("version") != FORMAT_VERSION:
            raise EngelbergError(f"{path.name}: version {doc.get('version')} != {FORMAT_VERSION}")
        for key in ("plateau", "road"):
            if key not in doc:
                raise EngelbergError(f"{path.name}: missing '{key}'")
        if len(doc["road"].get("points", [])) < 2:
            raise EngelbergError(f"{path.name}: the road needs at least two points")
        return cls(doc)

    @property
    def plateau(self) -> Polygon:
        return Polygon(self.data["plateau"]["polygon"]).buffer(0)

    @property
    def road_line(self) -> LineString:
        return LineString(self.data["road"]["points"])

    @property
    def road_half(self) -> float:
        return float(self.data["road"]["widthM"]) / 2

    def street(self) -> dict[str, Any]:
        """The road as a street of the street document (a gravel country road; the waynet
        takes it from :func:`waypoints`, not from the street axes)."""
        r = self.data["road"]
        return {
            "osmId": "engelberg_road",
            "name": r.get("name", "Burgweg"),
            "highway": "track",
            "widthM": float(r["widthM"]),
            "surface": "gravel",
            "rural": "landstrasse",
            "points": [[float(x), float(z)] for x, z in r["points"]],
            "waynet": False,
        }

    def clearing(self) -> BaseGeometry:
        """Where no vegetation stands: round the plateau and along the road."""
        out = self.plateau.buffer(float(self.data.get("clearingM", 30.0)))
        return unary_union([out, self.road_line.buffer(self.road_half + 2.0)])

    def forest_near(self) -> BaseGeometry:
        """The summit forest planted near (trees) instead of as distant clumps."""
        return self.plateau.buffer(float(self.data.get("forestM", 150.0)))

    def vineyard(self) -> Polygon | None:
        v = self.data.get("vineyard")
        if not v:
            return None
        return Polygon(v["polygon"]).buffer(0)


# --- terrain --------------------------------------------------------------------------------


def _cells(grid: Grid, geom: BaseGeometry) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(rows, cols, x, z) of the samples in ``geom``'s bounds (flattened)."""
    x0, z0, x1, z1 = geom.bounds
    c0 = max(0, int((x0 - grid.first_x) / grid.cell))
    c1 = min(grid.width - 1, int(math.ceil((x1 - grid.first_x) / grid.cell)))
    r0 = max(0, int((z0 - grid.first_z) / grid.cell))
    r1 = min(grid.height - 1, int(math.ceil((z1 - grid.first_z) / grid.cell)))
    rows, cols = np.mgrid[r0 : r1 + 1, c0 : c1 + 1]
    rows, cols = rows.ravel(), cols.ravel()
    return rows, cols, grid.first_x + cols * grid.cell, grid.first_z + rows * grid.cell


def _smoothed(heights: np.ndarray, radius: int) -> np.ndarray:
    """Box blur (twice: close to a Gaussian) of ``heights`` over ``radius`` cells."""
    if radius <= 0:
        return heights.copy()
    out = heights
    for _ in range(2):
        pad = np.pad(out, radius, mode="edge")
        c = pad.cumsum(0).cumsum(1)
        c = np.pad(c, ((1, 0), (1, 0)))
        k = 2 * radius + 1
        out = (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)
    return out


@dataclass
class Result:
    grid: Grid
    walls: list[Wall] = field(default_factory=list)
    road: list[tuple[float, float, float]] = field(default_factory=list)  # (x, y, z) every metre
    stats: dict[str, Any] = field(default_factory=dict)


def road_profile(
    line: LineString,
    height: Height,
    spec: dict[str, Any],
    end_y: float,
) -> list[tuple[float, float, float]]:
    """(x, y, z) every metre along the road: the ground smoothed over ``smoothM`` and limited to
    ``maxDeg`` either way, from the ground at its start to ``end_y`` at the plateau."""
    n = max(2, int(math.ceil(line.length)) + 1)
    ts = np.linspace(0.0, line.length, n)
    xz = [line.interpolate(float(t)).coords[0] for t in ts]
    ds = line.length / (n - 1)
    h = np.array([height(x, z) for x, z in xz])
    k = max(1, int(float(spec.get("smoothM", 20.0)) / ds / 2))
    pad = np.pad(h, k, mode="edge")
    smooth = np.convolve(pad, np.ones(2 * k + 1) / (2 * k + 1), mode="valid")
    smooth[0], smooth[-1] = h[0], end_y
    g = math.tan(math.radians(float(spec["maxDeg"]))) * ds
    y = smooth.copy()
    for _ in range(4):  # forward and back until both ends hold and no step exceeds the grade
        for i in range(1, n):
            y[i] = min(max(y[i], y[i - 1] - g), y[i - 1] + g)
        y[-1] = end_y
        for i in range(n - 2, -1, -1):
            y[i] = min(max(y[i], y[i + 1] - g), y[i + 1] + g)
        y[0] = h[0]
    return [(float(x), float(yy), float(z)) for (x, z), yy in zip(xz, y, strict=True)]


def _shape_road(
    heights: np.ndarray,
    grid: Grid,
    line: LineString,
    profile: Sequence[tuple[float, float, float]],
    half: float,
    fade: float,
    keep: BaseGeometry,
) -> int:
    """The road level across at its profile; the ground beside it eases back over ``fade``.
    Samples in ``keep`` (the plateau) stay."""
    reach = line.buffer(half + fade)
    rows, cols, xs, zs = _cells(grid, reach)
    pts = shapely.points(xs, zs)
    inside = shapely.contains(reach, pts) & ~shapely.contains(keep, pts)
    rows, cols, pts = rows[inside], cols[inside], pts[inside]
    d = shapely.distance(line, pts)
    s = np.array([line.project(p) for p in pts])
    ys = np.array([p[1] for p in profile])
    target = np.interp(s, np.linspace(0.0, line.length, len(ys)), ys)
    w = np.clip(1.0 - (d - half) / fade, 0.0, 1.0)
    w = w * w * (3 - 2 * w)  # smoothstep: no kink where the bank meets the slope
    heights[rows, cols] += (target - heights[rows, cols]) * w
    return int((w > 0).sum())


def _edge_walls(
    key: str,
    poly: Polygon,
    level: float,
    ground: Grid,
    spec: dict[str, Any],
    gaps: Sequence[tuple[Pt, float]] = (),
    style: str = "mortared",
    only: BaseGeometry | None = None,
) -> list[Wall]:
    """Walls along ``poly``'s ring where the ground outside (``probeM`` out) lies ``wallMinM``
    lower (a wall carrying the level with a parapet) or higher (holding the slope); runs of at
    least ``minRunM``; none in ``gaps`` ((point, half width): a gate) or outside ``only``."""
    probe, low_m = float(spec.get("probeM", 1.5)), float(spec["wallMinM"])
    parapet, run_m = float(spec.get("parapetM", 0.6)), float(spec.get("minRunM", 2.0))
    ring = LineString(poly.exterior.coords)
    if poly.exterior.is_ccw:  # walk the ring clockwise (x east, z south): outward is the left
        ring = LineString(list(ring.coords)[::-1])
    n = max(4, int(ring.length) + 1)
    samples: list[tuple[str | None, Pt, Pt, float]] = []
    for t in np.linspace(0.0, ring.length, n):
        p = ring.interpolate(float(t))
        q = ring.interpolate(float(min(t + 0.3, ring.length)))
        r = ring.interpolate(float(max(t - 0.3, 0.0)))
        dx, dz = q.x - r.x, q.y - r.y
        ln = math.hypot(dx, dz) or 1.0
        ox, oz = dz / ln, -dx / ln  # outward
        if poly.contains(Point(p.x + ox * 0.5, p.y + oz * 0.5)):
            ox, oz = -ox, -oz
        outside = ground.height_at(p.x + ox * probe, p.y + oz * probe)
        kind: str | None = None
        if outside < level - low_m:
            kind = "low"
        elif outside > level + low_m:
            kind = "high"
        if any(math.dist((p.x, p.y), g) < hw for g, hw in gaps):
            kind = None
        if only is not None and not only.contains(Point(p.x, p.y)):
            kind = None
        samples.append((kind, (p.x, p.y), (ox, oz), outside))
    walls: list[Wall] = []
    k = 0
    spacing = ring.length / (n - 1)
    while k < len(samples):
        kind = samples[k][0]
        if kind is None:
            k += 1
            continue
        j = k
        while j + 1 < len(samples) and samples[j + 1][0] == kind:
            j += 1
        if (j - k) * spacing >= run_m:
            w = Wall(f"{key}_{len(walls)}", "high" if kind == "high" else "low", style)
            for _, (x, z), (ox, oz), outside in samples[k : j + 1]:
                if kind == "low":  # the face looks out over the drop, the wall carries the level
                    w.points.append((x + ox * 0.0, z + oz * 0.0))
                    w.outward.append((-ox, -oz))
                    w.base.append(outside - FOUND_M)
                    w.top.append(level + parapet)
                else:  # the face looks in over the level, the wall holds the slope outside
                    w.points.append((x, z))
                    w.outward.append((ox, oz))
                    w.base.append(level - FOUND_M)
                    w.top.append(max(outside + 0.1, level + 0.4))
            walls.append(w)
        k = j + 1
    return walls


def _vineyard(
    heights: np.ndarray,
    grid: Grid,
    poly: Polygon,
    spec: dict[str, Any],
    road: BaseGeometry,
    walls_spec: dict[str, Any],
) -> tuple[list[Wall], dict[str, Any]]:
    """Treads ``riseM`` apart along the smoothed contours inside ``poly`` (the road's corridor
    left out), each riser held by a dry stone wall."""
    rise = float(spec["riseM"])
    fade = float(spec.get("fadeM", 3.0))
    area = poly.difference(road)
    reach = area.buffer(fade + 2 * grid.cell)
    rows, cols, xs, zs = _cells(grid, reach.buffer(float(spec.get("smoothM", 6.0)) * 2))
    r0, c0 = int(rows.min()), int(cols.min())
    r1, c1 = int(rows.max()), int(cols.max())
    sub = heights[r0 : r1 + 1, c0 : c1 + 1]
    smooth = _smoothed(sub, max(1, int(float(spec.get("smoothM", 6.0)) / grid.cell)))
    base = math.floor(float(smooth.min()) / rise) * rise
    level = np.floor((smooth - base) / rise)  # the tread index of every sample
    cell = grid.cell

    def region(k: float) -> BaseGeometry:  # the ground of treads >= k, smoothed outline
        rr, cc = np.nonzero(level >= k)
        if len(rr) == 0:
            return Polygon()
        x = grid.first_x + (cc + c0) * cell
        z = grid.first_z + (rr + r0) * cell
        boxes = shapely.box(x - cell / 2, z - cell / 2, x + cell / 2, z + cell / 2)
        u = shapely.union_all(boxes)
        r = float(spec.get("roundM", 2.0))
        return u.buffer(r, quad_segs=4).buffer(-2 * r, quad_segs=4).buffer(r, quad_segs=4)

    ks = sorted({int(v) for v in np.unique(level)})
    regions = {k: region(float(k)) for k in ks}
    # every sample takes the tread of the highest region it lies in (the outlines smoothed)
    rr_all, cc_all = np.mgrid[r0 : r1 + 1, c0 : c1 + 1]
    pts = shapely.points(grid.first_x + cc_all.ravel() * cell, grid.first_z + rr_all.ravel() * cell)
    tread = np.full(pts.shape, float(ks[0]))
    for k in ks[1:]:
        tread[shapely.contains(regions[k], pts)] = float(k)
    target = base + tread * rise + rise * 0.5
    d = shapely.distance(area, pts)
    w = np.clip(1.0 - d / fade, 0.0, 1.0)
    w = w * w * (3 - 2 * w)
    flat = sub.ravel()
    new = flat + (target - flat) * w
    heights[r0 : r1 + 1, c0 : c1 + 1] = new.reshape(sub.shape)
    walls: list[Wall] = []
    inner = area.buffer(-0.5)
    for k in ks[1:]:
        lower, upper = base + (k - 1) * rise + rise * 0.5, base + k * rise + rise * 0.5
        reg = regions[k]
        polys = reg.geoms if isinstance(reg, MultiPolygon) else [reg]
        for pi, part in enumerate(polys):
            if part.is_empty or part.area < 4.0:
                continue
            for wall in _riser_walls(f"vineyard_{k}_{pi}", part, lower, upper, inner, walls_spec):
                walls.append(wall)
    length = sum(LineString(w.points).length for w in walls if len(w.points) > 1)
    return walls, {"treads": len(ks), "walls": len(walls), "wallM": round(length, 1), "riseM": rise}


def _riser_walls(
    key: str,
    upper_poly: Polygon,
    lower: float,
    upper: float,
    inner: BaseGeometry,
    spec: dict[str, Any],
) -> list[Wall]:
    """Dry stone walls along ``upper_poly``'s ring inside ``inner``: the face towards the lower
    tread, the wall holding the upper one."""
    run_m = float(spec.get("minRunM", 2.0))
    ring = upper_poly.exterior
    line = LineString(ring.coords)
    n = max(4, int(line.length) + 1)
    pts = [line.interpolate(float(t)) for t in np.linspace(0.0, line.length, n)]
    ok = [inner.contains(p) for p in pts]
    walls: list[Wall] = []
    k = 0
    spacing = line.length / (n - 1)
    while k < n:
        if not ok[k]:
            k += 1
            continue
        j = k
        while j + 1 < n and ok[j + 1]:
            j += 1
        if (j - k) * spacing >= run_m:
            w = Wall(f"{key}_{len(walls)}", "high", "dry")
            for i in range(k, j + 1):
                p = pts[i]
                q, r = pts[min(i + 1, n - 1)], pts[max(i - 1, 0)]
                dx, dz = q.x - r.x, q.y - r.y
                ln = math.hypot(dx, dz) or 1.0
                ox, oz = -dz / ln, dx / ln
                if not upper_poly.contains(Point(p.x + ox * 0.6, p.y + oz * 0.6)):
                    ox, oz = -ox, -oz  # towards the upper tread
                w.points.append((p.x, p.y))
                w.outward.append((ox, oz))
                w.base.append(lower - FOUND_M)
                w.top.append(upper + 0.1)
            walls.append(w)
        k = j + 1
    return walls


def shape_terrain(grid: Grid, spec: Spec, walls_spec: dict[str, Any]) -> Result:
    """Vineyard terraces, the road and the plateau, in that order (the plateau last: it wins
    where the road meets it). ``walls_spec``: ``streetworks.json`` ``walls`` (thickness)."""
    heights = np.array(grid.heights, dtype=np.float64, copy=True)
    d = spec.data
    plateau = spec.plateau
    p = d["plateau"]
    if p.get("y") is not None:
        level = float(p["y"])
    else:
        rows, cols, xs, zs = _cells(grid, plateau)
        inside = shapely.contains(plateau, shapely.points(xs, zs))
        level = round(float(heights[rows[inside], cols[inside]].mean()), 2)
    res = Result(grid)
    road = spec.road_line
    corridor = road.buffer(spec.road_half + float(d["road"].get("fadeM", 4.0)) + 1.0)
    vy = spec.vineyard()
    if vy is not None:
        walls, st = _vineyard(heights, grid, vy, d["vineyard"], corridor, walls_spec)
        res.walls += walls
        res.stats["vineyard"] = st
    g1 = Grid(heights, grid.first_x, grid.first_z, grid.cell)
    profile = road_profile(road, g1.height_at, d["road"], level)
    cells = _shape_road(
        heights, grid, road, profile, spec.road_half, float(d["road"].get("fadeM", 4.0)), plateau
    )
    res.road = profile
    ds = road.length / max(1, len(profile) - 1)  # along the road (a chord cuts a hairpin short)
    steep = max(
        (
            math.degrees(math.atan2(abs(b[1] - a[1]), ds))
            for a, b in zip(profile, profile[1:], strict=False)
        ),
        default=0.0,
    )
    res.stats["road"] = {
        "m": round(road.length, 1),
        "cells": cells,
        "fromY": round(profile[0][1], 2),
        "toY": round(profile[-1][1], 2),
        "steepestDeg": round(steep, 1),
    }
    ground = Grid(heights.copy(), grid.first_x, grid.first_z, grid.cell)
    rows, cols, xs, zs = _cells(grid, plateau.buffer(grid.cell * 0.5))
    inside = shapely.contains(plateau.buffer(grid.cell * 0.5), shapely.points(xs, zs))
    heights[rows[inside], cols[inside]] = level
    gate = p.get("gate")
    gaps = [((float(gate[0]), float(gate[1])), float(p.get("gateHalfM", 3.0)))] if gate else []
    res.walls += _edge_walls("plateau", plateau, level, ground, p, gaps)
    res.stats["plateau"] = {
        "y": level,
        "m2": round(plateau.area, 1),
        "cells": int(inside.sum()),
        "walls": sum(1 for w in res.walls if w.key.startswith("plateau")),
    }
    res.grid = Grid(heights, grid.first_x, grid.first_z, grid.cell)
    _found_all(res.walls, res.grid)
    return res


def _found_all(walls: Sequence[Wall], ground: Grid) -> None:
    for wall in walls:
        for i, ((x, z), (ox, oz)) in enumerate(zip(wall.points, wall.outward, strict=True)):
            low = min(ground.height_at(x + ox * t, z + oz * t) for t in (-0.3, 0.0, 0.5, 1.0))
            wall.base[i] = min(wall.base[i], low - FOUND_M)


def add_walls(plan_path: Path, walls: Sequence[Wall]) -> None:
    """The walls into the retaining walls' plan (``streetworks`` builds them with the others)."""
    doc = (
        json.loads(plan_path.read_text("utf-8"))
        if plan_path.is_file()
        else {
            "format": "gothar-retaining-walls",
            "version": 1,
            "stats": {},
            "walls": [],
            "steps": [],
        }
    )
    doc["walls"] = [
        w for w in doc.get("walls", []) if not w["id"].startswith(("plateau_", "vineyard_"))
    ]
    doc["walls"] += [w.json() for w in walls]
    doc.setdefault("stats", {})["engelberg"] = len(walls)
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8", newline="\n")


# --- waynet ---------------------------------------------------------------------------------


def waypoints(spec: Spec, height: Height) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """Points every ``waypointM`` along the road and onto the plateau (to its middle), with
    their edges in order."""
    r = spec.data["road"]
    prefix = r.get("waypointPrefix", "WP_LEO_BURGWEG")
    line = spec.road_line
    step = float(r.get("waypointM", 10.0))
    n = max(1, round(line.length / step))
    pts = [line.interpolate(line.length * i / n).coords[0] for i in range(1, n + 1)]
    mid = spec.plateau.centroid
    pts.append((mid.x, mid.y))
    out, edges = [], []
    for i, (x, z) in enumerate(pts):
        a = pts[min(i + 1, len(pts) - 1)] if i + 1 < len(pts) else pts[i - 1]
        dx, dz = (a[0] - x, a[1] - z) if i + 1 < len(pts) else (x - a[0], z - a[1])
        ln = math.hypot(dx, dz) or 1.0
        name = f"{prefix}_{i:03d}" if i < len(pts) - 1 else f"{prefix}_PLATEAU"
        out.append(
            {
                "name": name,
                "pos": [round(x, 3), round(height(x, z), 3), round(z, 3)],
                "dir": [round(dx / ln, 4), 0.0, round(dz / ln, 4)],
            }
        )
        if i:
            edges.append((out[i - 1]["name"], name))
    return out, edges


def area_box(spec: Spec, margin: float = 10.0) -> Polygon:
    """Bounds of everything shaped here."""
    geoms = [spec.plateau, spec.road_line.buffer(spec.road_half)]
    vy = spec.vineyard()
    if vy is not None:
        geoms.append(vy)
    x0, z0, x1, z1 = unary_union(geoms).bounds
    return box(x0 - margin, z0 - margin, x1 + margin, z1 + margin)
