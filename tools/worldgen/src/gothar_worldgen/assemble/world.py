"""Assemble ``<site>.g7world`` from the terrain world and the building index.

Ownership rule (docs/design/leonberg-pipeline.md, W-G), so editor work survives new runs:
- The assembler owns exactly the vobs whose ids are listed in ``vob_ids.json`` (versioned).
  Everything else in the world file (editor vobs, their parents, other keys) is kept as it is.
- Owned building/cell/group vobs mirror the data and are rewritten on every run, except buildings
  whose override is ``locked``: their vob stays exactly as it is in the file.
- Start points are created once (if no start point of that name exists) and never rewritten.
- Owned vobs whose source disappeared are removed; their ids stay in ``vob_ids.json`` and are never
  used again. An owned group that still has editor children is kept.
- New ids come from max(nextVobId of the world, of ``vob_ids.json``, highest id + 1), so they never
  collide with ids the editor handed out (VobId contract, ADR 0005).
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gothar_worldgen.export.starts import DEFAULT_STARTS, StartPoint, add_start_points
from gothar_worldgen.export.terrain import ExportError, world_text
from gothar_worldgen.waynet.write import tidy

IDS_FORMAT = "gothar-vob-ids"
IDS_VERSION = 1
ROOT_NAME = "WORLDGEN_BUILDINGS"
CITYWALL_NAME = "WORLDGEN_CITYWALL"
HANDMADE_NAME = "WORLDGEN_HANDMADE"
USES_NAME = "WORLDGEN_USES"  # group of the mobs at the houses with a use (W7)
WATER_NAME = "WORLDGEN_WATER"
OUTDOOR_NAME = "WORLDGEN_GASSEN"  # props, trees, bushes and grass in the lanes and yards (W6)
STREETWORKS_NAME = "WORLDGEN_STRASSENBAU"  # steps, gutters, retaining walls (W6)
BURG_NAME = "WORLDGEN_BURG"  # the castle on the Engelberg, its banners and vines (W9-2)
GROUP_CELL_M = 64.0
IDENTITY = [0.0, 0.0, 0.0, 1.0]


class AssembleError(Exception):
    """Inconsistent input; the message is meant for the user."""


@dataclass
class VobIds:
    """Stable assignment key -> VobId; keys are never removed, ids never reused."""

    ids: dict[str, int]
    next_id: int

    @classmethod
    def load(cls, path: Path) -> VobIds:
        if not path.is_file():
            return cls({}, 1)
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("format") != IDS_FORMAT or doc.get("version") != IDS_VERSION:
            raise AssembleError(f"{path.name}: not a {IDS_FORMAT} v{IDS_VERSION} file")
        ids = {str(k): int(v) for k, v in doc.get("ids", {}).items()}
        if len(set(ids.values())) != len(ids):
            raise AssembleError(f"{path.name}: an id is assigned twice")
        return cls(ids, max(int(doc.get("nextVobId", 1)), max(ids.values(), default=0) + 1))

    def save(self, path: Path) -> None:
        doc = {"format": IDS_FORMAT, "version": IDS_VERSION, "nextVobId": self.next_id,
               "ids": dict(sorted(self.ids.items(), key=lambda kv: kv[1]))}  # fmt: skip
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8", newline="\n")
        tmp.replace(path)

    def get(self, key: str, floor: int) -> int:
        """Id of ``key``; a new one (>= ``floor``) if the key is new."""
        if key not in self.ids:
            self.next_id = max(self.next_id, floor)
            self.ids[key] = self.next_id
            self.next_id += 1
        return self.ids[key]

    @property
    def owned(self) -> set[int]:
        return set(self.ids.values())


def _tidy(v: float) -> float:
    """As the engine writes a number (float32, shortest text; waynet ``tidy``): an editor save of
    the world gives the same bytes (the double rounded to 5 decimals could differ in the last
    digit)."""
    return tidy(v)


def _vob(vid: int, kind: str, name: str, pos: list[float], parent: int | None = None,
         rot: list[float] | None = None, mesh: str | None = None,
         category: str | None = None) -> dict[str, Any]:  # fmt: skip
    """Vob in the key order of the engine writer."""
    v: dict[str, Any] = {"id": vid, "type": kind, "name": name}
    if parent is not None:
        v["parent"] = parent
    v["pos"] = [_tidy(x) for x in pos]
    v["rot"] = rot or IDENTITY
    if mesh is not None:
        v["mesh"] = mesh
        if category == "gameplay":  # deco is the default and not written (world.md)
            v["category"] = category
    return v


@dataclass
class AssembleResult:
    world: dict[str, Any]
    added: int = 0
    updated: int = 0
    removed: int = 0
    kept_locked: int = 0
    kept_editor: int = 0


def assemble(
    terrain_world: dict[str, Any],
    index: dict[str, Any],
    existing: dict[str, Any] | None,
    ids: VobIds,
    name: str,
    locked: frozenset[str] = frozenset(),
    ground: Any = None,  # noqa: ANN401  callable (x, z) -> y for start points
    citywall: dict[str, Any] | None = None,
    handmade: dict[str, Any] | None = None,
    water: dict[str, Any] | None = None,
    starts: tuple[StartPoint, ...] = DEFAULT_STARTS,
    mobs: Sequence[dict[str, Any]] = (),
    outdoor: Sequence[dict[str, Any]] = (),
    streetworks: dict[str, Any] | None = None,
    known_starts: frozenset[str] | None = None,
    burg: dict[str, Any] | None = None,
) -> AssembleResult:
    """``known_starts``: the start-point keys of vob_ids.json before this run (several passes
    of one run share ``ids``: a start point created in the first pass is no deleted one)."""
    if "terrain" not in terrain_world:
        raise AssembleError("the terrain world has no terrain block (run export-terrain)")
    doc: dict[str, Any] = (
        dict(existing)
        if existing
        else {"version": 1, "name": name, "nextVobId": 1, "staticMeshes": []}
    )
    if doc.get("version") != 1:
        raise AssembleError("existing world file is not version 1")
    doc["terrain"] = terrain_world["terrain"]
    old = {int(v["id"]): v for v in doc.get("vobs", [])}
    owned = ids.owned
    floor = max([int(doc.get("nextVobId", 1)), ids.next_id] + [i + 1 for i in old])
    result = AssembleResult(doc)

    fresh: dict[int, dict[str, Any]] = {}
    root = ids.get("group:root", floor)
    fresh[root] = _vob(root, "empty", ROOT_NAME, [0.0, 0.0, 0.0])
    for e in index.get("entries", []):
        x, _, z = e.get("pos", [0.0, 0.0, 0.0])
        cell = (math.floor(x / GROUP_CELL_M), math.floor(z / GROUP_CELL_M))
        gkey = f"group:cell_{cell[0]}_{cell[1]}"
        gid = ids.get(gkey, floor)
        if gid not in fresh:
            fresh[gid] = _vob(
                gid, "empty", f"CELL_{cell[0]}_{cell[1]}".replace("-", "M"), [0, 0, 0], root
            )
        key = f"{e['kind']}:{e['id']}"
        vid = ids.get(key, floor)
        if e.get("locked") or e["id"] in locked:
            if vid in old:
                fresh[vid] = old[vid]
                result.kept_locked += 1
                continue
            if "pos" not in e:  # locked, never assembled before, no data: nothing to place
                continue
        vob_name = (
            f"BLD_{e['id']}"
            if e["kind"] == "building"
            else f"CELLMESH_{e['id']}".upper().replace("-", "M")
        )
        fresh[vid] = _vob(vid, "mesh", vob_name, e["pos"], gid, mesh=e["mesh"])
        for name, path in sorted(e.get("interior", {}).get("meshes", {}).items()):
            # W7: the rooms of an enterable house as own mesh vobs (each its own lights)
            rid = ids.get(f"room:{e['id']}:{name}", floor)
            fresh[rid] = _vob(rid, "mesh", f"{vob_name}_RAUM_{name}", e["pos"], gid, mesh=path)
            step = e["interior"].get("footstep")
            if step and not name.startswith("OBEN"):  # a stone floor downstairs; else wood
                fresh[rid]["components"] = {"surface": {"footstep": step}}

    if citywall and citywall.get("entries"):
        # City wall (W6): gameplay category, never culled for size (orientation).
        group = ids.get("group:citywall", floor)
        fresh[group] = _vob(group, "empty", CITYWALL_NAME, [0.0, 0.0, 0.0])
        for e in citywall["entries"]:
            vid = ids.get(f"citywall:{e['id']}", floor)
            fresh[vid] = _vob(vid, "mesh", f"CITYWALL_{e['id']}".upper(), e["pos"], group,
                              mesh=e["mesh"], category="gameplay")  # fmt: skip

    if handmade and handmade.get("items"):
        # Individually modelled objects (castle): landmarks, gameplay category.
        group = ids.get("group:handmade", floor)
        fresh[group] = _vob(group, "empty", HANDMADE_NAME, [0.0, 0.0, 0.0])
        for item in handmade["items"]:
            vid = ids.get(f"handmade:{item['key']}", floor)
            name = f"HANDMADE_{item['key']}".upper()
            fresh[vid] = _vob(vid, "mesh", name, item["pos"], group, rot=item.get("rot"),
                              mesh=item["mesh"], category="gameplay")  # fmt: skip
            if item.get("components"):  # the castle's rooms: wooden floors (W7 D1b)
                fresh[vid]["components"] = item["components"]

    if water and water.get("entries"):
        # Rivers and lakes (water.json, carved beds): boxes whose top is the surface (world.md).
        group = ids.get("group:water", floor)
        fresh[group] = _vob(group, "empty", WATER_NAME, [0.0, 0.0, 0.0])
        for e in water["entries"]:
            vid = ids.get(f"water:{e['id']}", floor)
            v = _vob(vid, "water", e["name"], e["pos"], group, rot=e["rot"])
            water_c: dict[str, Any] = {"halfExtents": [_tidy(h) for h in e["halfExtents"]]}
            if e.get("kind"):  # river (flows along local +X) or pond (world.md)
                water_c["kind"] = e["kind"]
            v["components"] = {"water": water_c}
            fresh[vid] = v

    if mobs:
        # Mobs at the houses with a use (W7, uses.json): anvils, benches, chests.
        group = ids.get("group:uses", floor)
        fresh[group] = _vob(group, "empty", USES_NAME, [0.0, 0.0, 0.0])
        for m in mobs:  # mob, mesh (props), light or trigger specs
            vid = ids.get(m["key"], floor)
            v = _vob(vid, m.get("type", "mob"), m["name"], m["pos"], group, rot=m["rot"],
                     mesh=m.get("mesh"))  # fmt: skip
            components = m.get("components")
            if components is None and "definition" in m:
                components = {"mob": {"definition": m["definition"]}}
            if components:
                v["components"] = components
            fresh[vid] = v

    if streetworks and streetworks.get("entries"):
        # Steps, gutters, retaining walls (W6, streetworks_index.json): walls are gameplay.
        group = ids.get("group:streetworks", floor)
        fresh[group] = _vob(group, "empty", STREETWORKS_NAME, [0.0, 0.0, 0.0])
        for e in streetworks["entries"]:
            vid = ids.get(f"streetworks:{e['id']}", floor)
            fresh[vid] = _vob(vid, "mesh", f"STRASSE_{e['id']}".upper(), e["pos"], group,
                              mesh=e["mesh"], category=e.get("category"))  # fmt: skip

    if burg and burg.get("entries"):
        # The castle on the Engelberg (W9-2, burg_index.json): walls and buildings gameplay, the
        # portcullis a mover, banners and vines deco.
        group = ids.get("group:burg", floor)
        fresh[group] = _vob(group, "empty", BURG_NAME, [0.0, 0.0, 0.0])
        for e in burg["entries"]:
            vid = ids.get(f"burg:{e['id']}", floor)
            name = e.get("name") or f"BURG_{e['id']}".upper().replace("-", "M")
            fresh[vid] = _vob(vid, "mesh", name, e["pos"], group, rot=e.get("rot"),
                              mesh=e["mesh"], category=e.get("category"))  # fmt: skip
            if e.get("components"):
                fresh[vid]["components"] = e["components"]
        for m in burg.get("vobs", []):  # W9-3: mobs, props and lights in the rooms
            vid = ids.get(m["key"], floor)
            v = _vob(vid, m.get("type", "mob"), m["name"], m["pos"], group, rot=m["rot"],
                     mesh=m.get("mesh"), category=m.get("category"))  # fmt: skip
            if m.get("components"):
                v["components"] = m["components"]
            fresh[vid] = v

    if outdoor:
        # Lanes and yards (W6, outdoor.json): plain mesh vobs, deco (culled when small).
        group = ids.get("group:outdoor", floor)
        fresh[group] = _vob(group, "empty", OUTDOOR_NAME, [0.0, 0.0, 0.0])
        for m in outdoor:
            vid = ids.get(m["key"], floor)
            fresh[vid] = _vob(vid, "mesh", m["name"], m["pos"], group, rot=m["rot"], mesh=m["mesh"])

    # Owned groups that editor vobs still hang on survive even if empty of buildings.
    editor = {i: v for i, v in old.items() if i not in owned}
    for v in editor.values():
        p = v.get("parent")
        if p in old and p not in fresh and p in owned and old[p].get("type") == "empty":
            fresh[p] = old[p]
    vobs: dict[int, dict[str, Any]] = dict(editor)
    result.kept_editor = len(editor)
    for vid, v in fresh.items():
        if vid not in old:
            result.added += 1
        elif old[vid] != v:
            result.updated += 1
        vobs[vid] = v
    # Start points: owned by id, but only ever created, never rewritten.
    for vid, v in old.items():
        if vid in owned and v.get("type") == "start":
            vobs[vid] = v
    result.removed = sum(1 for vid in old if vid in owned and vid not in vobs)
    doc["vobs"] = [vobs[k] for k in sorted(vobs)]
    if ground is not None:
        result.added += add_start_points(
            doc,
            starts,
            ground,
            known=lambda k: k in (ids.ids if known_starts is None else known_starts),
            id_for=ids.get,
        )
    doc["nextVobId"] = max(
        [int(doc.get("nextVobId", 1)), ids.next_id] + [int(v["id"]) + 1 for v in doc["vobs"]]
    )
    ids.next_id = max(ids.next_id, doc["nextVobId"])
    # Key order of the engine writer.
    ordered = {
        k: doc[k] for k in ("version", "name", "nextVobId", "staticMeshes", "terrain") if k in doc
    }
    ordered.update({k: v for k, v in doc.items() if k not in ordered})
    result.world = ordered
    return result


def load_world(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise AssembleError(f"{path.name}: invalid JSON ({e})") from None


def write_world(path: Path, doc: dict[str, Any]) -> None:
    try:
        text = world_text(doc)
    except ExportError as e:  # pragma: no cover - world_text raises nothing today
        raise AssembleError(str(e)) from None
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)
