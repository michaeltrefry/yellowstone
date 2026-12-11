"""Textured ground and landscape grass for a Teton map (WILD-5).

Run in the editor with the map open (build_tetons.py calls build(); Tools/build_ground.sh
runs main() on a saved map). Tools/ground_cover.py must have written Saved/Ground first.

What it makes (all in /Game/Terrain, the project's own folder):
- T_GroundLayers, T_GroundCover: the class maps from Saved/Ground (see ground_cover.py).
- M_TetonTerrain: the landscape material. One HLSL node (GROUND_HLSL) blends four layers,
  grass, dirt, rock and snow, by the terrain's slope and height, the vegetation class map
  and noise; where two meet, the texture heights decide (grass fills the low parts between
  stones; height blend). Near the camera each layer is sampled three times with random
  offsets on a triangle grid (stochastic tiling, so no tile repeats), farther out once at
  a larger scale; noise at 40 m and 450 m varies the colour so wide views show no
  pattern. Steep rock is projected from three sides (triplanar) so cliffs are not
  stretched. Its texture parameters default to plain engine textures; the material
  instance sets the Fab ones.
- MI_TetonTerrain: the landscape's material: the Fab texture sets from
  Tools/nature_assets.json (terrain_grass, terrain_dirt, terrain_rock, terrain_snow).
  A layer whose textures this checkout lacks (a fresh clone has none) keeps the material's
  plain engine default, which the material detects (its base colour reads black) and then
  draws that layer in the old height-and-noise colours. With no Fab textures at all the
  terrain looks exactly as before WILD-5.
- Grass/LGT_Grass, LGT_Wildflowers, LGT_Sagebrush: landscape grass types with the
  grass, wildflowers and sagebrush meshes from the table that this checkout has (none
  in a fresh clone: no ground cover then). Unreal grows them at run time around the
  camera from the material's grass output (ground_cover.png, thinned on rock, snow and
  steep ground); they never collide and stop drawing at a short distance (GRASS_KINDS).
- Close-up relief (WILD-17): a second HLSL node (RELIEF_HLSL) drives the material's
  displacement from the same layer blend's texture heights; enable_nanite() turns on
  Nanite for the landscape, which the displacement needs. It fades out between
  RELIEF_FADE_M metres; r.Nanite.Tessellation 0 turns it off at run time.

The Granite Formations kit has material functions for this (MF_LS_HeightBlend2,
MF_Landscape_TextureBombing, MF_LS_SlopeSurface, triplanar sampling). The material does
not call them: a material that calls a function from a missing pack does not compile,
and a fresh clone would show the default checker on the whole terrain (E3). GROUND_HLSL
implements the same techniques itself.
"""

import json
import math
import os
import re
import sys

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
sys.path.insert(0, os.path.join(PROJECT, "Tools"))
import nature_assets  # noqa: E402

TERRAIN_DIR = "/Game/Terrain"
GRASS_DIR = "/Game/Terrain/Grass"
MATERIAL_NAME = "M_TetonTerrain"
INSTANCE_NAME = "MI_TetonTerrain"
SAVED_GROUND = os.path.join(PROJECT, "Saved", "Ground")
SNOW_DIR = "/Game/Fab/Megascans/WindsweptSnow"
# The class maps' grid, from the vegetation metadata ground_cover.py reads: origin and
# size of the textures, cm. GROUND_TEXELS is ground_cover.GROUND_TEXELS (that module needs
# numpy, which the editor's Python lacks).
GROUND_TEXELS = 2048
with open(os.path.join(PROJECT, "SourceData", "generated", "teton_vegetation.json"), encoding="utf-8") as _f:
    _GRID = json.load(_f)["grid"]
GROUND_ORIGIN_CM = tuple(float(v) for v in _GRID["origin_cm"])
GROUND_SIZE_CM = GROUND_TEXELS * _GRID["cell_m"] * 100.0
# The landscape's Z scale. Nanite displaces along the mesh's own (unscaled) normal, so the
# landscape's scale multiplies the displacement: on flat ground by exactly this.
with open(os.path.join(PROJECT, "SourceData", "generated", "teton_terrain.json"), encoding="utf-8") as _f:
    LANDSCAPE_SCALE_Z = float(json.load(_f)["scale"][2])

LAYERS = ("grass", "dirt", "rock", "snow")
# Near tile size (m) of each layer's textures; FAR_TILE_SCALE times that past NEAR_END_M.
TILE_M = {"grass": 2.5, "dirt": 2.5, "rock": 4.0, "snow": 4.0}
FAR_TILE_SCALE = 6.0
NEAR_END_M = 60.0
NEAR_FADE_M = 20.0
TRIPLANAR_TILE_M = 4.0
# Rock at cliff scale: the rock texture again at MACRO_TILE_M (shading and normal, by
# MACRO_AMOUNT), horizontal strata STRATA_M apart, and the rock normal map's strength.
MACRO_TILE_M = 40.0
# The texture coordinates repeat every UV_WRAP_M: a whole number of every tile above
# (2.5, 4, 15, 24 and 40 m). Change it with the tile sizes.
UV_WRAP_M = 120.0
MACRO_AMOUNT = 1.0
STRATA_M = 3.5
ROCK_NORMAL = 1.6
# The Granite Formations sets are a bright desert steppe. ColourMatch (0..1) moves each
# grass, dirt and rock texture's average colour to the old plain colour of that ground
# (sage, soil, granite), keeping the texture's detail: texture * old colour / its mean.
COLOUR_MATCH = 1.0

# Close-up relief (WILD-17). The landscape renders through Nanite, built from landscape LOD
# NANITE_LOD, and Nanite tessellation raises each layer's texture height out of the surface,
# up to RELIEF_CM centimetres, fading to nothing between RELIEF_FADE_M metres from the
# camera. r.Nanite.Tessellation 0 turns it off at run time. LOD 1 (a vertex every 5 m) and
# not 0 (2.5 m): the elevation data has 10 m cells, and on the test map LOD 0 made the
# landscape packages about twice as large as LOD 1 (an estimated 2.6 GB more for the Tetons
# map; LOD 1 added 0.7 GB).
NANITE_LOD = 1
# Skirts on the landscape's Nanite meshes (UWildernessBuildLibrary::SetLandscapeNanite):
# each streaming proxy's mesh is simplified on its own, and from afar hairline cracks open
# along the 1270 m proxy borders. Before WILD-18 the height fog painted the sky behind
# them in the ground's haze colour; with the fog cut off past the distant terrain they
# showed as dotted lines of sky. In ALandscape::EnableNaniteSkirts' units.
NANITE_SKIRT_DEPTH = 1.0
RELIEF_CM = {"grass": 3.0, "dirt": 5.0, "rock": 8.0, "snow": 2.0}
# Each layer's texture height is smoothed to features at least this wide (cm). The rock
# texture's fine grain rose as a fur of texel-sized spikes; at 3 cm it rises in rounded
# ridges. The soil's cracks are narrow and need the fine mips to show as grooves.
RELIEF_SMOOTH_CM = {"grass": 1.0, "dirt": 1.0, "rock": 3.0, "snow": 2.0}
RELIEF_FADE_M = (30.0, 50.0)
# Past these view depths (m) Nanite is meant to fade the displacement itself and, past the
# second, draw the ground without tessellating it. Nanite measures this in pixels of the
# largest displacement; relief_pixels assumes how it counts them (over MaxPixelsPerEdge, at
# the full 1080-pixel view height), which is not checked against the engine source. If the
# assumption is wrong the cut-off lands elsewhere; A/B runs showed no GPU difference with or
# without it (HANDOFF). The depths sit well past RELIEF_FADE_M so they should not cut the relief.
RELIEF_TESS_END_M = (80.0, 100.0)

# Landscape grass. density: instances per 100 m2 where the kind's cover map is 1, shared
# by its meshes; height_m: plant height range (each mesh is scaled to it from its bounds;
# None keeps the mesh's own size, +-20%); cull_m: (start fading, gone); wind_m: past this the
# wind (world position offset) stops, which also spares the velocity pass. Shadows: none
# (contact shadows only); in an A/B at sagebrush_flats the sagebrush shadows and the
# grass's wind-driven velocity cost about 0.3 ms each.
GRASS_KINDS = {
    "grass": dict(density=300.0, height_m=(0.35, 0.70), cull_m=(35.0, 50.0), wind_m=15.0, align=True),
    "wildflowers": dict(density=30.0, height_m=None, cull_m=(25.0, 35.0), wind_m=15.0, align=True),
    "sagebrush": dict(density=14.0, height_m=(0.45, 0.90), cull_m=(70.0, 100.0), wind_m=15.0, align=False),
}
MAX_DENSITY = 1000.0  # Unreal's limit, instances per 10 m x 10 m
# Past their draw distance the grass and sagebrush leave the ground bare; the ground takes
# on their colour there instead (veg_hlsl, WILD-24), fading in as they fade out. The colours
# (linear) are what a stretch of each looks like from 50-100 m, over its own shade; the
# weights say how much of the ground a full cover hides. Sagebrush is a lighter grey-green
# than meadow grass, and both are lighter than a conifer canopy (build_distant's
# CanopyColour), so from the peaks sage, meadow and forest read apart. The plants are not
# shiny: where they cover half the ground or more its specular drops to "specular" (bare
# ground keeps the default 0.5). At the low angles the ground is seen at past 100 m, any
# specular over about 0.05 reflects the bright sky (Unreal fades the grazing reflection out
# only below that) and turned the plains pale.
VEG = {"grass_colour": (0.045, 0.065, 0.018), "sage_colour": (0.070, 0.075, 0.050),
       "grass_weight": 0.6, "sage_weight": 0.9, "amount": 0.85, "specular": 0.0}

mel = unreal.MaterialEditingLibrary
assets = unreal.AssetToolsHelpers.get_asset_tools()
eal = unreal.EditorAssetLibrary


def log(msg):
    unreal.log(f"Wilderness ground: {msg}")


# --- textures --------------------------------------------------------------------------

def import_data_class(path):
    """The class of an asset's import data ("none" if it has none). A function, so no reference
    to the loaded asset outlives the call."""
    data = unreal.load_asset(path).get_editor_property("asset_import_data")
    return data.get_class().get_name() if data else "none"


def check_no_local_paths(path):
    """Fail if the saved package holds an absolute path of this machine: /Game/Terrain is
    committed and the repo is public."""
    if not path.startswith(TERRAIN_DIR + "/"):
        return  # Fab textures: git-ignored
    with open(os.path.join(PROJECT, "Content", path[len("/Game/"):] + ".uasset"), "rb") as f:
        data = f.read()
    home = os.path.expanduser("~")
    needles = [PROJECT.rstrip("/\\").encode("utf-8"), home.encode("utf-8"), home.encode("utf-16-le")]
    if any(n and n in data for n in needles) or re.search(rb"(?i)users[/\\]", data) \
            or re.search(rb"(?i)u\0s\0e\0r\0s\0[/\\]\0", data):
        raise RuntimeError(f"{path} contains a local absolute path; it must not be committed")


def import_texture(src, dest_dir, name, srgb, compression, mips=True, address=None, flip_green=False):
    """Import a PNG with the classic TextureFactory, whose import data keeps only the source
    path relative to the asset; an Interchange import (the editor default) stores node IDs
    holding the absolute source path. A texture with Interchange import data is deleted
    and imported afresh (the materials that use it are rebuilt after)."""
    path = f"{dest_dir}/{name}"
    if eal.does_asset_exist(path) and import_data_class(path) != "AssetImportData":
        log(f"{path} has {import_data_class(path)} import data; deleting it to import afresh")
        unreal.SystemLibrary.collect_garbage()
        if not eal.delete_asset(path):
            raise RuntimeError(f"could not delete {path}")
    task = unreal.AssetImportTask()
    task.set_editor_property("filename", src)
    task.set_editor_property("destination_path", dest_dir)
    task.set_editor_property("destination_name", name)
    task.set_editor_property("automated", True)
    task.set_editor_property("replace_existing", True)
    task.set_editor_property("save", False)
    task.set_editor_property("factory", unreal.TextureFactory())
    assets.import_asset_tasks([task])
    imported = [str(p) for p in task.get_editor_property("imported_object_paths")]
    if not any(p.split(".")[0] == path for p in imported):
        raise RuntimeError(f"import of {src} did not happen (imported: {imported})")
    tex = unreal.load_asset(path)
    if tex is None:
        raise RuntimeError(f"could not import {src}")
    tex.set_editor_property("srgb", srgb)
    tex.set_editor_property("compression_settings", compression)
    if not mips:
        tex.set_editor_property("mip_gen_settings", unreal.TextureMipGenSettings.TMGS_NO_MIPMAPS)
    if address is not None:
        tex.set_editor_property("address_x", address)
        tex.set_editor_property("address_y", address)
    if flip_green:
        tex.set_editor_property("flip_green_channel", True)
    eal.save_loaded_asset(tex)
    check_no_local_paths(path)
    return tex


def import_ground_maps():
    """The class maps written by ground_cover.py (uncompressed: the cover must stay exactly
    zero around lakes)."""
    out = {}
    for key, name, mips in (("layers", "T_GroundLayers", True), ("cover", "T_GroundCover", False)):
        src = os.path.join(SAVED_GROUND, f"ground_{key}.png")
        if not os.path.isfile(src):
            raise RuntimeError(f"{src} is missing; run Tools/ground_cover.py first")
        out[key] = import_texture(src, TERRAIN_DIR, name, False,
                                  unreal.TextureCompressionSettings.TC_VECTOR_DISPLACEMENTMAP, mips,
                                  unreal.TextureAddress.TA_CLAMP)
        out[key].set_editor_property("never_stream", True)
        eal.save_loaded_asset(out[key])
        check_no_local_paths(f"{TERRAIN_DIR}/{name}")
    return out


def import_snow(table):
    """Import the Windswept Snow set (prepared by ground_cover.py --snow) to the paths the
    table names for terrain_snow, if it is prepared and not imported yet. Fab content:
    /Game/Fab is git-ignored and rejected by Tools/check_fab.py."""
    paths = table["terrain_snow"]["near"]
    if not paths or all(eal.does_asset_exist(p) for p in paths):
        return
    src_dir = os.path.join(SAVED_GROUND, "snow")
    for path in paths:
        name = path.rsplit("/", 1)[1]
        src = os.path.join(src_dir, name + ".png")
        if not os.path.isfile(src):
            log(f"{name}: not prepared (run Tools/ground_cover.py --snow); the snow keeps its plain colour")
            return
    for path in paths:
        folder, name = path.rsplit("/", 1)
        if name.endswith("_BC"):
            import_texture(os.path.join(src_dir, name + ".png"), folder, name, True,
                           unreal.TextureCompressionSettings.TC_DEFAULT)
        elif name.endswith("_NRM"):
            import_texture(os.path.join(src_dir, name + ".png"), folder, name, False,
                           unreal.TextureCompressionSettings.TC_NORMALMAP)
        else:
            import_texture(os.path.join(src_dir, name + ".png"), folder, name, False,
                           unreal.TextureCompressionSettings.TC_MASKS)
    log(f"imported the snow textures to {paths[0].rsplit('/', 1)[0]}")


def default_masks_texture():
    """A black linear texture of the project's own, the default of the ORM parameters (the
    engine has no linear black one)."""
    path = f"{TERRAIN_DIR}/T_TerrainDefault_Masks"
    if eal.does_asset_exist(path) and import_data_class(path) == "AssetImportData":
        return unreal.load_asset(path)
    src = os.path.join(SAVED_GROUND, "default_masks.png")
    if not os.path.isfile(src):
        raise RuntimeError(f"{src} is missing; run Tools/ground_cover.py first")
    return import_texture(src, TERRAIN_DIR, "T_TerrainDefault_Masks", False,
                          unreal.TextureCompressionSettings.TC_MASKS)


def layer_textures(table):
    """{layer: [BC, NRM, ORM] texture or None}: the table's terrain_* textures this
    checkout has. A layer is used only with all three."""
    out = {}
    for layer in LAYERS:
        paths = table[f"terrain_{layer}"]["near"]
        texs = [unreal.load_asset(p) if eal.does_asset_exist(p) else None for p in paths]
        if len(texs) == 3 and all(texs):
            out[layer] = texs
            log(f"terrain_{layer}: textured ({', '.join(p.rsplit('/', 1)[1] for p in paths)})")
        else:
            out[layer] = [None, None, None]
            log(f"terrain_{layer}: textures missing, plain colour")
    return out


# --- landscape grass -------------------------------------------------------------------

def mesh_size_cm(mesh):
    box = mesh.get_bounding_box()
    return box.max.x - box.min.x, box.max.y - box.min.y, box.max.z - box.min.z


def build_grass_types(table):
    """One landscape grass type per GRASS_KINDS kind, with a variety per mesh this checkout
    has. Returns {kind: grass type}."""
    exists = eal.does_asset_exist
    found = nature_assets.present(table, exists)
    out = {}
    for kind, cfg in GRASS_KINDS.items():
        name = "LGT_" + "".join(p.capitalize() for p in kind.split("_"))
        path = f"{GRASS_DIR}/{name}"
        gt = unreal.load_asset(path) if exists(path) else assets.create_asset(
            name, GRASS_DIR, unreal.LandscapeGrassType, None)
        meshes = [m for m in (unreal.load_asset(p) for p in found[kind]["near"]) if isinstance(m, unreal.StaticMesh)]
        varieties = []
        for mesh in meshes:
            sz = mesh_size_cm(mesh)[2]
            if cfg["height_m"]:
                lo, hi = (h * 100.0 / max(sz, 1.0) for h in cfg["height_m"])
            else:
                lo, hi = 0.8, 1.2
            density = min(cfg["density"] / len(meshes), MAX_DENSITY)
            v = unreal.GrassVariety()
            v.set_editor_property("grass_mesh", mesh)
            v.set_editor_property("grass_density", unreal.PerPlatformFloat(default=density))
            v.set_editor_property("start_cull_distance", unreal.PerPlatformInt(default=int(cfg["cull_m"][0] * 100)))
            v.set_editor_property("end_cull_distance", unreal.PerPlatformInt(default=int(cfg["cull_m"][1] * 100)))
            v.set_editor_property("scaling", unreal.GrassScaling.UNIFORM)
            v.set_editor_property("scale_x", unreal.FloatInterval(min=lo, max=hi))
            v.set_editor_property("random_rotation", True)
            v.set_editor_property("align_to_surface", cfg["align"])
            v.set_editor_property("use_grid", True)
            v.set_editor_property("placement_jitter", 1.0)
            v.set_editor_property("cast_dynamic_shadow", False)
            v.set_editor_property("instance_world_position_offset_disable_distance", int(cfg["wind_m"] * 100))
            v.set_editor_property("cast_contact_shadow", True)
            v.set_editor_property("receives_decals", False)
            varieties.append(v)
            log(f"{kind}: {mesh.get_name()} {sz / 100:.2f} m tall, scale {lo:.2f}-{hi:.2f}, "
                f"{density:.1f} per 100 m2")
        gt.set_editor_property("grass_varieties", varieties)
        eal.save_loaded_asset(gt)
        out[kind] = gt
        if not varieties:
            log(f"{kind}: no meshes in this checkout, no {kind} grows")
    return out


# --- material --------------------------------------------------------------------------

def veg_hlsl(cover, fade=True):
    """HLSL blending col toward the plants' colour (VEG) where they no longer draw: cover is
    an expression for (grass, flowers, sage) density, 0..1, as the cover map gives it; w the
    layer weights; without fade the plants are always too far to draw (the distant terrain)."""
    g, s = GRASS_KINDS["grass"]["cull_m"], GRASS_KINDS["sagebrush"]["cull_m"]
    fg = f"saturate((dist - {g[0]:.1f}) / {g[1] - g[0]:.1f})" if fade else "1.0"
    fs = f"saturate((dist - {s[0]:.1f}) / {s[1] - s[0]:.1f})" if fade else "1.0"
    gc, sc = VEG["grass_colour"], VEG["sage_colour"]
    return f"""
// Past the grass and sagebrush's draw distance the ground takes on their colour (WILD-24), so
// the cover seen near the camera carries on to the horizon.
float3 vegCover = {cover};
float vegG = vegCover.x * {VEG["grass_weight"]:.3f} * {fg} * saturate(0.35 + mid);
float vegS = vegCover.z * {VEG["sage_weight"]:.3f} * {fs};
float vegA = saturate(vegG + vegS) * saturate(w.x + w.y) * {VEG["amount"]:.3f};
float3 vegCol = (vegG * float3({gc[0]:.4f}, {gc[1]:.4f}, {gc[2]:.4f}) + vegS * float3({sc[0]:.4f}, {sc[1]:.4f}, {sc[2]:.4f}))
    / max(vegG + vegS, 1e-4);
col = lerp(col, vegCol * lerp(0.85, 1.15, macro), vegA);
float vegSpec = lerp(0.5, {VEG["specular"]:.3f}, saturate(2.0 * vegA / {VEG["amount"]:.3f}));
"""


# Shared by both HLSL nodes: noise, and the rock and snow weights from slope, height and the
# class map (so the grass thins exactly where the ground turns to rock or snow).
COMMON_HLSL = r"""
struct F
{
    float hash(float2 p)
    {
        float3 p3 = frac(float3(p.xyx) * 0.1031);
        p3 += dot(p3, p3.yzx + 33.33);
        return frac((p3.x + p3.y) * p3.z);
    }
    float2 hash2(float2 p)
    {
        float3 p3 = frac(float3(p.xyx) * float3(0.1031, 0.1030, 0.0973));
        p3 += dot(p3, p3.yzx + 33.33);
        return frac((p3.xx + p3.yz) * p3.zy);
    }
    float vnoise(float2 x)
    {
        float2 i = floor(x);
        float2 f = frac(x);
        float2 u = f * f * (3.0 - 2.0 * f);
        return lerp(lerp(hash(i), hash(i + float2(1, 0)), u.x),
                    lerp(hash(i + float2(0, 1)), hash(i + float2(1, 1)), u.x), u.y);
    }
    float fbm(float2 x, int octaves)
    {
        float v = 0.0;
        float a = 0.5;
        for (int k = 0; k < octaves; k++)
        {
            v += a * vnoise(x);
            x = x * 2.03 + 17.1;
            a *= 0.5;
        }
        return v / (1.0 - a * 2.0);
    }
};
F f;

float3 P = WorldPos / 100.0;            // metres; Z = 0 at RefElev
float3 Ng = normalize(N);
float elev = P.z + RefElev;
float flatness = saturate(Ng.z);
float slope = 1.0 - flatness;
float macro = f.fbm(P.xy / 450.0, 4);
float mid = f.fbm(P.xy / 40.0, 4);
float2 guv = (WorldPos.xy - float2(GroundOriginX, GroundOriginY)) / GroundSize;

float snowLine = 3050.0 + (macro - 0.5) * 450.0;
float treeline = 2950.0 + (macro - 0.5) * 300.0;
float steep = saturate((slope - 0.30 + (mid - 0.5) * 0.15) / 0.12);
float alpine = saturate((elev - treeline) / 220.0);
"""

# Layer weights from slope, height, the class map (cls) and noise, shared by the ground and
# the relief nodes.
WEIGHTS_HLSL = r"""
// Layer weights: x grass, y dirt, z rock, w snow.
float snowH = saturate((elev - snowLine) / 140.0);
float snowFlat = saturate((flatness - 0.50 + (mid - 0.5) * 0.2) / 0.15);
float snow = max(snowH, cls.g * saturate((elev - 2600.0) / 300.0)) * snowFlat;
float rock = saturate(max(max(steep, alpine * 0.75), cls.r * (0.45 + 0.55 * mid)));
// Soil shows through in small patches (8 m noise), more where the class map is drier.
float patchy = f.fbm(P.xy / 8.0, 3);
float grassy = saturate(cls.b + (patchy - 0.5) * 0.6 + (mid - 0.5) * 0.2 - cls.a);
float4 w;
w.z = rock * (1.0 - snow);
w.w = snow;
w.x = (1.0 - rock) * (1.0 - snow) * grassy;
w.y = (1.0 - rock) * (1.0 - snow) * (1.0 - grassy);
"""

# Stochastic tiling, shared by the ground and the relief (displacement) nodes.
TILING_HLSL = r"""
struct G
{
    float3 unpackN(float4 s)
    {
        float2 xy = s.xy * 2.0 - 1.0;
        return float3(xy, sqrt(saturate(1.0 - dot(xy, xy))));
    }
    // Stochastic tiling: three samples at random offsets, from the corners of the
    // triangle-grid cell uv falls in (cells two tiles wide), weighted by barycentrics.
    void tri(float2 uv, out float2 o0, out float2 o1, out float2 o2, out float3 w)
    {
        float2 s = float2(uv.x - uv.y * 0.57735027, uv.y * 1.15470054) * 0.5;
        float2 b = floor(s);
        float2 fr = frac(s);
        float z = 1.0 - fr.x - fr.y;
        float2 v0, v1, v2;
        if (z > 0.0) { w = float3(z, fr.y, fr.x); v0 = b; v1 = b + float2(0, 1); v2 = b + float2(1, 0); }
        else { w = float3(-z, 1.0 - fr.y, 1.0 - fr.x); v0 = b + float2(1, 1); v1 = b + float2(1, 0); v2 = b + float2(0, 1); }
        F ff;
        o0 = ff.hash2(v0 * 1.7 + 3.1) * 7.0;
        o1 = ff.hash2(v1 * 1.7 + 3.1) * 7.0;
        o2 = ff.hash2(v2 * 1.7 + 3.1) * 7.0;
        w = w * w * w;
        w /= dot(w, 1.0);
    }
    // 0 within 3.5% of a texture's edge, else 1. The Granite textures are made tileable by
    // mirroring and blurring a band about 40 texels wide at their edges, which tiles into
    // blurred stripes, so a tap there gives way to the other two.
    float inside(float2 uv)
    {
        float2 d = 0.5 - abs(frac(uv) - 0.5);
        return smoothstep(0.012, 0.035, min(d.x, d.y));
    }
    // The three taps' weights by texture height as well as position, so where two cells
    // meet the taller detail wins instead of two offset copies averaging into a blur.
    float3 tapWeights(float3 heights, float3 w, float2 uv, float2 o0, float2 o1, float2 o2)
    {
        float3 e = float3(inside(uv + o0), inside(uv + o1), inside(uv + o2));
        float3 we = w * e;
        float s = dot(we, 1.0);
        we = s > 1e-3 ? we / s : w;
        float3 hh = heights + we * 2.0 - (1.0 - e) * 2.0 * step(1e-3, s);
        float3 b = max(hh - (max(hh.x, max(hh.y, hh.z)) - 0.2), 0.0);
        return b / max(dot(b, 1.0), 1e-4);
    }
};
G g;
"""

GROUND_HLSL = COMMON_HLSL + TILING_HLSL + r"""
float dist = length(CamPos - WorldPos) / 100.0;
float nearMix = saturate((NearEnd - dist) / NearFade);
// Texture coordinates from the world position wrapped to WrapM (a whole number of every
// layer's tiles) in double precision: 9 km from the origin a float position is only good
// to about a millimetre, a texel of the near textures, and the textures smear in stripes.
float3 Pt = WSFmodDemote(GetWorldPosition(Parameters), (float3)(WrapM * 100.0)) / 100.0;
Pt.z = P.z;
float3 dPx3 = ddx(Pt);
float3 dPy3 = ddy(Pt);
dPx3 -= WrapM * round(dPx3 / WrapM);   // across a wrap line
dPy3 -= WrapM * round(dPy3 / WrapM);
float2 dPx = dPx3.xy;
float2 dPy = dPy3.xy;
float micro = f.fbm(P.xy / 1.7, 3);
// SampleGrad, not Sample: the ray-tracing hit shaders have no implicit derivatives.
float4 cls = Layers.SampleGrad(LayersSampler, guv, dPx * 100.0 / GroundSize, dPy * 100.0 / GroundSize);
// Forest share of the cell (cover map alpha): needle-and-duff soil under the trees; and the
// grass, wildflowers and sagebrush (rgb).
float4 covS = Cover.SampleGrad(CoverSampler, guv, dPx * 100.0 / GroundSize, dPy * 100.0 / GroundSize);
float forest = covS.a;
float3 plants = covS.rgb;

""" + WEIGHTS_HLSL + r"""
// The colours before WILD-5: the fallback for any layer without textures.
float green = saturate((mid - 0.45) / 0.2) * saturate((2350.0 - elev) / 300.0 + 0.6);
float3 sage = float3(0.16, 0.17, 0.11);
float3 meadow = float3(0.07, 0.11, 0.035);
float3 dirtCol = float3(0.15, 0.12, 0.08);
float3 soilCol = float3(0.14, 0.125, 0.095);   // the dirt layer's colour: greyer than dirtCol
float3 groundCol = lerp(sage, meadow, green * 0.8);
groundCol = lerp(groundCol, dirtCol, saturate((micro - 0.62) / 0.15) * 0.5);
groundCol *= 0.85 + 0.3 * micro;
float3 rockCol = lerp(float3(0.12, 0.115, 0.11), float3(0.24, 0.23, 0.21), mid);
rockCol *= 0.8 + 0.4 * micro;
float3 snowCol = float3(0.80, 0.83, 0.88) * (0.92 + 0.08 * micro);
// Exactly the old blend (slope and height only, no class map) when no layer has textures.
float oldRock = saturate(max(steep, alpine * 0.75));
float oldSnow = snowH * snowFlat;
float3 oldCol = lerp(lerp(groundCol, rockCol, oldRock), snowCol, oldSnow);
float oldRough = lerp(lerp(0.95, 0.85, oldRock), 0.55, oldSnow);

// Each texture's average colour (its last mip), and which layers have their textures:
// the defaults are black.
float3 means[4];
means[0] = GrassBC.SampleLevel(GrassBCSampler, float2(0.5, 0.5), 14).rgb;
means[1] = DirtBC.SampleLevel(DirtBCSampler, float2(0.5, 0.5), 14).rgb;
means[2] = RockBC.SampleLevel(RockBCSampler, float2(0.5, 0.5), 14).rgb;
means[3] = SnowBC.SampleLevel(SnowBCSampler, float2(0.5, 0.5), 14).rgb;
float4 has;
[unroll]
for (int m = 0; m < 4; m++)
    has[m] = step(0.004, dot(means[m], 1.0));
float anyTex = max(max(has.x, has.y), max(has.z, has.w));

float3 bc[4];
float3 nw[4];
float4 orm[4];
// Needles and duff: dark red-brown, in darker patches of litter. Auto-exposure brightens a
// frame full of forest floor, so it has to be much darker than the open soil to read as duff.
float3 duffCol = float3(0.036, 0.020, 0.009) * lerp(0.7, 1.15, patchy) * lerp(0.65, 1.2, micro);
float3 fallback[4] = { lerp(groundCol, duffCol * 1.3, forest * 0.6), lerp(soilCol, duffCol, forest) * (0.85 + 0.3 * micro),
                       rockCol, snowCol };
float tiles[4] = { TileGrass, TileDirt, TileRock, TileSnow };
float match[4] = { ColourMatch, ColourMatch, ColourMatch, 0.0 };
float4 h = 0.5;
float triW = saturate((slope - 0.25) / 0.2);   // rock seen from the side: triplanar
float3 tw = pow(abs(Ng), 4.0);
tw /= dot(tw, 1.0);

[unroll]
for (int i = 0; i < 4; i++)
{
    bc[i] = fallback[i];
    nw[i] = Ng;
    orm[i] = float4(1.0, i == 3 ? 0.55 : 0.9, 0.0, 0.5);
    if (w[i] < 0.002 || has[i] < 0.5)
        continue;
    float tile = tiles[i];
    float4 sBC = 0, sN = 0, sO = 0;
    bool tri3 = (i == 2) && triW > 0.0;
    if (tri3)
    {
        // Triplanar rock (whiteout normal blend), one sample per projection.
        float t = TriTile;
        float3 tb = 0; float3 tn = 0; float4 to = 0;
        [unroll]
        for (int a = 0; a < 3; a++)
        {
            float wa = a == 0 ? tw.x : (a == 1 ? tw.y : tw.z);
            if (wa < 0.02) continue;
            float2 uv = a == 0 ? Pt.yz : (a == 1 ? Pt.xz : Pt.xy);
            float2 dx = a == 0 ? dPx3.yz : (a == 1 ? dPx3.xz : dPx3.xy);
            float2 dy = a == 0 ? dPy3.yz : (a == 1 ? dPy3.xz : dPy3.xy);
            uv /= t; dx /= t; dy /= t;
            float4 b4 = RockBC.SampleGrad(RockBCSampler, uv, dx, dy);
            float3 n3 = g.unpackN(RockNRM.SampleGrad(RockNRMSampler, uv, dx, dy));
            n3.y = -n3.y;  // green points to -V in Unreal's normal maps
            float4 o4 = RockORM.SampleGrad(RockORMSampler, uv, dx, dy);
            float3 nn;
            if (a == 0) { float3 q = float3(n3.xy + Ng.yz, abs(n3.z) * Ng.x); nn = q.zxy; }
            else if (a == 1) { float3 q = float3(n3.xy + Ng.xz, abs(n3.z) * Ng.y); nn = q.xzy; }
            else { nn = float3(n3.xy + Ng.xy, abs(n3.z) * Ng.z); }
            tb += b4.rgb * wa; tn += nn * wa; to += o4 * wa;
        }
        sBC.rgb = tb; sO = to; sN.xyz = normalize(tn);
    }
    if (!tri3 || triW < 1.0)
    {
        float4 nBC = 0, nN = 0, nO = 0, fBC = 0, fN = 0, fO = 0;
        if (nearMix > 0.0)
        {
            float2 uv = Pt.xy / tile;
            float2 dx = dPx / tile, dy = dPy / tile;
            float2 o0, o1, o2; float3 bw;
            g.tri(P.xy / tile, o0, o1, o2, bw);   // cells from the absolute position
            if (i == 0) {
                float4 a0 = GrassORM.SampleGrad(GrassORMSampler, uv + o0, dx, dy), a1 = GrassORM.SampleGrad(GrassORMSampler, uv + o1, dx, dy), a2 = GrassORM.SampleGrad(GrassORMSampler, uv + o2, dx, dy);
                float3 tw3 = g.tapWeights(float3(a0.a, a1.a, a2.a), bw, uv, o0, o1, o2);
                nO = a0 * tw3.x + a1 * tw3.y + a2 * tw3.z;
                nBC = GrassBC.SampleGrad(GrassBCSampler, uv + o0, dx, dy) * tw3.x + GrassBC.SampleGrad(GrassBCSampler, uv + o1, dx, dy) * tw3.y + GrassBC.SampleGrad(GrassBCSampler, uv + o2, dx, dy) * tw3.z;
                nN = GrassNRM.SampleGrad(GrassNRMSampler, uv + o0, dx, dy) * tw3.x + GrassNRM.SampleGrad(GrassNRMSampler, uv + o1, dx, dy) * tw3.y + GrassNRM.SampleGrad(GrassNRMSampler, uv + o2, dx, dy) * tw3.z;
            } else if (i == 1) {
                float4 a0 = DirtORM.SampleGrad(DirtORMSampler, uv + o0, dx, dy), a1 = DirtORM.SampleGrad(DirtORMSampler, uv + o1, dx, dy), a2 = DirtORM.SampleGrad(DirtORMSampler, uv + o2, dx, dy);
                float3 tw3 = g.tapWeights(float3(a0.a, a1.a, a2.a), bw, uv, o0, o1, o2);
                nO = a0 * tw3.x + a1 * tw3.y + a2 * tw3.z;
                nBC = DirtBC.SampleGrad(DirtBCSampler, uv + o0, dx, dy) * tw3.x + DirtBC.SampleGrad(DirtBCSampler, uv + o1, dx, dy) * tw3.y + DirtBC.SampleGrad(DirtBCSampler, uv + o2, dx, dy) * tw3.z;
                nN = DirtNRM.SampleGrad(DirtNRMSampler, uv + o0, dx, dy) * tw3.x + DirtNRM.SampleGrad(DirtNRMSampler, uv + o1, dx, dy) * tw3.y + DirtNRM.SampleGrad(DirtNRMSampler, uv + o2, dx, dy) * tw3.z;
            } else if (i == 2) {
                float4 a0 = RockORM.SampleGrad(RockORMSampler, uv + o0, dx, dy), a1 = RockORM.SampleGrad(RockORMSampler, uv + o1, dx, dy), a2 = RockORM.SampleGrad(RockORMSampler, uv + o2, dx, dy);
                float3 tw3 = g.tapWeights(float3(a0.a, a1.a, a2.a), bw, uv, o0, o1, o2);
                nO = a0 * tw3.x + a1 * tw3.y + a2 * tw3.z;
                nBC = RockBC.SampleGrad(RockBCSampler, uv + o0, dx, dy) * tw3.x + RockBC.SampleGrad(RockBCSampler, uv + o1, dx, dy) * tw3.y + RockBC.SampleGrad(RockBCSampler, uv + o2, dx, dy) * tw3.z;
                nN = RockNRM.SampleGrad(RockNRMSampler, uv + o0, dx, dy) * tw3.x + RockNRM.SampleGrad(RockNRMSampler, uv + o1, dx, dy) * tw3.y + RockNRM.SampleGrad(RockNRMSampler, uv + o2, dx, dy) * tw3.z;
            } else {
                float4 a0 = SnowORM.SampleGrad(SnowORMSampler, uv + o0, dx, dy), a1 = SnowORM.SampleGrad(SnowORMSampler, uv + o1, dx, dy), a2 = SnowORM.SampleGrad(SnowORMSampler, uv + o2, dx, dy);
                float3 tw3 = g.tapWeights(float3(a0.a, a1.a, a2.a), bw, uv, o0, o1, o2);
                nO = a0 * tw3.x + a1 * tw3.y + a2 * tw3.z;
                nBC = SnowBC.SampleGrad(SnowBCSampler, uv + o0, dx, dy) * tw3.x + SnowBC.SampleGrad(SnowBCSampler, uv + o1, dx, dy) * tw3.y + SnowBC.SampleGrad(SnowBCSampler, uv + o2, dx, dy) * tw3.z;
                nN = SnowNRM.SampleGrad(SnowNRMSampler, uv + o0, dx, dy) * tw3.x + SnowNRM.SampleGrad(SnowNRMSampler, uv + o1, dx, dy) * tw3.y + SnowNRM.SampleGrad(SnowNRMSampler, uv + o2, dx, dy) * tw3.z;
            }
        }
        if (nearMix < 1.0)
        {
            float ft = tile * FarScale;
            float2 uv = Pt.xy / ft;
            float2 dx = dPx / ft, dy = dPy / ft;
            if (i == 0) { fBC = GrassBC.SampleGrad(GrassBCSampler, uv, dx, dy); fN = GrassNRM.SampleGrad(GrassNRMSampler, uv, dx, dy); fO = GrassORM.SampleGrad(GrassORMSampler, uv, dx, dy); }
            else if (i == 1) { fBC = DirtBC.SampleGrad(DirtBCSampler, uv, dx, dy); fN = DirtNRM.SampleGrad(DirtNRMSampler, uv, dx, dy); fO = DirtORM.SampleGrad(DirtORMSampler, uv, dx, dy); }
            else if (i == 2) { fBC = RockBC.SampleGrad(RockBCSampler, uv, dx, dy); fN = RockNRM.SampleGrad(RockNRMSampler, uv, dx, dy); fO = RockORM.SampleGrad(RockORMSampler, uv, dx, dy); }
            else { fBC = SnowBC.SampleGrad(SnowBCSampler, uv, dx, dy); fN = SnowNRM.SampleGrad(SnowNRMSampler, uv, dx, dy); fO = SnowORM.SampleGrad(SnowORMSampler, uv, dx, dy); }
        }
        float4 tBC = lerp(fBC, nBC, nearMix);
        float4 tO = lerp(fO, nO, nearMix);
        float3 tn = g.unpackN(lerp(fN, nN, nearMix));
        tn.y = -tn.y;
        float3 topN = normalize(float3(tn.xy + Ng.xy, tn.z * Ng.z));
        if (tri3)
        {
            sBC = lerp(tBC, sBC, triW); sO = lerp(tO, sO, triW); sN.xyz = normalize(lerp(topN, sN.xyz, triW));
        }
        else
        {
            sBC = tBC; sO = tO; sN.xyz = topN;
        }
    }
    if (i == 2)
    {
        // Cliff-scale structure the 4 m texture can't give from 200 m: the rock texture
        // again at MacroTile (three projections), and strata bent by noise, mostly on steep rock.
        float3 mb = 0; float3 mn = 0; float mh = 0;
        [unroll]
        for (int c = 0; c < 3; c++)
        {
            float wc = c == 0 ? tw.x : (c == 1 ? tw.y : tw.z);
            if (wc < 0.02) continue;
            float2 uv = (c == 0 ? Pt.yz : (c == 1 ? Pt.xz : Pt.xy)) / MacroTile + 0.37;
            float2 dx = (c == 0 ? dPx3.yz : (c == 1 ? dPx3.xz : dPx3.xy)) / MacroTile;
            float2 dy = (c == 0 ? dPy3.yz : (c == 1 ? dPy3.xz : dPy3.xy)) / MacroTile;
            mb += RockBC.SampleGrad(RockBCSampler, uv, dx, dy).rgb * wc;
            mh += RockORM.SampleGrad(RockORMSampler, uv, dx, dy).a * wc;
            float3 n3 = g.unpackN(RockNRM.SampleGrad(RockNRMSampler, uv, dx, dy));
            n3.y = -n3.y;
            float3 nn;
            if (c == 0) { float3 q = float3(n3.xy + Ng.yz, abs(n3.z) * Ng.x); nn = q.zxy; }
            else if (c == 1) { float3 q = float3(n3.xy + Ng.xz, abs(n3.z) * Ng.y); nn = q.xzy; }
            else { nn = float3(n3.xy + Ng.xy, abs(n3.z) * Ng.z); }
            mn += nn * wc;
        }
        float lm = dot(mb, 0.333) / max(dot(means[2], 0.333), 0.01);
        // Strata: bands along height, gently bent by noise.
        float sz = P.z / StrataM + (f.fbm(P.xy / 120.0, 2) - 0.5) * 4.0;
        float band = f.vnoise(float2(sz, 0.5)) * 0.65 + f.vnoise(float2(sz * 3.1, 7.5)) * 0.35;
        float strata = lerp(1.0, lerp(0.6, 1.2, smoothstep(0.2, 0.8, band)), triW);
        // Light and dark rock in patches of tens of metres, dark cracks from the macro
        // texture's height, and streaks running down the face (water and lichen stains).
        float tone = lerp(0.72, 1.18, smoothstep(0.4, 0.62, f.fbm(P.xy / 28.0 + P.z / 28.0, 3)));
        float cracks = lerp(0.5, 1.08, smoothstep(0.15, 0.6, mh));
        float2 across = normalize(float2(-Ng.y, Ng.x) + 1e-4);
        float streak = lerp(1.0, lerp(0.78, 1.06, f.vnoise(float2(dot(P.xy, across) / 1.5, P.z / 30.0))), triW);
        sBC.rgb *= lerp(1.0, lm * cracks, MacroAmount) * strata * tone * streak;
        sN.xyz = normalize(Ng + (sN.xyz - Ng) * RockNormal + (normalize(mn) - Ng) * MacroAmount * 2.0);
        sO.r *= lerp(1.0, saturate(0.55 + 0.45 * lm), MacroAmount);
    }
    bc[i] = lerp(sBC.rgb, sBC.rgb * fallback[i] / max(means[i], 0.01), match[i]);
    nw[i] = sN.xyz;
    orm[i] = sO;
    h[i] = sO.a;
}

// Height blend: where layers meet, the higher texture wins, over BlendDepth of height.
float4 hb = h + w * 2.0;
hb = lerp(-10.0, hb, step(0.002, w));
// Farther away the texture heights are too fine to see: blend more softly, no hard patches.
float top = max(max(hb.x, hb.y), max(hb.z, hb.w)) - BlendDepth * (1.0 + min(dist / 60.0, 5.0));
float4 b = max(hb - top, 0.0);
b /= max(dot(b, 1.0), 1e-4);

float3 col = bc[0] * b.x + bc[1] * b.y + bc[2] * b.z + bc[3] * b.w;
float4 o = orm[0] * b.x + orm[1] * b.y + orm[2] * b.z + orm[3] * b.w;
float3 nrm = normalize(nw[0] * b.x + nw[1] * b.y + nw[2] * b.z + nw[3] * b.w);
// Large-scale variation, so no repeat shows across a valley; damp ground by the river.
col *= lerp(0.80, 1.15, macro) * lerp(0.90, 1.08, mid);
col *= 1.0 - 0.3 * cls.a * (1.0 - b.z - b.w);
""" + veg_hlsl("plants") + r"""
col = lerp(oldCol, col, anyTex);
float rough = lerp(oldRough, o.g, anyTex);
AO = lerp(1.0, o.r, anyTex);
NormalWS = normalize(lerp(Ng, nrm, anyTex));
Spec = lerp(0.5, vegSpec, anyTex);
return float4(col, rough);
"""

COVER_HLSL = COMMON_HLSL + r"""
float snowH = saturate((elev - snowLine) / 140.0);
float4 cls = Layers.SampleLevel(LayersSampler, guv, 0);
float4 cov = Cover.SampleLevel(CoverSampler, guv, 0);
float snow = max(snowH, cls.g);
float rock = saturate(max(max(steep, alpine * 0.75), cls.r * (0.45 + 0.55 * mid)));
float bare = saturate(1.0 - 4.0 * snow) * (1.0 - rock);   // nothing grows where snow shows
// Patchy, like the real meadows: noise at 15 m.
float patch = saturate(0.35 + f.fbm(P.xy / 15.0, 3));
return float3(cov.r * bare * patch, cov.g * bare * patch * patch, cov.b * bare * (1.0 - steep));
"""

# Close-up relief (WILD-17): the Displacement output, evaluated by Nanite tessellation at
# each new vertex. The same layer weights, stochastic taps and height blend as the ground
# node, so the stones that rise are the stones the colour shows. 0..1 of the material's
# displacement magnitude, outward only (centre 0); 0 past FadeEnd metres.
RELIEF_HLSL = COMMON_HLSL + TILING_HLSL + r"""
// Distance to the player's camera. Not CameraPositionWS: Nanite evaluates this node for every
// view it rasterises, and in a shadow view that is the shadow's own origin, so the shadows
// would be displaced by a different amount (bands of false self-shadow). The primary view
// is the player's camera in every pass.
float dist = length(DFDemote(GetPrimaryView().WorldCameraOrigin) - WorldPos) / 100.0;
float fade = saturate((FadeEnd - dist) / max(FadeEnd - FadeStart, 0.01));
if (fade <= 0.0)
    return 0.0;
float3 Pt = WSFmodDemote(GetWorldPosition(Parameters), (float3)(WrapM * 100.0)) / 100.0;
Pt.z = P.z;
float4 cls = Layers.SampleLevel(LayersSampler, guv, 0);
""" + WEIGHTS_HLSL + r"""
float4 has;
has.x = step(0.004, dot(GrassBC.SampleLevel(GrassBCSampler, float2(0.5, 0.5), 14).rgb, 1.0));
has.y = step(0.004, dot(DirtBC.SampleLevel(DirtBCSampler, float2(0.5, 0.5), 14).rgb, 1.0));
has.z = step(0.004, dot(RockBC.SampleLevel(RockBCSampler, float2(0.5, 0.5), 14).rgb, 1.0));
has.w = step(0.004, dot(SnowBC.SampleLevel(SnowBCSampler, float2(0.5, 0.5), 14).rgb, 1.0));
float tiles[4] = { TileGrass, TileDirt, TileRock, TileSnow };
float amp[4] = { AmpGrass, AmpDirt, AmpRock, AmpSnow };
float triW = saturate((slope - 0.25) / 0.2);
float3 tw = pow(abs(Ng), 4.0);
tw /= dot(tw, 1.0);
// No derivatives here: pick the mip whose texels are about as far apart as the
// tessellated vertices (r.Nanite.DicingRate, 2 pixels: about 0.002 x distance at 1080p),
// and never finer than the layer's smoothing.
float smoothCm[4] = { SmoothGrass, SmoothDirt, SmoothRock, SmoothSnow };
float4 h = 0.5;
[unroll]
for (int i = 0; i < 4; i++)
{
    if (w[i] < 0.002 || has[i] < 0.5)
        continue;
    float tile = tiles[i];
    float texW, texH, mips;
    if (i == 0) GrassORM.GetDimensions(0, texW, texH, mips);
    else if (i == 1) DirtORM.GetDimensions(0, texW, texH, mips);
    else if (i == 2) RockORM.GetDimensions(0, texW, texH, mips);
    else SnowORM.GetDimensions(0, texW, texH, mips);
    float vertM = max(dist * 0.002, smoothCm[i] / 100.0);
    float hn = 0.5;
    bool tri3 = (i == 2) && triW > 0.0;
    if (!tri3 || triW < 1.0)
    {
        float lod = log2(max(vertM * texW / tile, 1.0));
        float2 uv = Pt.xy / tile;
        float2 o0, o1, o2; float3 bw;
        g.tri(P.xy / tile, o0, o1, o2, bw);
        float3 a;
        if (i == 0) a = float3(GrassORM.SampleLevel(GrassORMSampler, uv + o0, lod).a, GrassORM.SampleLevel(GrassORMSampler, uv + o1, lod).a, GrassORM.SampleLevel(GrassORMSampler, uv + o2, lod).a);
        else if (i == 1) a = float3(DirtORM.SampleLevel(DirtORMSampler, uv + o0, lod).a, DirtORM.SampleLevel(DirtORMSampler, uv + o1, lod).a, DirtORM.SampleLevel(DirtORMSampler, uv + o2, lod).a);
        else if (i == 2) a = float3(RockORM.SampleLevel(RockORMSampler, uv + o0, lod).a, RockORM.SampleLevel(RockORMSampler, uv + o1, lod).a, RockORM.SampleLevel(RockORMSampler, uv + o2, lod).a);
        else a = float3(SnowORM.SampleLevel(SnowORMSampler, uv + o0, lod).a, SnowORM.SampleLevel(SnowORMSampler, uv + o1, lod).a, SnowORM.SampleLevel(SnowORMSampler, uv + o2, lod).a);
        hn = dot(a, g.tapWeights(a, bw, uv, o0, o1, o2));
    }
    if (tri3)
    {
        // Rock seen from the side: the triplanar projections, as in the ground node.
        float lod = log2(max(vertM * texW / TriTile, 1.0));
        float ht = 0.0;
        [unroll]
        for (int c = 0; c < 3; c++)
        {
            float wc = c == 0 ? tw.x : (c == 1 ? tw.y : tw.z);
            float2 uv = (c == 0 ? Pt.yz : (c == 1 ? Pt.xz : Pt.xy)) / TriTile;
            ht += RockORM.SampleLevel(RockORMSampler, uv, lod).a * wc;
        }
        hn = lerp(hn, ht, triW);
    }
    h[i] = hn;
}
// The ground node's height blend: where layers meet, the higher texture wins.
float4 hb = h + w * 2.0;
hb = lerp(-10.0, hb, step(0.002, w));
float top = max(max(hb.x, hb.y), max(hb.z, hb.w)) - BlendDepth * (1.0 + min(dist / 60.0, 5.0));
float4 b = max(hb - top, 0.0);
b /= max(dot(b, 1.0), 1e-4);
float4 hAmp = h * float4(amp[0], amp[1], amp[2], amp[3]) * has;
return dot(b, hAmp) * fade;
"""


def relief_pixels(relief_cm, depth_m, view_height=1080, fov_deg=90.0, max_pixels_per_edge=4.0):
    """The size Nanite gives relief_cm of displacement at depth_m, for the material's
    displacement fade: pixels at that depth over r.Nanite.MaxPixelsPerEdge
    (Config/DefaultEngine.ini), as Nanite's LOD scale counts them."""
    pixels_per_cm_at_1cm = 0.5 * view_height * (16.0 / 9.0) / math.tan(math.radians(fov_deg) / 2.0)
    return relief_cm * pixels_per_cm_at_1cm / max_pixels_per_edge / (depth_m * 100.0)


def texture_param(mat, name, tex, sampler_type, x, y, shared_wrap=True):
    e = mel.create_material_expression(mat, unreal.MaterialExpressionTextureObjectParameter, x, y)
    e.set_editor_property("parameter_name", name)
    e.set_editor_property("texture", tex)
    e.set_editor_property("sampler_type", sampler_type)
    e.set_editor_property("sampler_source", unreal.SamplerSourceMode.SSM_WRAP_WORLD_GROUP_SETTINGS if shared_wrap
                          else unreal.SamplerSourceMode.SSM_CLAMP_WORLD_GROUP_SETTINGS)
    return e


def scalar_param(mat, name, value, x, y):
    e = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, x, y)
    e.set_editor_property("parameter_name", name)
    e.set_editor_property("default_value", value)
    return e


def custom_node(mat, desc, code, output_type, inputs, extra_outputs, x, y):
    c = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, x, y)
    c.set_editor_property("code", code)
    c.set_editor_property("description", desc)
    c.set_editor_property("output_type", output_type)
    cis = []
    for name in inputs:
        ci = unreal.CustomInput()
        ci.set_editor_property("input_name", name)
        cis.append(ci)
    c.set_editor_property("inputs", cis)
    outs = []
    for name, t in extra_outputs:
        co = unreal.CustomOutput()
        co.set_editor_property("output_name", name)
        co.set_editor_property("output_type", t)
        outs.append(co)
    c.set_editor_property("additional_outputs", outs)
    return c


def mask(mat, src, out_name, channels, x, y):
    m = mel.create_material_expression(mat, unreal.MaterialExpressionComponentMask, x, y)
    for ch in "rgba":
        m.set_editor_property(ch, ch in channels)
    mel.connect_material_expressions(src, out_name, m, "")
    return m


def build_material(ref_elev_m, ground_maps, grass_types):
    """M_TetonTerrain with plain defaults for every Fab texture (see the module docstring)."""
    for tile in list(TILE_M.values()) + [t * FAR_TILE_SCALE for t in TILE_M.values()] + [TRIPLANAR_TILE_M, MACRO_TILE_M]:
        if abs(UV_WRAP_M / tile - round(UV_WRAP_M / tile)) > 1e-6:
            raise ValueError(f"UV_WRAP_M {UV_WRAP_M} m is not a whole number of {tile} m tiles")
    path = f"{TERRAIN_DIR}/{MATERIAL_NAME}"
    if eal.does_asset_exist(path):
        mat = unreal.load_asset(path)
        # One delete_all_material_expressions call leaves about half of them (UE 5.8).
        for _ in range(32):
            if mel.get_num_material_expressions(mat) == 0:
                break
            mel.delete_all_material_expressions(mat)
        if mel.get_num_material_expressions(mat):
            raise RuntimeError(f"could not clear {path}")
    else:
        mat = assets.create_asset(MATERIAL_NAME, TERRAIN_DIR, unreal.Material, unreal.MaterialFactoryNew())
    mat.set_editor_property("tangent_space_normal", False)

    black = unreal.load_asset("/Engine/EngineResources/Black")
    flat = unreal.load_asset("/Engine/EngineMaterials/FlatNormal")
    masks = default_masks_texture()
    st = unreal.MaterialSamplerType
    sources = {
        "WorldPos": mel.create_material_expression(mat, unreal.MaterialExpressionWorldPosition, -1600, -400),
        "N": mel.create_material_expression(mat, unreal.MaterialExpressionVertexNormalWS, -1600, -300),
        "CamPos": mel.create_material_expression(mat, unreal.MaterialExpressionCameraPositionWS, -1600, -200),
        "RefElev": scalar_param(mat, "RefElevM", ref_elev_m, -1600, -100),
        "GroundOriginX": scalar_param(mat, "GroundOriginX", GROUND_ORIGIN_CM[0], -1600, 0),
        "GroundOriginY": scalar_param(mat, "GroundOriginY", GROUND_ORIGIN_CM[1], -1600, 100),
        "GroundSize": scalar_param(mat, "GroundSize", GROUND_SIZE_CM, -1600, 200),
        "Layers": texture_param(mat, "GroundLayers", ground_maps["layers"], st.SAMPLERTYPE_LINEAR_COLOR, -1600, 300, False),
        "Cover": texture_param(mat, "GroundCover", ground_maps["cover"], st.SAMPLERTYPE_LINEAR_COLOR, -1600, 400, False),
        "NearEnd": scalar_param(mat, "NearEndM", NEAR_END_M, -1600, 500),
        "NearFade": scalar_param(mat, "NearFadeM", NEAR_FADE_M, -1600, 600),
        "FarScale": scalar_param(mat, "FarTileScale", FAR_TILE_SCALE, -1600, 700),
        "TriTile": scalar_param(mat, "TriplanarTileM", TRIPLANAR_TILE_M, -1600, 800),
        "MacroTile": scalar_param(mat, "RockMacroTileM", MACRO_TILE_M, -1800, 500),
        "WrapM": scalar_param(mat, "UVWrapM", UV_WRAP_M, -1800, 400),
        "MacroAmount": scalar_param(mat, "RockMacroAmount", MACRO_AMOUNT, -1800, 600),
        "StrataM": scalar_param(mat, "RockStrataM", STRATA_M, -1800, 700),
        "RockNormal": scalar_param(mat, "RockNormalStrength", ROCK_NORMAL, -1800, 800),
        "BlendDepth": scalar_param(mat, "HeightBlendDepth", 0.25, -1600, 900),
        "ColourMatch": scalar_param(mat, "ColourMatch", COLOUR_MATCH, -1800, 900),
    }
    y = 1000
    for layer in LAYERS:
        cap = layer.capitalize()
        sources[f"Tile{cap}"] = scalar_param(mat, f"{cap}TileM", TILE_M[layer], -1600, y)
        sources[f"{cap}BC"] = texture_param(mat, f"{cap}_BC", black, st.SAMPLERTYPE_COLOR, -1600, y + 100)
        sources[f"{cap}NRM"] = texture_param(mat, f"{cap}_NRM", flat, st.SAMPLERTYPE_NORMAL, -1600, y + 200)
        sources[f"{cap}ORM"] = texture_param(mat, f"{cap}_ORM", masks, st.SAMPLERTYPE_MASKS, -1600, y + 300)
        y += 400

    ground_inputs = ["WorldPos", "N", "CamPos", "RefElev", "GroundOriginX", "GroundOriginY", "GroundSize", "Layers",
                     "Cover", "NearEnd", "NearFade", "FarScale", "TriTile", "MacroTile", "WrapM", "MacroAmount", "StrataM",
                     "RockNormal", "BlendDepth", "ColourMatch"]
    for layer in LAYERS:
        cap = layer.capitalize()
        ground_inputs += [f"Tile{cap}", f"{cap}BC", f"{cap}NRM", f"{cap}ORM"]
    ground = custom_node(mat, "TetonGround", GROUND_HLSL, unreal.CustomMaterialOutputType.CMOT_FLOAT4, ground_inputs,
                         [("NormalWS", unreal.CustomMaterialOutputType.CMOT_FLOAT3),
                          ("AO", unreal.CustomMaterialOutputType.CMOT_FLOAT1),
                          ("Spec", unreal.CustomMaterialOutputType.CMOT_FLOAT1)], -900, 0)
    for name in ground_inputs:
        mel.connect_material_expressions(sources[name], "", ground, name)
    mel.connect_material_property(mask(mat, ground, "", "rgb", -500, 0), "", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(mask(mat, ground, "", "a", -500, 150), "", unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(ground, "NormalWS", unreal.MaterialProperty.MP_NORMAL)
    mel.connect_material_property(ground, "AO", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
    mel.connect_material_property(ground, "Spec", unreal.MaterialProperty.MP_SPECULAR)

    cover_inputs = ["WorldPos", "N", "RefElev", "GroundOriginX", "GroundOriginY", "GroundSize", "Layers", "Cover"]
    cover = custom_node(mat, "TetonGroundCover", COVER_HLSL, unreal.CustomMaterialOutputType.CMOT_FLOAT3, cover_inputs,
                        [], -900, 900)
    for name in cover_inputs:
        mel.connect_material_expressions(sources[name], "", cover, name)
    out = mel.create_material_expression(mat, unreal.MaterialExpressionLandscapeGrassOutput, -300, 900)
    gins = []
    for kind in GRASS_KINDS:
        gi = unreal.GrassInput()
        gi.set_editor_property("name", kind)
        gi.set_editor_property("grass_type", grass_types[kind])
        gins.append(gi)
    out.set_editor_property("grass_types", gins)
    for i, kind in enumerate(GRASS_KINDS):
        mel.connect_material_expressions(mask(mat, cover, "", "rgb"[i], -500, 900 + 120 * i), "", out, kind)

    # Relief (WILD-17): Nanite tessellation displaced by the layers' texture heights.
    relief_max = max(RELIEF_CM.values())
    sources["FadeStart"] = scalar_param(mat, "ReliefFadeStartM", RELIEF_FADE_M[0], -1800, 1000)
    sources["FadeEnd"] = scalar_param(mat, "ReliefFadeEndM", RELIEF_FADE_M[1], -1800, 1100)
    y = 1200
    for layer in LAYERS:
        cap = layer.capitalize()
        # Each layer's relief as a share of the material's displacement magnitude.
        sources[f"Amp{cap}"] = scalar_param(mat, f"{cap}Relief", RELIEF_CM[layer] / relief_max, -1800, y)
        sources[f"Smooth{cap}"] = scalar_param(mat, f"{cap}ReliefSmoothCm", RELIEF_SMOOTH_CM[layer], -2000, y)
        y += 100
    relief_inputs = ["WorldPos", "N", "RefElev", "GroundOriginX", "GroundOriginY", "GroundSize", "Layers",
                     "WrapM", "TriTile", "BlendDepth", "FadeStart", "FadeEnd"]
    for layer in LAYERS:
        cap = layer.capitalize()
        relief_inputs += [f"Tile{cap}", f"{cap}BC", f"{cap}ORM", f"Amp{cap}", f"Smooth{cap}"]
    relief = custom_node(mat, "TetonRelief", RELIEF_HLSL, unreal.CustomMaterialOutputType.CMOT_FLOAT1, relief_inputs,
                         [], -900, 1300)
    for name in relief_inputs:
        mel.connect_material_expressions(sources[name], "", relief, name)
    if not unreal.WildernessBuildLibrary.connect_material_displacement(relief, ""):
        raise RuntimeError("could not connect the relief node to Displacement")
    mat.set_editor_property("enable_tessellation", True)
    # The game draws the whole Nanite landscape with MI_TetonTerrain itself, not each
    # component's own instance (UWildernessNaniteLandscape), so it needs Nanite shaders.
    mat.set_editor_property("used_with_nanite", True)
    # Centre 0: the texture heights only raise the ground, so where the relief fades out
    # (and on clusters Nanite draws without tessellation) the surface is exactly the terrain.
    # The magnitude is in the landscape mesh's units: divided by its Z scale, flat ground
    # rises by up to relief_max cm (see LANDSCAPE_SCALE_Z).
    mat.set_editor_property("displacement_scaling",
                            unreal.DisplacementScaling(magnitude=relief_max / LANDSCAPE_SCALE_Z, center=0.0))
    mat.set_editor_property("enable_displacement_fade", True)
    mat.set_editor_property("displacement_fade_range", unreal.DisplacementFadeRange(
        start_size_pixels=relief_pixels(relief_max, RELIEF_TESS_END_M[0]),
        end_size_pixels=relief_pixels(relief_max, RELIEF_TESS_END_M[1])))

    mel.recompile_material(mat)
    stats = mel.get_statistics(mat)
    log(f"{MATERIAL_NAME}: {stats.num_pixel_shader_instructions} pixel shader instructions, "
        f"{stats.num_samplers} samplers")
    if stats.num_pixel_shader_instructions <= 0:
        raise RuntimeError(f"{MATERIAL_NAME} did not compile; see LogMaterial / LogShaderCompilers above")
    eal.save_loaded_asset(mat)
    return mat


def build_instance(mat, textures):
    """MI_TetonTerrain: M_TetonTerrain with the Fab texture sets this checkout has."""
    path = f"{TERRAIN_DIR}/{INSTANCE_NAME}"
    if eal.does_asset_exist(path):
        mi = unreal.load_asset(path)
    else:
        mi = assets.create_asset(INSTANCE_NAME, TERRAIN_DIR, unreal.MaterialInstanceConstant,
                                 unreal.MaterialInstanceConstantFactoryNew())
    mi.set_editor_property("parent", mat)
    mel.clear_all_material_instance_parameters(mi)
    for layer, texs in textures.items():
        if not all(texs):
            continue
        cap = layer.capitalize()
        for suffix, tex in zip(("BC", "NRM", "ORM"), texs):
            mel.set_material_instance_texture_parameter_value(mi, f"{cap}_{suffix}", tex)
    mel.update_material_instance(mi)
    eal.save_loaded_asset(mi)
    return mi


def assign(material):
    """Give every landscape in the open map the material."""
    sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    landscapes = [a for a in sub.get_all_level_actors() if isinstance(a, unreal.Landscape)]
    if not landscapes:
        raise RuntimeError("no landscape in the open map")
    for ls in landscapes:
        ls.set_editor_property("landscape_material", material)
    proxies = [a for a in sub.get_all_level_actors() if isinstance(a, unreal.LandscapeProxy)]
    log(f"landscape material {material.get_name()} on {len(landscapes)} landscape(s), {len(proxies)} proxies")
    for ls in landscapes:
        enable_nanite(ls)
        # Maps imported before WILD-8 stored the heightmap's absolute path (a home folder).
        if not unreal.WildernessBuildLibrary.make_landscape_reimport_path_relative(ls):
            raise RuntimeError(f"could not set the re-import path of {ls.get_actor_label()}")


def enable_nanite(landscape):
    """Render the landscape through Nanite (the relief needs Nanite tessellation) and build
    its Nanite meshes now, from landscape LOD NANITE_LOD."""
    built = unreal.WildernessBuildLibrary.set_landscape_nanite(landscape, True, NANITE_LOD, NANITE_SKIRT_DEPTH)
    if built <= 0:
        raise RuntimeError(f"Nanite build failed or incomplete for {landscape.get_actor_label()} (see the log)")
    log(f"Nanite on {landscape.get_actor_label()} (LOD {NANITE_LOD}): {built} proxies built")


def build(ref_elev_m, assign_to_map=True):
    """Everything in the module docstring; returns the material instance."""
    unreal.AssetRegistryHelpers.get_asset_registry().wait_for_completion()
    table = nature_assets.load()
    import_snow(table)
    maps = import_ground_maps()
    textures = layer_textures(table)
    grass = build_grass_types(table)
    mat = build_material(ref_elev_m, maps, grass)
    mi = build_instance(mat, textures)
    if assign_to_map:
        assign(mi)
    return mi


def main():
    """Rebuild the ground of the saved map GROUND_MAP (default the Tetons) and save it."""
    sys.path.insert(0, os.path.join(PROJECT, "Tools"))
    import build_nature
    map_path = os.environ.get("GROUND_MAP", "/Game/Maps/Tetons")
    with open(os.path.join(PROJECT, "SourceData", "generated", "teton_terrain.json")) as fh:
        meta = json.load(fh)
    if not unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).load_level(map_path):
        raise RuntimeError(f"could not open {map_path}")
    build(meta["ref_elev_m"])
    if not build_nature.save_own_packages(map_path):
        raise RuntimeError("save failed")
    log(f"saved {map_path}")


if __name__ == "__main__":
    main()
    unreal.WildernessBuildLibrary.quit_editor_now()
