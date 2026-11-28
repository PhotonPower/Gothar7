from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from gothar_worldgen.export.splat import (
    ACKER,
    ALBEDO_SIZE,
    FELS,
    KIES,
    KOPFSTEIN,
    LAYERS,
    MATSCH,
    WALDBODEN,
    WIESE,
    SplatPaths,
    composite,
    encode_maps,
    grass_mask,
    layer_masks,
    placeholder_albedo,
    write_grass_mask,
    write_splat,
)
from gothar_worldgen.export.terrain import Grid, check_terrain_block, terrain_block

# 100 m x 60 m at 1 m, centred on the origin; core = the western half.
GRID = Grid(np.zeros((61, 101)), -50.0, -30.0, 1.0)
CORE = {"minX": -50.0, "minZ": -30.0, "maxX": 0.0, "maxZ": 30.0}


def px(x: float, z: float) -> tuple[int, int]:
    """(row, col) of the sample at local (x, z)."""
    return round(z - GRID.first_z), round(x - GRID.first_x)


@pytest.fixture(scope="module")
def weights() -> np.ndarray:
    streets = [
        {"highway": "residential", "widthM": 4.0, "points": [[-45, -20], [-5, -20]]},  # core
        {"highway": "track", "widthM": 3.0, "points": [[5, -20], [45, -20]]},  # outside
        {"highway": "motorway", "widthM": 20.0, "points": [[-50, 25], [50, 25]]},  # skipped
    ]
    squares = [{"polygon": [[-40, 0], [-30, 0], [-30, 10], [-40, 10]]}]
    buildings = [{"footprint": [[-20, 0], [-10, 0], [-10, -8], [-20, -8]]}]
    features = [
        {
            "kind": "forest",
            "geometry": "polygon",
            "polygon": [[10, 0], [30, 0], [30, 15], [10, 15]],
        },
        {
            "kind": "farmland",
            "geometry": "polygon",
            "polygon": [[32, 0], [42, 0], [42, 15], [32, 15]],
        },
        {"kind": "tree", "geometry": "point", "position": [5, 10]},
        {"kind": "stream", "geometry": "line", "points": [[-50, -10], [-30, -10]]},
    ]
    heights = np.zeros((61, 101))
    heights[:, 95:] = np.arange(6) * 2.0  # 63° slope at the eastern edge (x 45..50)
    grid = Grid(heights, GRID.first_x, GRID.first_z, GRID.cell)
    masks = layer_masks(grid, buildings, streets, squares, features, CORE)
    return composite(masks, heights.shape)


def dominant(w: np.ndarray, x: float, z: float) -> int:
    r, c = px(x, z)
    return int(np.argmax(w[:, r, c]))


@pytest.mark.parametrize(
    ("x", "z", "layer"),
    [
        (-25, -20, KOPFSTEIN),  # street in the old town
        (25, -20, KIES),  # track outside
        (-35, 5, KOPFSTEIN),  # square in the old town
        (-15, -4, MATSCH),  # under a building
        (-15, 1, MATSCH),  # building margin
        (20, 8, WALDBODEN),
        (5, 10, WALDBODEN),  # single tree
        (37, 8, ACKER),
        (-40, -10, MATSCH),  # stream bank
        (48, 0, FELS),
        (0, 25, WIESE),  # the motorway leaves no trace
        (-45, 20, WIESE),
    ],
)
def test_layers_land_where_expected(weights: np.ndarray, x: float, z: float, layer: int):
    assert dominant(weights, x, z) == layer


def test_weights_sum_to_one_and_blend(weights: np.ndarray):
    np.testing.assert_allclose(weights.sum(axis=0), 1.0, atol=1e-5)
    assert weights.min() >= 0
    r, c = px(-25, -18)  # street edge: blended, not hard
    assert 0.05 < weights[KOPFSTEIN, r, c] < 0.95


def test_encode_maps_channel_layout(weights: np.ndarray):
    maps = encode_maps(weights)
    assert len(maps) == 2 and maps[0].shape == (61, 101, 4)
    r, c = px(48, 0)
    assert maps[1][r, c, FELS - 4] > 200  # layer 6 = map 1, channel 2
    assert (maps[1][..., 3] == 0).all()  # unused 8th channel
    total = sum(m.astype(int).sum(axis=-1) for m in maps)
    assert np.abs(total - 255).max() <= len(LAYERS) // 2 + 1  # rounding only


def test_write_splat(tmp_path: Path, weights: np.ndarray):
    paths = SplatPaths(
        tmp_path / "gen", "worlds/x/generated", tmp_path / "layers", "worlds/x/layers", "x"
    )
    block = write_splat(weights, paths)
    assert block["maps"] == ["worlds/x/generated/x_splat0.png", "worlds/x/generated/x_splat1.png"]
    assert [layer["name"] for layer in block["layers"]][:2] == ["Wiese", "Kopfstein"]
    data = (tmp_path / "gen" / "x_splat0.png").read_bytes()
    assert b"gAMA" not in data and b"iCCP" not in data and b"sRGB" not in data  # linear data
    with Image.open(tmp_path / "gen" / "x_splat0.png") as img:
        assert (img.mode, img.size) == ("RGBA", (101, 61))  # pixel = sample
    sizes = set()
    for layer in LAYERS:
        with Image.open(tmp_path / "layers" / f"{layer.key}.png") as img:
            sizes.add(img.size)
    assert sizes == {(ALBEDO_SIZE, ALBEDO_SIZE)}  # engine: all albedos equally sized
    full = {**terrain_block(GRID, "worlds/x/generated/x.r16", -1.0, 1.0), "splat": block}
    assert check_terrain_block(full) == []
    # Deterministic: a second run writes identical files.
    before = {p.name: p.read_bytes() for p in (tmp_path / "layers").iterdir()}
    write_splat(weights, paths)
    assert before == {p.name: p.read_bytes() for p in (tmp_path / "layers").iterdir()}


def test_placeholder_albedos_are_small_and_tileable():
    for layer in LAYERS:
        img = placeholder_albedo(layer)
        assert img.shape == (ALBEDO_SIZE, ALBEDO_SIZE, 3)
        # Tileable: the jump across the wrap is not larger than inside the texture.
        inner = np.abs(np.diff(img.astype(int), axis=1)).mean()
        wrap = np.abs(img[:, 0].astype(int) - img[:, -1].astype(int)).mean()
        assert wrap <= 3 * inner + 2


@pytest.mark.parametrize(
    ("splat", "problem"),
    [
        ({"maps": [], "layers": []}, "1 to 8"),
        ({"maps": ["a.png"], "layers": [{"name": "a"}]}, "name and albedo"),
        ({"maps": ["a.png"], "layers": [{"name": "a", "albedo": "a.png", "tile": 0}]}, "tile"),
        (
            {"maps": ["a.png"], "layers": [{"name": str(i), "albedo": "a.png"} for i in range(5)]},
            "ceil",
        ),
        ("x", "object"),
    ],
)
def test_check_splat_block(splat, problem):
    block = {**terrain_block(GRID, "a.r16", -1.0, 1.0), "splat": splat}
    assert any(problem in p for p in check_terrain_block(block))


def test_formal_garden_gravel_paths_lawn_beds_and_no_field():
    garden = {"gravel": [[[0, -20], [40, -20], [40, 0], [0, 0]]],
              "lawn": [[[4, -16], [18, -16], [18, -4], [4, -4]]]}  # fmt: skip
    field = {
        "kind": "garden",
        "geometry": "polygon",
        "polygon": [[-5, -25], [45, -25], [45, 5], [-5, 5]],
    }
    masks = layer_masks(GRID, [], [], [], [field], CORE, [garden])
    w = composite(masks, (GRID.height, GRID.width))
    path, bed = px(30, -10), px(11, -10)
    assert w[KIES][path] > 0.9 and w[WIESE][bed] > 0.9
    assert w[ACKER].max() < 1e-6  # the garden feature holding the parterre is lawn, not a field
    plain = layer_masks(GRID, [], [], [], [field], CORE)
    assert plain[ACKER][px(11, -10)] > 0.9  # without the parterre it stays a field


def test_steep_banks_beside_streets_are_earth_not_cobbles():
    # a street in the old town running over a 45 degree bank (x 0..10) and on flat ground
    heights = np.zeros((61, 101))
    heights[:, 50:61] = np.arange(11) * 1.0
    heights[:, 61:] = 10.0
    grid = Grid(heights, GRID.first_x, GRID.first_z, GRID.cell)
    street = {"highway": "residential", "widthM": 6.0, "points": [[-40, 0], [40, 0]]}
    core = {"minX": -50.0, "minZ": -30.0, "maxX": 50.0, "maxZ": 30.0}
    w = composite(layer_masks(grid, [], [street], [], [], core), heights.shape)
    assert dominant(w, -20, 0) == KOPFSTEIN and dominant(w, 30, 0) == KOPFSTEIN
    assert dominant(w, 5, 0) == MATSCH


def test_rural_ways_field_mud_country_gravel() -> None:
    """W6 (geo/rural.py): field ways are mud and country roads gravel, also in the core."""
    streets = [
        {"highway": "track", "rural": "feldweg", "widthM": 2.5, "points": [[-45, -20], [-5, -20]]},
        {
            "highway": "track",
            "rural": "landstrasse",
            "widthM": 4.5,
            "points": [[-45, 10], [-5, 10]],
        },
    ]
    w = composite(layer_masks(GRID, [], streets, [], [], CORE), GRID.heights.shape)
    assert dominant(w, -25, -20) == MATSCH
    assert dominant(w, -25, 10) == KIES


def test_grass_mask_from_land_use_ways_and_buildings(tmp_path: Path) -> None:
    """M17 G2 (world.md "Grasmaske"): meadow full, edges of ways half, buildings/streets none."""
    streets = [
        {"highway": "residential", "widthM": 4.0, "points": [[-45, -20], [45, -20]]},
        {"highway": "track", "rural": "feldweg", "widthM": 2.5, "points": [[-45, 20], [45, 20]]},
        {"highway": "motorway", "widthM": 20.0, "points": [[-50, 28], [50, 28]]},  # skipped
    ]
    buildings = [{"footprint": [[-20, 0], [-10, 0], [-10, -8], [-20, -8]]}]
    features = [
        {"kind": "residential", "geometry": "polygon",
         "polygon": [[0, -10], [40, -10], [40, 12], [0, 12]]},
        {"kind": "garden", "geometry": "polygon",
         "polygon": [[20, -5], [35, -5], [35, 8], [20, 8]]},
        {"type": "wall", "kind": "wall", "geometry": "line", "points": [[-45, 8], [-25, 8]],
         "tags": {"width": "0.8 m"}},
    ]  # fmt: skip
    m = grass_mask(GRID, buildings, streets, [], features)
    assert m.shape == (GRID.height, GRID.width) and m.dtype == np.float32
    assert m[px(-35, 0)] > 0.95  # open land
    assert m[px(-15, -4)] < 0.05  # building
    assert m[px(-30, -20)] < 0.15  # street (blurred like the splat; no meadow there anyway)
    assert 0.3 < m[px(-30, -17)] < 0.6  # a metre beyond the edge: half
    assert m[px(-35, 8)] < 0.5  # wall and its foot (the engine keeps grass off walls, too)
    assert 0.4 < m[px(5, 0)] < 0.6  # built-up land use
    assert m[px(28, 1)] > 0.95  # a garden in it
    assert 0.2 < m[px(-30, 20)] < 0.6  # field way: grass between the ruts
    assert m[px(0, 28)] > 0.95  # the motorway leaves no trace
    write_grass_mask(m, tmp_path / "g.png")
    data = (tmp_path / "g.png").read_bytes()
    assert b"gAMA" not in data and b"sRGB" not in data
    with Image.open(tmp_path / "g.png") as img:
        assert (img.mode, img.size) == ("L", (101, 61))


def test_grass_mask_formal_garden_gravel_none_lawn_full() -> None:
    garden = {"gravel": [[[0, -20], [40, -20], [40, 0], [0, 0]]],
              "lawn": [[[4, -16], [18, -16], [18, -4], [4, -4]]]}  # fmt: skip
    m = grass_mask(GRID, [], [], [], [], [garden])
    assert m[px(30, -10)] < 0.05 and m[px(11, -10)] > 0.95


def test_grass_mask_built_up_land_only_inside_the_town() -> None:
    from shapely.geometry import box

    housing = {"kind": "residential", "geometry": "polygon",
               "polygon": [[-40, -10], [40, -10], [40, 10], [-40, 10]]}  # fmt: skip
    m = grass_mask(GRID, [], [], [], [housing], town=box(-50, -30, 0, 30))
    assert 0.4 < m[px(-20, 0)] < 0.6  # inside the wall: yards
    assert m[px(20, 0)] > 0.95  # outside: the hamlets left meadow


def test_clearing_in_a_forest_is_meadow():
    forest = {"kind": "forest", "geometry": "polygon",
              "polygon": [[-45, -25], [45, -25], [45, 25], [-45, 25]]}  # fmt: skip
    clearing = [[10, -10], [30, -10], [30, 10], [10, 10]]
    w = composite(layer_masks(GRID, [], [], [], [forest], CORE, (), [clearing]), GRID.heights.shape)
    assert w[WIESE][px(20, 0)] > 0.9 and w[WALDBODEN][px(-20, 0)] > 0.9
