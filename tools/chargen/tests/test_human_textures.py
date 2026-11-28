from __future__ import annotations

import copy
import os
import struct
import zlib
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import REPO_ROOT
from gothar_chargen.gltf import Gltf
from gothar_chargen.human import HumanError, load_human, parse_human
from gothar_chargen.images import ImageError, image_info, is_power_of_two
from gothar_chargen.mapping import load_mapping
from gothar_chargen.postprocess import apply_alpha_mask, externalize_images, material_role
from gothar_chargen.skeleton import load_rig
from gothar_chargen.validate import Tolerances, validate_gltf

CHARACTERS = REPO_ROOT / "assets/source/characters"
FARMER = CHARACTERS / "figures/farmer.glb"


def png(width: int, height: int, alpha: bool = True) -> bytes:
    """Minimal valid PNG (one colour)."""
    color_type, channels = (6, 4) if alpha else (2, 3)
    raw = b"".join(b"\0" + b"\x80" * (width * channels) for _ in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def jpeg_header(width: int, height: int) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0\x01\x01\0\0\x01\0\x01\0\0"
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


# --- recipe --------------------------------------------------------------------------------------

RECIPE = {
    "version": 1,
    "triangles": 12000,
    "macro": {"gender": 1.0, "age": 0.7, "race": {"caucasian": 2.0, "african": 2.0}},
    "assets": {
        "skin": "skins/a/a.mhmat",
        "eyes": "eyes/low-poly/low-poly.mhclo",
        "hair": "hair/h/h.mhclo",
        "clothes": ["clothes/shirt/shirt.mhclo"],
    },
    "tint": {"shirt": "#ffeedd", "skin": "#cc9988"},
}


def test_parse_recipe():
    h = parse_human(RECIPE, "npc_01")
    assert h.race == {"african": 0.5, "asian": 0.0, "caucasian": 0.5}
    assert [t for t, _ in h.assets()] == ["Eyes", "Clothes", "Hair"]
    assert h.triangles == 12000


def test_committed_recipes():
    recipes = sorted((CHARACTERS / "humans").glob("*.human.toml"))
    assert recipes
    for r in recipes:
        h = load_human(r)
        if h.hair_kit:  # hair kits: one part per style and beard, named after the recipe
            for asset in [*h.hairs, *h.beards]:
                piece = h.part_name(Path(asset).stem)
                assert (CHARACTERS / "parts" / h.name / f"{piece}.glb").is_file(), piece
            continue
        for part in h.parts:  # base bodies export only "body", heads "head" and "hair"
            if part == "cloth":  # clothing kits: one part per garment, named or derived
                pieces = [h.part_name(Path(g).stem) for g in h.clothes]
                pieces += [d.name for d in h.derive]
                for piece in pieces:
                    assert (CHARACTERS / "parts" / h.name / f"{piece}.glb").is_file(), piece
                continue
            assert (CHARACTERS / "parts" / h.name / f"{part}.glb").is_file(), (h.name, part)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"version": 2}, "version"),
        ({"x": 1}, "unknown keys"),
        ({"macro": {"strength": 0.5}}, "unknown macro"),
        ({"macro": {"age": 1.5}}, "between 0 and 1"),
        ({"macro": {"race": {"elf": 1.0}}}, "race"),
        ({"macro": {"race": {"asian": 0.0}}}, "all be 0"),
        ({"assets": None}, "missing \\[assets\\]"),
        ({"assets": {"skin": "s/s.mhmat"}}, "at least"),
        ({"assets": {"skin": "s/s.png", "eyes": "e/e.mhclo"}}, ".mhmat"),
        ({"assets": {"skin": "../s.mhmat", "eyes": "e/e.mhclo"}}, "relative"),
        (
            {"assets": {"skin": "s/s.mhmat", "eyes": "e/e.mhclo", "cape": "c.mhclo"}},
            "unknown assets",
        ),
        ({"assets": {"skin": "s/s.mhmat", "eyes": "e/e.mhclo", "clothes": "c.mhclo"}}, "list"),
        ({"tint": {"shirt": "beige"}}, "#rrggbb"),
        ({"tint": {"cape": "#ffffff"}}, "not in this recipe"),
        ({"triangles": 50000}, "triangles"),
        ({"parts": ["body", "legs"]}, "parts"),
        ({"parts": []}, "parts"),
        ({"shape": {"nose hump": 0.5}}, "bad MPFB target"),
        ({"shape": {"nose-hump-incr": 1.5}}, "shape"),
    ],
)
def test_invalid_recipes(change, message):
    with pytest.raises(HumanError, match=message):
        parse_human({**RECIPE, **change}, "npc")


def test_parts_shape_and_beard():
    data = {
        **RECIPE,
        "parts": ["hair", "head"],
        "shape": {"nose-hump-incr": 0.6},
        "assets": {**RECIPE["assets"], "beard": "clothes/b/b.mhclo"},
    }
    h = parse_human(data, "head_x")
    assert h.parts == ("head", "hair")  # canonical order
    assert h.shape == {"nose-hump-incr": 0.6}
    assert ("Beard", "clothes/b/b.mhclo") in h.assets()
    assert parse_human(RECIPE, "x").parts == ("body", "head", "hair")


def test_clothing_kit_recipe(tmp_path):
    from gothar_chargen.human import HumanError, load_human

    body = """version = 1
parts = ["body"]
[macro]
gender = 1.0
weight = 0.2
[assets]
skin = "s/s.mhmat"
eyes = "e/e.mhclo"
"""
    kit_text = """version = 1
fit_to = "body_x"
parts = ["cloth"]
[assets]
clothes = ["clothes/a/a.mhclo"]
"""
    (tmp_path / "body_x.human.toml").write_text(body, encoding="utf-8")
    kit = tmp_path / "cloth_x.human.toml"
    kit.write_text(kit_text, encoding="utf-8")
    h = load_human(kit)
    assert h.fit_to == "body_x" and h.parts == ("cloth",)
    assert h.macro["weight"] == 0.2 and h.skin == "s/s.mhmat"  # inherited from the body
    kit.write_text(kit_text.replace("[assets]", "[macro]\nage = 0.5\n[assets]"), encoding="utf-8")
    with pytest.raises(HumanError, match="from its base"):
        load_human(kit)
    with pytest.raises(HumanError, match="not together"):
        parse_human({**RECIPE, "parts": ["body", "cloth"]}, "x")
    with pytest.raises(HumanError, match="fit_to"):
        parse_human({**RECIPE, "fit_to": "body_y"}, "x")


def test_recipe_name_and_suffix(tmp_path):
    with pytest.raises(HumanError, match="lower_snake_case"):
        parse_human(RECIPE, "Npc 1")
    with pytest.raises(HumanError, match=".human.toml"):
        load_human(tmp_path / "x.toml")


def test_mpfb_mapping_covers_body():
    m = load_mapping("mpfb_game_engine")
    rig = load_rig()
    body = {b.name for b in rig.bones if not b.socket}
    mpfb = ["Root", "neck_01"] + sorted(body - {"root", "neck"})
    assert set(m.resolve(mpfb, set(rig.names)).values()) == body


# --- images --------------------------------------------------------------------------------------


def test_image_info():
    info = image_info(png(64, 32))
    assert (info.format, info.width, info.height, info.alpha) == ("png", 64, 32, True)
    assert image_info(png(8, 8, alpha=False)).alpha is False
    info = image_info(jpeg_header(1024, 512))
    assert (info.format, info.width, info.height, info.alpha) == ("jpeg", 1024, 512, False)
    for bad in (b"GIF89a", b"\x89PNG\r\n\x1a\n\0\0\0\0XXXX", b"\xff\xd8\x00"):
        with pytest.raises(ImageError):
            image_info(bad)
    assert is_power_of_two(1024) and not is_power_of_two(1000) and not is_power_of_two(0)


def test_material_roles():
    assert material_role("skin") == "skin"
    assert material_role("hair.001") == "hair"
    assert material_role("eyelashes") == "eyelashes"
    assert material_role("cloth_toigo_wool_pants") == "cloth"
    assert material_role("mannequin") == "cloth"
    assert material_role("fur") == "fur"


# --- texture post-processing and rules -----------------------------------------------------------


@pytest.fixture
def farmer(tmp_path) -> Gltf:
    """The farmer figure in a temp folder whose textures/ mirrors the committed files."""
    g = Gltf.load(FARMER)
    target = tmp_path / "figures" / "farmer.glb"
    target.parent.mkdir()
    for image in g.doc["images"]:
        src = (FARMER.parent / image["uri"]).resolve()
        rel = Path(image["uri"])
        dst = (target.parent / rel).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src.read_bytes())
    return Gltf(doc=copy.deepcopy(g.doc), bin=g.bin, path=target)


def codes(report, level="error"):
    return {i.code for i in report.issues if i.level == level}


def test_farmer_textures_pass(rig):
    report = validate_gltf(Gltf.load(FARMER), rig, None, path=FARMER)
    assert report.ok(strict=True), report.issues
    assert report.stats["textures"] >= 6
    roles = {material_role(m["name"]): m for m in Gltf.load(FARMER).doc["materials"]}
    assert roles["hair"]["alphaMode"] == "MASK"


def _image_of(g: Gltf, role: str) -> dict:
    mat = next(m for m in g.doc["materials"] if material_role(m["name"]) == role)
    tex = g.doc["textures"][mat["pbrMetallicRoughness"]["baseColorTexture"]["index"]]
    return g.doc["images"][tex["source"]]


def test_texture_rules(farmer, rig, tmp_path):
    hair = next(m for m in farmer.doc["materials"] if material_role(m["name"]) == "hair")
    hair["alphaMode"] = "BLEND"
    assert "tex.alpha_mode" in codes(validate_gltf(farmer, rig, None, path=farmer.path))
    hair["alphaMode"] = "MASK"

    odd = tmp_path / "odd.png"
    odd.write_bytes(png(100, 64))
    _image_of(farmer, "skin")["uri"] = os.path.relpath(odd, farmer.path.parent).replace("\\", "/")
    assert "tex.pow2" in codes(validate_gltf(farmer, rig, None, path=farmer.path))

    _image_of(farmer, "skin")["uri"] = "../textures/nope.jpg"
    assert "tex.missing" in codes(validate_gltf(farmer, rig, None, path=farmer.path))

    jpg = tmp_path / "hair.jpg"
    jpg.write_bytes(jpeg_header(512, 512))
    _image_of(farmer, "hair")["uri"] = os.path.relpath(jpg, farmer.path.parent).replace("\\", "/")
    assert "tex.alpha" in codes(validate_gltf(farmer, rig, None, path=farmer.path))


def test_texture_size_limit(farmer, rig):
    small = replace(Tolerances(), texture_max=(("skin", 256), ("cloth", 1024)))
    assert "tex.size" in codes(validate_gltf(farmer, rig, None, small, path=farmer.path))


def test_externalize_and_mask(tmp_path):
    g = Gltf(
        doc={
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": 0}],
            "bufferViews": [],
            "accessors": [],
            "materials": [{"name": "hair"}, {"name": "cloth_x"}],
            "images": [],
        }
    )
    data = png(16, 16)
    g.bin = data
    g.doc["buffers"][0]["byteLength"] = len(data)
    g.doc["bufferViews"].append({"buffer": 0, "byteOffset": 0, "byteLength": len(data)})
    g.doc["images"].append({"name": "hair__test_hair", "bufferView": 0, "mimeType": "image/png"})
    glb = tmp_path / "parts" / "x" / "hair.glb"
    textures = tmp_path / "textures"
    written = externalize_images(g, glb, textures)
    assert written == [textures / "hair" / "test_hair.png"]
    assert g.doc["images"][0] == {
        "name": "hair__test_hair",
        "uri": "../../textures/hair/test_hair.png",
    }
    assert g.bin == b"" and g.doc["bufferViews"] == []
    assert apply_alpha_mask(g) == 1
    assert g.doc["materials"][0]["alphaMode"] == "MASK"
    assert "alphaMode" not in g.doc["materials"][1]
    # an existing file is kept (shared texture), nothing written again
    g2 = Gltf(doc=copy.deepcopy(g.doc))
    g2.doc["images"][0] = {"name": "hair/test_hair", "bufferView": 0, "mimeType": "image/png"}
    g2.doc["bufferViews"] = [{"buffer": 0, "byteOffset": 0, "byteLength": len(data)}]
    g2.bin = data
    assert externalize_images(g2, glb, textures) == []


def test_reimported_image_reuses_shared_file(tmp_path):
    textures = tmp_path / "textures"
    (textures / "skin").mkdir(parents=True)
    data = png(8, 8, alpha=False)
    (textures / "skin" / "face_skin.png").write_bytes(data)
    g = Gltf(
        doc={
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": len(data)}],
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(data)}],
            "images": [{"name": "face_skin.png", "bufferView": 0, "mimeType": "image/png"}],
        },
        bin=data,
    )
    glb = tmp_path / "figures" / "x.glb"
    assert externalize_images(g, glb, textures) == []
    assert g.doc["images"][0]["uri"] == "../textures/skin/face_skin.png"
    assert not (textures / "misc").exists()


# --- armour kits (F3g) ---------------------------------------------------------------------------

KIT = {
    "version": 1,
    "parts": ["cloth"],
    "triangles": 8000,
    "neutral": False,
    "macro": {"gender": 1.0},
    "assets": {
        "skin": "skins/a/a.mhmat",
        "eyes": "eyes/e/e.mhclo",
        "clothes": ["clothes/src_tunic/src_tunic.mhclo"],
    },
    "names": {"src_tunic": "mail_tunic"},
    "budget": {"mail_tunic": 3000, "vest": 1500},
    "derive": {
        "vest": {
            "from": "clothes/shirt/shirt.mhclo",
            "cut": ["upperarm", "lowerarm"],
            "offset": 0.008,
            "texture": "gothar/ambientcg/L/L_Color.jpg",
            "normal": "gothar/ambientcg/L/L_NormalGL.jpg",
            "uv_scale": 2.0,
        }
    },
}


def test_armour_kit_recipe():
    h = parse_human(KIT, "armor_x")
    assert not h.neutral
    assert h.part_name("src_tunic") == "mail_tunic"
    assert h.part_name("other") == "other"
    assert h.budget == {"mail_tunic": 3000, "vest": 1500}
    (d,) = h.derive
    assert (d.name, d.source, d.cut, d.offset, d.uv_scale) == (
        "vest",
        "clothes/shirt/shirt.mhclo",
        ("upperarm", "lowerarm"),
        0.008,
        2.0,
    )
    assert d.normal == "gothar/ambientcg/L/L_NormalGL.jpg"
    assert parse_human(
        {**KIT, "assets": {**KIT["assets"], "clothes": []}, "names": {}, "budget": {}}, "a"
    ).derive
    assert parse_human(RECIPE, "npc").neutral  # default: neutral kit textures


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"parts": ["body"]}, "only for garment kits"),
        ({"neutral": "no"}, "true or false"),
        ({"names": {"src_tunic": "Mail Tunic"}}, "lower_snake_case"),
        ({"names": {"cape": "cape"}}, "not in this recipe"),
        ({"names": {"src_tunic": "vest"}}, "unique"),
        ({"budget": {"mail_tunic": 50}}, "budget"),
        ({"budget": {"cape": 1000}}, "unknown pieces"),
        ({"derive": {"vest": {"texture": "t.jpg"}}}, "needs 'from'"),
        ({"derive": {"Vest": {"from": "c/s.mhclo", "texture": "t.jpg"}}}, "lower_snake_case"),
        ({"derive": {"vest": {"from": "c/s.mhclo", "texture": "t.tga"}}}, ".jpg or .png"),
        ({"derive": {"vest": {"from": "c/s.mhclo", "texture": "t.jpg", "offset": 0.1}}}, "offset"),
        (
            {"derive": {"vest": {"from": "c/s.mhclo", "texture": "t.jpg", "uv_scale": 0}}},
            "uv_scale",
        ),
        ({"derive": {"vest": {"from": "c/s.mhclo", "texture": "t.jpg", "cut": "arm"}}}, "cut"),
        ({"derive": {"vest": {"from": "c/s.mhclo", "texture": "t.jpg", "x": 1}}}, "unknown keys"),
        ({"derive": {"vest": {"from": "../s.mhclo", "texture": "t.jpg"}}}, "relative"),
    ],
)
def test_invalid_armour_kits(change, message):
    data = {**KIT, **change}
    if "derive" in change and "budget" not in change:
        data["budget"] = {"mail_tunic": 3000}
    with pytest.raises(HumanError, match=message):
        parse_human(data, "armor_x")


def test_armour_parts_keep_colour_textures():
    """Armour kits keep their own colour textures (owner decision), kits stay neutral grey;
    derived pieces share their texture by its source (ambientCG id)."""
    from gothar_chargen.images import image_info

    textures = CHARACTERS / "textures" / "cloth"
    for kit, name, texture in (
        ("armor_m_average", "mail_tunic", "mail_tunic"),
        ("armor_m_average", "wrapped_boots", "wrapped_boots"),
        ("armor_m_average", "leather_vest", "leather033a"),
        ("headgear_m_average", "iron_cap", "metal021"),
        ("headgear_f_thin", "nasal_helmet", "metal021"),
    ):
        g = Gltf.load(CHARACTERS / "parts" / kit / f"{name}.glb")
        uris = [i["uri"] for i in g.doc["images"]]
        assert any(u.endswith(f"cloth/{texture}.jpg") for u in uris), uris
        assert image_info((textures / f"{texture}.jpg").read_bytes()).width <= 512
    g = Gltf.load(CHARACTERS / "parts/armor_m_average/leather_vest.glb")
    assert any("leather033a_normal" in i["uri"] for i in g.doc["images"])


def test_headgear_kit_recipe():
    data = {
        **KIT,
        "assets": {**KIT["assets"], "clothes": []},
        "names": {},
        "budget": {},
        "hides": {"cap": ["hair"]},
        "retouch": {"cap": [[0.1, 0.1, 0.2, 0.2, 0.5, 0.0]]},
        "derive": {
            "cap": {
                "from": "basemesh",
                "group": "body",
                "dome": True,
                "depth": 0.12,
                "tilt": 30,
                "nasal": [0.02, 0.07],
                "offset": -0.004,
                "texture": "gothar/ambientcg/M/M_Color.jpg",
            }
        },
    }
    h = parse_human(data, "headgear_x")
    (d,) = h.derive
    assert (d.source, d.group, d.dome, d.depth, d.tilt, d.nasal) == (
        "basemesh",
        "body",
        True,
        0.12,
        30.0,
        (0.02, 0.07),
    )
    assert h.hides == {"cap": ("hair",)}
    assert h.retouch == {"cap": ((0.1, 0.1, 0.2, 0.2, 0.5, 0.0),)}


CAP = {"from": "basemesh", "group": "body", "dome": True, "depth": 0.12}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"hides": {"cap": ["cloth_x"]}}, "hides"),
        ({"hides": {"other": ["hair"]}}, "unknown pieces"),
        ({"retouch": {"cap": [[0.5, 0.1, 0.4, 0.2, 0.0, 0.0]]}}, "retouch"),
        ({"retouch": {"cap": [[0.1, 0.1, 0.6, 0.2, 0.5, 0.0]]}}, "retouch"),
        ({"retouch": {"other": [[0.1, 0.1, 0.2, 0.2, 0.0, 0.0]]}}, "unknown pieces"),
        ({"derive": {"cap": {**CAP, "group": None}}}, "vertex group"),
        ({"derive": {"cap": {"from": "c/s.mhclo", "group": "body"}}}, "vertex group"),
        ({"derive": {"cap": {"from": "c/s.mhclo", "dome": True}}}, "dome"),
        ({"derive": {"cap": {**CAP, "tilt": 60}}}, "tilt"),
        ({"derive": {"cap": {"from": "c/s.mhclo", "tilt": 10}}}, "tilt"),
        ({"derive": {"cap": {**CAP, "nasal": [0.02]}}}, "nasal"),
        ({"derive": {"cap": {"from": "c/s.mhclo", "nasal": [0.02, 0.07]}}}, "nasal"),
        ({"derive": {"cap": {**CAP, "depth": 1.0}}}, "depth"),
        ({"derive": {"cap": {**CAP, "offset": -0.05}}}, "offset"),
    ],
)
def test_invalid_headgear_kits(change, message):
    data = {
        **KIT,
        "assets": {**KIT["assets"], "clothes": []},
        "names": {},
        "budget": {},
        "derive": {"cap": CAP},
        **change,
    }
    if "derive" in change:
        data["derive"] = {
            k: {kk: vv for kk, vv in v.items() if vv is not None}
            for k, v in change["derive"].items()
        }
    with pytest.raises(HumanError, match=message):
        parse_human(data, "headgear_x")


def test_heavy_armour_derive_keys():
    data = {
        **KIT,
        "assets": {**KIT["assets"], "clothes": []},
        "names": {},
        "budget": {},
        "derive": {
            "plate": {
                "from": "clothes/t/t.mhclo",
                "keep": ["clavicle", "upperarm"],
                "near": ["upperarm_l", "upperarm_r"],
                "radius": 0.13,
                "smooth": 10,
                "bones": ["clavicle", "upperarm"],
            },
            "kettle": {
                "from": "basemesh",
                "group": "body",
                "dome": True,
                "depth": 0.16,
                "brim": 0.045,
            },
        },
    }
    h = parse_human(data, "armor_x")
    plate, kettle = sorted(h.derive, key=lambda d: d.name != "plate")
    assert plate.keep == ("clavicle", "upperarm") and plate.near == ("upperarm_l", "upperarm_r")
    assert (plate.radius, plate.smooth, plate.bones) == (0.13, 10, ("clavicle", "upperarm"))
    assert kettle.brim == 0.045 and kettle.smooth == 0 and kettle.keep == ()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"keep": "spine"}, "keep must be a list"),
        ({"near": [1]}, "near must be a list"),
        ({"radius": 2.0}, "radius"),
        ({"smooth": 99}, "smooth"),
        ({"brim": 0.5}, "brim"),
        ({"bones": [""]}, "bones must be a list"),
        ({"bulge": 0.5}, "bulge"),
        ({"rim": -0.01}, "rim"),
        ({"flatten": 1.5}, "flatten"),
    ],
)
def test_invalid_heavy_armour_keys(change, message):
    data = {
        **KIT,
        "assets": {**KIT["assets"], "clothes": []},
        "names": {},
        "budget": {},
        "derive": {"plate": {"from": "clothes/t/t.mhclo", **change}},
    }
    with pytest.raises(HumanError, match=message):
        parse_human(data, "armor_x")


def test_hair_kit_recipe(tmp_path):
    """Hair kits (F3v): styles and beards fitted to a head recipe, each its own part."""
    from gothar_chargen.human import HumanError, load_human

    head = """version = 1
parts = ["head", "hair"]
[macro]
gender = 1.0
age = 0.6
[assets]
skin = "s/s.mhmat"
eyes = "e/e.mhclo"
hair = "hair/h/h.mhclo"
"""
    kit_text = """version = 1
fit_to = "head_x"
parts = ["hair", "beard"]
triangles = 1500
[assets]
hairs = ["hair/long/long.mhclo", "hair/short/short.mhclo"]
beards = ["clothes/viking/viking.mhclo"]
[names]
long = "hair_long"
viking = "beard_viking"
[budget]
hair_long = 1800
"""
    (tmp_path / "head_x.human.toml").write_text(head, encoding="utf-8")
    kit = tmp_path / "hair_x.human.toml"
    kit.write_text(kit_text, encoding="utf-8")
    h = load_human(kit)
    assert h.hair_kit and h.parts == ("hair", "beard")
    assert h.macro["age"] == 0.6 and h.skin == "s/s.mhmat"  # the head's shape and skin
    assert [t for t, _ in h.assets()][-3:] == ["KitBeard", "KitHair", "KitHair"]
    assert h.part_name("long") == "hair_long" and h.part_name("short") == "short"
    assert not parse_human(RECIPE, "npc").hair_kit
    with pytest.raises(HumanError, match="hair kits only"):
        parse_human({**RECIPE, "assets": {**RECIPE["assets"], "hairs": ["hair/a/a.mhclo"]}}, "x")
    kit.write_text(kit_text.replace('parts = ["hair", "beard"]', 'parts = ["cloth"]'), "utf-8")
    with pytest.raises(HumanError, match="hair kits only"):
        load_human(kit)


APRON = {
    "from": "basemesh",
    "group": "body",
    "band_at": ["calf_l", "spine_01"],
    "band": [0.0, -0.01],
    "panel": 0.36,
    "texture": "gothar/ambientcg/F/F_Color.jpg",
}


def _garb_kit(derive: dict) -> dict:
    return {**KIT, "assets": {**KIT["assets"], "clothes": []}, "names": {}, "budget": {}, **derive}


def test_garb_derive_keys():
    """F3v: clean cuts at joint heights (band, band_at) and own front panels (aprons)."""
    hem = {"from": "c/s.mhclo", "band_at": "calf_l", "band": [-0.06, 2.0]}
    h = parse_human(_garb_kit({"derive": {"apron": APRON, "tunic": hem}}), "garb_x")
    apron, tunic = sorted(h.derive, key=lambda d: d.name)
    assert (apron.band_at, apron.band, apron.panel) == (("calf_l", "spine_01"), (0.0, -0.01), 0.36)
    assert (tunic.band_at, tunic.band, tunic.panel) == (("calf_l", "calf_l"), (-0.06, 2.0), 0.0)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"band_at": None}, "go together"),
        ({"band": None}, "go together"),
        ({"band_at": ["calf_l", "spine_01", "head"]}, "band_at"),
        ({"band_at": 3}, "band_at"),
        ({"band": [0.0]}, "band ="),
        ({"band": [0.0, 3.0]}, "band ="),
        ({"band_at": "spine_01", "band": [0.05, 0.0]}, "low < high"),
        ({"panel": 2.0}, "panel"),
        ({"from": "c/s.mhclo", "group": None}, "panel needs"),
        ({"band": None, "band_at": None}, "panel needs"),
        ({"panel": None, "bib": 0.26}, "bib needs panel"),
        ({"bib": 0.9}, "bib"),
    ],
)
def test_invalid_garb_derive(change, message):
    piece = {k: v for k, v in {**APRON, **change}.items() if v is not None}
    with pytest.raises(HumanError, match=message):
        parse_human(_garb_kit({"derive": {"apron": piece}}), "garb_x")


def test_bib_apron_derive():
    """A bib apron: the panel narrows to `bib` above the waist (trades, 2026-10-08)."""
    human = parse_human(_garb_kit({"derive": {"apron_bib": {**APRON, "bib": 0.26}}}), "garb_x")
    (d,) = human.derive
    assert d.panel == APRON["panel"] and d.bib == 0.26


def test_tabard_derive():
    """Castle guards' tabard (2026-11-28): front and back panel with a neck opening, the repo's
    own image (written by gothar-chargen heraldry) instead of a tiling texture."""
    piece = {**APRON, "tabard": 0.09, "image": "tabard_engelberg"}
    piece.pop("texture")
    (d,) = parse_human(_garb_kit({"derive": {"tabard": piece}}), "garb_x").derive
    assert d.tabard == 0.09 and d.image == "tabard_engelberg" and d.texture is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"panel": None}, "tabard needs panel"),
        ({"bib": 0.2}, "tabard needs panel"),
        ({"tabard": 0.5}, "tabard"),
        ({"image": "Tabard.png"}, "image"),
        ({"image": "tabard_engelberg", "texture": "gothar/a/A.jpg"}, "image"),
    ],
)
def test_invalid_tabard(change, message):
    piece = {**APRON, "tabard": 0.09, **change}
    piece = {k: v for k, v in piece.items() if v is not None}
    if "image" not in change:
        piece.pop("texture", None)
    with pytest.raises(HumanError, match=message):
        parse_human(_garb_kit({"derive": {"tabard": piece}}), "garb_x")


def test_cloak_derive():
    """The lord's cloak (2026-11-28): a tabard build with a short front, a wide hem, a brooch."""
    piece = {**APRON, "tabard": 0.09, "front": 0.13, "hem": 0.8, "brooch": 0.025}
    (d,) = parse_human(_garb_kit({"derive": {"cloak": piece}}), "garb_x").derive
    assert (d.front, d.hem, d.brooch) == (0.13, 0.8, 0.025)
    for key, value in (("front", 0.13), ("hem", 0.8), ("brooch", 0.02)):
        with pytest.raises(HumanError, match="need tabard"):
            parse_human(_garb_kit({"derive": {"cloak": {**APRON, key: value}}}), "garb_x")
    with pytest.raises(HumanError, match="brooch"):
        parse_human(_garb_kit({"derive": {"cloak": {**piece, "brooch": 0.2}}}), "garb_x")


def test_cloak_parts_use_the_heraldry_image():
    for kit in (
        "garb_m_thin",
        "garb_m_average",
        "garb_m_heavy",
        "garb_f_thin",
        "garb_f_average",
        "garb_f_heavy",
    ):
        g = Gltf.load(CHARACTERS / "parts" / kit / "cloak.glb")
        uris = [i["uri"] for i in g.doc["images"]]
        assert uris == ["../../textures/cloth/cloak_engelberg.png"], (kit, uris)


def test_veil_parts_use_the_heraldry_image():
    """The lady's veil: the coif's shape with the bright repo image (image on an mhclo derive)."""
    for kit in ("headgear_f_thin", "headgear_f_average", "headgear_f_heavy"):
        g = Gltf.load(CHARACTERS / "parts" / kit / "veil.glb")
        uris = [i["uri"] for i in g.doc["images"]]
        assert uris == ["../../textures/cloth/veil_engelberg.png"], (kit, uris)


def test_tabard_part_uses_the_heraldry_image():
    """The built tabards reference textures/cloth/tabard_engelberg.png as written by heraldry."""
    for st in ("thin", "average", "heavy"):
        g = Gltf.load(CHARACTERS / "parts" / f"armor_m_{st}" / "tabard.glb")
        uris = [i["uri"] for i in g.doc["images"]]
        assert uris == ["../../textures/cloth/tabard_engelberg.png"], (st, uris)
        assert [m["name"] for m in g.doc["materials"]] == ["cloth_tabard"]


@pytest.mark.parametrize(
    ("pouch", "message"),
    [([0.1, 0.1], "pouch ="), ([0.1, 0.5, 0.05], "pouch ="), ("big", "pouch =")],
)
def test_invalid_pouch(pouch, message):
    piece = {"from": "basemesh", "group": "body", "pouch": pouch}
    with pytest.raises(HumanError, match=message):
        parse_human(_garb_kit({"derive": {"purse": piece}}), "garb_x")


def test_pouch_derive():
    """A purse: own pouch geometry at the belt (trades, 2026-10-08)."""
    piece = {"from": "basemesh", "group": "body", "pouch": [0.11, 0.14, 0.05], "bones": ["pelvis"]}
    (d,) = parse_human(_garb_kit({"derive": {"purse": piece}}), "garb_x").derive
    assert d.pouch == (0.11, 0.14, 0.05) and d.bones == ("pelvis",)


def test_rim_smooth_derive():
    """Jagged cuts along bone weights (vest armholes) get their open edges smoothed (2026-10-08)."""
    piece = {"from": "c/s.mhclo", "cut": ["upperarm", "lowerarm"], "rim_smooth": 12}
    (d,) = parse_human(_garb_kit({"derive": {"vest": piece}}), "garb_x").derive
    assert d.rim_smooth == 12
    with pytest.raises(HumanError, match="rim_smooth"):
        parse_human(_garb_kit({"derive": {"vest": {**piece, "rim_smooth": 99}}}), "garb_x")
