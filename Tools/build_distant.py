"""The distant terrain around the playable map, and the walls at its edge (WILD-18).

Run in the editor with the map open (build_tetons.py calls build(); Tools/build_distant.sh
runs main() on a saved map, about 1 min). Tools/distant_mesh.py must have written
Saved/Distant/distant_mesh.bin first.

What it makes:
- /Game/Terrain/M_DistantTerrain: the distant terrain's material. One HLSL node mixes the
  plain colours the terrain material matches its textures to (grass, soil, rock, snow) by
  the layer weights the mesh carries in UV channels 1-3 (averages of the terrain material's
  own rules, see distant_mesh.py and UWildernessBuildLibrary::BuildDistantTerrainMesh). It
  adds what the playable map's trees and lakes look like from afar: a dark canopy over the
  forest share, in patches (past the band of real trees beyond the edge only, WILD-24: it
  fades in where they thin out, TreeBandM and TreeFadeM), and still dark water where the
  lake share says so. Within
  NEAR_BAND_M of the camera a second node draws the terrain material's own textured ground
  (build_ground.GROUND_HLSL, with the mesh's weights instead of the class map) and fades it
  into the plain colours, so the ground past the wall continues the ground before it.
- /Game/Terrain/MI_DistantTerrain: the material with the terrain's texture sets, the same
  ones MI_TetonTerrain gets (Tools/nature_assets.json; Fab content, so like MI_TetonTerrain
  it stays out of git). Without them the band is plain colour.
- /Game/Terrain/SM_DistantTerrain: the mesh (Nanite, no collision; built in C++ by
  UWildernessBuildLibrary::BuildDistantTerrainMesh), rebuilt in place if it exists.
- /Game/Terrain/DA_EdgeCover: the ground past the edge that UWildernessEdgeCover grows
  grass, wildflowers and sagebrush on at run time (WILD-24; from Saved/Distant/edge_cover.bin,
  also written by distant_mesh.py; built in C++ by UWildernessBuildLibrary::BuildEdgeCoverData).
- DistantTerrain: a static mesh actor showing it (folder Distant, tag WildernessDistant),
  always loaded, out of ray tracing, the distance fields and Lumen's scene.
- The height fog: its density and height falloff (FOG_DENSITY, FOG_HEIGHT_FALLOFF), applied out
  to FOG_CUTOFF_M only, at most FOG_MAX_OPACITY (see there).
- MapEdge_North / _East / _South / _West: blocking volumes (tag WildernessMapEdge), WALL_M
  thick, whose inner faces are the playable map's edges, from below the lowest ground to
  far above the highest. The player cannot step off the landscape onto the distant mesh.
"""

import json
import os
import sys

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
sys.path.insert(0, os.path.join(PROJECT, "Tools"))
import build_ground  # noqa: E402
import nature_assets  # noqa: E402

TERRAIN_DIR = "/Game/Terrain"
MATERIAL_NAME = "M_DistantTerrain"
INSTANCE_NAME = "MI_DistantTerrain"
MESH_PATH = "/Game/Terrain/SM_DistantTerrain"
MESH_FILE = os.path.join(PROJECT, "Saved", "Distant", "distant_mesh.bin")
EDGE_COVER_PATH = "/Game/Terrain/DA_EdgeCover"
EDGE_COVER_FILE = os.path.join(PROJECT, "Saved", "Distant", "edge_cover.bin")
TAG = "WildernessDistant"
EDGE_TAG = "WildernessMapEdge"
FOLDER = "Distant"
# The walls: thickness outward from the map edge, and how far below the lowest and above
# the highest ground they reach.
WALL_M = 100.0
WALL_BELOW_M = 100.0
WALL_ABOVE_M = 1000.0
# Whether the distant terrain casts shadows (see docs/HANDOFF.md, "Distant terrain").
CAST_SHADOWS = True
# The height fog (build_tetons.build_sky) is applied out to FOG_CUTOFF_M only, past the
# distant terrain's furthest corner (300 km * sqrt 2), so it no longer paints the sky below
# the horizontal: unlimited, it drew a dark blue band there, between the eye level and the
# horizon of the curved ground. FOG_MAX_OPACITY lets a little of the far land and its
# aerial perspective show through the fog, which is darker than the sky at the horizon.
FOG_CUTOFF_M = 450000.0
FOG_MAX_OPACITY = 0.8
# The fog's density and height falloff (WILD-24; were 0.0015 and 0.05, which washed the
# land 5-40 km away from the peaks out to a pale grey, so its forests did not show).
FOG_DENSITY = 0.0003
FOG_HEIGHT_FALLOFF = 0.05
# The sky atmosphere's aerial perspective (WILD-24; was the default 1.0): most of the haze
# over the land seen from the peaks. At 1.0 it turned the ground 5-20 km away an even
# blue-grey; at this scale the forests show through it as dark patches.
AERIAL_PERSPECTIVE_SCALE = 0.25
# The textured ground (see the module docstring): full out to the first view distance (m),
# faded into the plain colours by the second, and not sampled past it.
NEAR_BAND_M = (1000.0, 3000.0)
# The mesh's vertices sit lower by the Earth's curvature (distant_mesh.curvature_drop_m);
# the material adds the drop back to get each point's true elevation.
EARTH_RADIUS_M = 6360000.0

# Colours and amounts of the material (linear), set as parameters.
PARAMS = {
    # The forest canopy seen from afar (the merged pine impostors over dark duff).
    "CanopyColourR": 0.030, "CanopyColourG": 0.040, "CanopyColourB": 0.022,
    "CanopyAmount": 1.0,
    # Rock: the terrain material darkens its rock texture with strata, cracks and streaks.
    "RockTone": 0.8,
    # Lakes: dark, smooth water.
    "WaterColourR": 0.012, "WaterColourG": 0.022, "WaterColourB": 0.030,
    "WaterRoughness": 0.06,
    # The trees past the edge (WILD-24): real trees stand out to TreeBandM past it and thin
    # out over its last TreeFadeM, where the canopy colour fades in (nature_placement.BAND_M
    # and TREE_FADE_M; Tools/test_nature_placement.py checks they agree).
    "TreeBandM": 2540.0, "TreeFadeM": 800.0,
    # The specular of the ground under the trees (the forest share; 0.5 elsewhere). The mesh is
    # out of the distance fields and Lumen's scene (place_terrain), so Lumen's rays from it
    # miss the ground around it and its reflections show the sky: under trees, where the
    # rays rarely reach the screen-space ground, the dark duff turned pale grey-lavender.
    # Less specular keeps it the colour of the duff inside the map.
    "GroundSpecular": 0.1,
    # Noise finer than a pixel shimmers: the 40 m noise fades out over this view distance (m).
    "MidFadeStartM": 6000.0, "MidFadeEndM": 15000.0,
}

mel = unreal.MaterialEditingLibrary
eal = unreal.EditorAssetLibrary
assets = unreal.AssetToolsHelpers.get_asset_tools()

# The elevation the material's rules see: the mesh's height plus the Earth-curvature drop
# distant_mesh.py took off it outside the playable square (EdgeHalf, m).
TRUE_ELEV = ("float elev = P.z + RefElev + dot(max(abs(P.xy) - EdgeHalf, 0.0), max(abs(P.xy) - EdgeHalf, 0.0))"
             " / (2.0 * EarthRadius);")
COMMON_ELEV = "float elev = P.z + RefElev;"

DISTANT_HLSL = build_ground.COMMON_HLSL.replace(COMMON_ELEV, TRUE_ELEV) + r"""
float dist = length(CamPos - WorldPos) / 100.0;
mid = lerp(mid, 0.5, saturate((dist - MidFadeStart) / max(MidFadeEnd - MidFadeStart, 1.0)));
// The layer weights (x grass, y dirt, z rock, w snow) and the forest and lake shares, as
// distant_mesh.py averaged them from the terrain material's rules on the playable map.
float4 w = float4(UV2.x, UV2.y, UV3.x, UV3.y);
w /= max(dot(w, 1.0), 1e-3);
float forest = UV1.y;
float water = saturate(UV1.x);
// The terrain material's plain colours (its textures are matched to them), without the
// 1.7 m noise, which only shimmers from afar.
float green = saturate((mid - 0.45) / 0.2) * saturate((2350.0 - elev) / 300.0 + 0.6);
float3 sage = float3(0.16, 0.17, 0.11);
float3 meadow = float3(0.07, 0.11, 0.035);
float3 dirtCol = float3(0.15, 0.12, 0.08);
float3 soilCol = float3(0.14, 0.125, 0.095);
float3 groundCol = lerp(sage, meadow, green * 0.8);
groundCol = lerp(groundCol, dirtCol, 0.1);
float3 rockCol = lerp(float3(0.12, 0.115, 0.11), float3(0.24, 0.23, 0.21), mid) * RockTone;
float3 snowCol = float3(0.80, 0.83, 0.88);
float3 duffCol = float3(0.036, 0.020, 0.009) * 0.92;
float3 grassC = lerp(groundCol, duffCol * 1.3, forest * 0.6);
float3 dirtC = lerp(soilCol, duffCol, forest);
float3 col = grassC * w.x + dirtC * w.y + rockCol * w.z + snowCol * w.w;
float rough = 0.95 * (w.x + w.y) + 0.85 * w.z + 0.55 * w.w;
col *= lerp(0.80, 1.15, macro) * lerp(0.90, 1.08, mid);
""" + build_ground.veg_hlsl("float3(UV0.x, 0.0, UV0.y)", fade=False) + r"""
// The trees: a canopy over the forest share, in stands a few hundred metres across. The
// share is an average over the vertex's ground (WILD-24: from the land cover; 0.7-0.95 where
// the land cover is forest, about 0.45 on aspen and under 0.25 on sagebrush and meadow), so a
// forest is dark all over, aspen half and open ground has a scatter of stands. Forest on
// steep, rocky slopes stays dark too: only snow hides it.
float stands = f.fbm(P.xy / 350.0, 3);
float canopy = saturate((forest - 0.25) * 2.5 + (stands - 0.5) * 0.8) * (1.0 - 0.5 * w.z) * (1.0 - w.w);
// Not where real trees stand past the edge: the canopy fades in as they thin out.
float pastEdge = max(abs(P.x), abs(P.y)) - EdgeHalf;
canopy *= saturate((pastEdge - (TreeBand - TreeFade)) / max(TreeFade, 1.0));
float3 canopyCol = float3(CanopyR, CanopyG, CanopyB) * lerp(0.75, 1.2, macro);
col = lerp(col, canopyCol, canopy * CanopyAmount);
rough = lerp(rough, 0.9, canopy);
// Lakes.
col = lerp(col, float3(WaterR, WaterG, WaterB), water);
rough = lerp(rough, WaterRough, water);
return float4(col, rough);
"""


def near_hlsl():
    """The terrain material's ground node (build_ground.GROUND_HLSL) for the band near the
    camera: the mesh's averaged weights and forest share instead of the class map, no
    texture taps past NEAR_BAND_M, lakes, and the fade into FarCol (the plain colours)."""
    src = build_ground.GROUND_HLSL
    for needle in (COMMON_ELEV, build_ground.WEIGHTS_HLSL, "// SampleGrad, not Sample",
                   "if (w[i] < 0.002 || has[i] < 0.5)", "return float4(col, rough);\n"):
        if src.count(needle) != 1:
            raise RuntimeError(f"build_ground.GROUND_HLSL changed: {needle[:40]!r} is not there exactly once")
    a = src.index("// SampleGrad, not Sample")
    b = src.index(build_ground.WEIGHTS_HLSL) + len(build_ground.WEIGHTS_HLSL)
    weights = r"""
// The weights and forest share distant_mesh.py averaged from the class map's rules.
float4 cls = 0.0;
float forest = UV1.y;
float3 plants = float3(UV0.x, 0.0, UV0.y);
float patchy = f.fbm(P.xy / 8.0, 3);
float snowH = saturate((elev - snowLine) / 140.0);
float snowFlat = saturate((flatness - 0.50 + (mid - 0.5) * 0.2) / 0.15);
float4 w = float4(UV2.x, UV2.y, UV3.x, UV3.y);
w /= max(dot(w, 1.0), 1e-3);
float nearBand = saturate((NearBandEnd - dist) / max(NearBandEnd - NearBandStart, 1.0));
"""
    src = src[:a] + weights + src[b:]
    # Past the band nothing here is needed: return the plain colours before any noise.
    v = build_ground.VEG
    src = f"""// Less specular under the trees (see GroundSpecular in PARAMS) and where plants cover the
// ground (build_ground.VEG; from afar they are always past their draw distance).
float vegFar = saturate(2.0 * (UV0.x * {v["grass_weight"]:.3f} + UV0.y * {v["sage_weight"]:.3f}));
float farSpec = lerp(min(lerp(0.5, {v["specular"]:.3f}, vegFar), lerp(0.5, GroundSpecular, saturate(UV1.y))), 0.5, saturate(UV1.x));
Spec = farSpec;
""" + r"""if (length(CamPos - WorldPos) / 100.0 >= NearBandEnd)
{
    NormalWS = normalize(N);
    AO = 1.0;
    return FarCol;
}
""" + src
    src = src.replace(COMMON_ELEV, TRUE_ELEV)
    src = src.replace("if (w[i] < 0.002 || has[i] < 0.5)", "if (w[i] < 0.002 || has[i] < 0.5 || nearBand <= 0.0)")
    return src.replace("return float4(col, rough);\n", r"""float water = saturate(UV1.x);
// Fades to the far value by NearBandEnd, like the colour (no sheen ring at the band's end).
Spec = lerp(farSpec, lerp(min(Spec, lerp(0.5, GroundSpecular, saturate(forest))), 0.5, water), nearBand);
col = lerp(col, float3(WaterR, WaterG, WaterB), water);
rough = lerp(rough, WaterRough, water);
NormalWS = normalize(lerp(Ng, NormalWS, nearBand * (1.0 - water)));
AO = lerp(1.0, AO, nearBand);
return float4(lerp(FarCol.rgb, col, nearBand), lerp(FarCol.a, rough, nearBand));
""")


def log(msg):
    unreal.log(f"Wilderness distant: {msg}")


def build_material(meta):
    path = f"{TERRAIN_DIR}/{MATERIAL_NAME}"
    if eal.does_asset_exist(path):
        mat = unreal.load_asset(path)
        for _ in range(32):
            if mel.get_num_material_expressions(mat) == 0:
                break
            mel.delete_all_material_expressions(mat)
        if mel.get_num_material_expressions(mat):
            raise RuntimeError(f"could not clear {path}")
    else:
        mat = assets.create_asset(MATERIAL_NAME, TERRAIN_DIR, unreal.Material, unreal.MaterialFactoryNew())
    mat.set_editor_property("tangent_space_normal", False)
    sp = build_ground.scalar_param
    bg = build_ground
    st = unreal.MaterialSamplerType
    uvs = []
    for i in (1, 2, 3, 0):
        uv = mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -2000, 200 + 100 * i)
        uv.set_editor_property("coordinate_index", i)
        uvs.append(uv)
    sources = {
        "WorldPos": mel.create_material_expression(mat, unreal.MaterialExpressionWorldPosition, -2000, -400),
        "N": mel.create_material_expression(mat, unreal.MaterialExpressionVertexNormalWS, -2000, -300),
        "CamPos": mel.create_material_expression(mat, unreal.MaterialExpressionCameraPositionWS, -2000, -200),
        "RefElev": sp(mat, "RefElevM", meta["ref_elev_m"], -2000, -100),
        # Read by the shared code (the class texture's UV), unused here.
        "GroundOriginX": sp(mat, "GroundOriginX", 0.0, -2000, 0),
        "GroundOriginY": sp(mat, "GroundOriginY", 0.0, -2000, 100),
        "GroundSize": sp(mat, "GroundSize", 1.0, -2000, 200),
        "UV1": uvs[0], "UV2": uvs[1], "UV3": uvs[2], "UV0": uvs[3],
        "EdgeHalf": sp(mat, "EdgeHalfM", meta["size_m"] / 2.0, -2000, 600),
        "EarthRadius": sp(mat, "EarthRadiusM", EARTH_RADIUS_M, -2000, 700),
    }
    names = {"CanopyR": "CanopyColourR", "CanopyG": "CanopyColourG", "CanopyB": "CanopyColourB",
             "CanopyAmount": "CanopyAmount", "RockTone": "RockTone", "WaterR": "WaterColourR",
             "WaterG": "WaterColourG", "WaterB": "WaterColourB", "WaterRough": "WaterRoughness",
             "MidFadeStart": "MidFadeStartM", "MidFadeEnd": "MidFadeEndM",
             "TreeBand": "TreeBandM", "TreeFade": "TreeFadeM"}
    y = 800
    for pin, param in names.items():
        sources[pin] = sp(mat, param, PARAMS[param], -2200, y)
        y += 100
    far_inputs = ["WorldPos", "N", "CamPos", "RefElev", "GroundOriginX", "GroundOriginY", "GroundSize",
                  "UV1", "UV2", "UV3", "UV0", "EdgeHalf", "EarthRadius"] + list(names)
    far = build_ground.custom_node(mat, "DistantTerrain", DISTANT_HLSL, unreal.CustomMaterialOutputType.CMOT_FLOAT4,
                                   far_inputs, [], -1200, 0)
    for pin in far_inputs:
        mel.connect_material_expressions(sources[pin], "", far, pin)

    # The textured band: the terrain material's ground node and its parameters.
    black = unreal.load_asset("/Engine/EngineResources/Black")
    flat = unreal.load_asset("/Engine/EngineMaterials/FlatNormal")
    sources.update({
        "FarCol": far,
        "NearBandStart": sp(mat, "NearBandStartM", NEAR_BAND_M[0], -2400, 0),
        "NearBandEnd": sp(mat, "NearBandEndM", NEAR_BAND_M[1], -2400, 100),
        "NearEnd": sp(mat, "NearEndM", bg.NEAR_END_M, -2400, 200),
        "NearFade": sp(mat, "NearFadeM", bg.NEAR_FADE_M, -2400, 300),
        "FarScale": sp(mat, "FarTileScale", bg.FAR_TILE_SCALE, -2400, 400),
        "TriTile": sp(mat, "TriplanarTileM", bg.TRIPLANAR_TILE_M, -2400, 500),
        "MacroTile": sp(mat, "RockMacroTileM", bg.MACRO_TILE_M, -2400, 600),
        "WrapM": sp(mat, "UVWrapM", bg.UV_WRAP_M, -2400, 700),
        "MacroAmount": sp(mat, "RockMacroAmount", bg.MACRO_AMOUNT, -2400, 800),
        "StrataM": sp(mat, "RockStrataM", bg.STRATA_M, -2400, 900),
        "RockNormal": sp(mat, "RockNormalStrength", bg.ROCK_NORMAL, -2400, 1000),
        "BlendDepth": sp(mat, "HeightBlendDepth", 0.25, -2400, 1100),
        "ColourMatch": sp(mat, "ColourMatch", bg.COLOUR_MATCH, -2400, 1200),
        "GroundSpecular": sp(mat, "GroundSpecular", PARAMS["GroundSpecular"], -2600, 0),
    })
    near_inputs = ["WorldPos", "N", "CamPos", "RefElev", "GroundOriginX", "GroundOriginY", "GroundSize",
                   "UV1", "UV2", "UV3", "UV0", "EdgeHalf", "EarthRadius", "FarCol", "NearBandStart", "NearBandEnd",
                   "NearEnd", "NearFade", "FarScale", "TriTile", "MacroTile", "WrapM", "MacroAmount", "StrataM",
                   "RockNormal", "BlendDepth", "ColourMatch", "WaterR", "WaterG", "WaterB", "WaterRough",
                   "GroundSpecular"]
    y = 1300
    for layer in bg.LAYERS:
        cap = layer.capitalize()
        sources[f"Tile{cap}"] = sp(mat, f"{cap}TileM", bg.TILE_M[layer], -2400, y)
        sources[f"{cap}BC"] = bg.texture_param(mat, f"{cap}_BC", black, st.SAMPLERTYPE_COLOR, -2400, y + 100)
        sources[f"{cap}NRM"] = bg.texture_param(mat, f"{cap}_NRM", flat, st.SAMPLERTYPE_NORMAL, -2400, y + 200)
        sources[f"{cap}ORM"] = bg.texture_param(mat, f"{cap}_ORM", bg.default_masks_texture(), st.SAMPLERTYPE_MASKS,
                                                -2400, y + 300)
        near_inputs += [f"Tile{cap}", f"{cap}BC", f"{cap}NRM", f"{cap}ORM"]
        y += 400
    near = build_ground.custom_node(mat, "DistantTerrainNear", near_hlsl(), unreal.CustomMaterialOutputType.CMOT_FLOAT4,
                                    near_inputs, [("NormalWS", unreal.CustomMaterialOutputType.CMOT_FLOAT3),
                                                  ("AO", unreal.CustomMaterialOutputType.CMOT_FLOAT1),
                                                  ("Spec", unreal.CustomMaterialOutputType.CMOT_FLOAT1)], -800, 0)
    for pin in near_inputs:
        mel.connect_material_expressions(sources[pin], "", near, pin)
    mel.connect_material_property(build_ground.mask(mat, near, "", "rgb", -400, 0), "", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(build_ground.mask(mat, near, "", "a", -400, 150), "", unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(near, "NormalWS", unreal.MaterialProperty.MP_NORMAL)
    mel.connect_material_property(near, "AO", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION)
    mel.connect_material_property(near, "Spec", unreal.MaterialProperty.MP_SPECULAR)
    mat.set_editor_property("used_with_nanite", True)
    mel.recompile_material(mat)
    stats = mel.get_statistics(mat)
    log(f"{MATERIAL_NAME}: {stats.num_pixel_shader_instructions} pixel shader instructions, "
        f"{stats.num_samplers} samplers")
    if stats.num_pixel_shader_instructions <= 0:
        raise RuntimeError(f"{MATERIAL_NAME} did not compile; see LogMaterial / LogShaderCompilers above")
    eal.save_loaded_asset(mat)
    return mat


def build_instance(mat):
    """MI_DistantTerrain: the material with the terrain's texture sets this checkout has."""
    unreal.AssetRegistryHelpers.get_asset_registry().wait_for_completion()
    textures = build_ground.layer_textures(nature_assets.load())
    path = f"{TERRAIN_DIR}/{INSTANCE_NAME}"
    if eal.does_asset_exist(path):
        mi = unreal.load_asset(path)
    else:
        mi = assets.create_asset(INSTANCE_NAME, TERRAIN_DIR, unreal.MaterialInstanceConstant,
                                 unreal.MaterialInstanceConstantFactoryNew())
    mi.set_editor_property("parent", mat)
    mel.clear_all_material_instance_parameters(mi)
    for layer, texs in textures.items():
        if all(texs):
            for suffix, tex in zip(("BC", "NRM", "ORM"), texs):
                mel.set_material_instance_texture_parameter_value(mi, f"{layer.capitalize()}_{suffix}", tex)
    mel.update_material_instance(mi)
    eal.save_loaded_asset(mi)
    return mi


def remove_old(actor_sub):
    old = [a for a in actor_sub.get_all_level_actors()
           if TAG in [str(t) for t in a.tags] or EDGE_TAG in [str(t) for t in a.tags]]
    for a in old:
        actor_sub.destroy_actor(a)
    return len(old)


def place_terrain(mesh, actor_sub):
    lib = unreal.WildernessBuildLibrary
    actor = actor_sub.spawn_actor_from_object(mesh, unreal.Vector(0, 0, 0))
    actor.set_actor_label("DistantTerrain")
    actor.set_folder_path(FOLDER)
    actor.tags = [TAG]
    comp = actor.static_mesh_component
    comp.set_mobility(unreal.ComponentMobility.STATIC)
    comp.set_collision_profile_name("NoCollision")
    comp.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
    comp.set_editor_property("generate_overlap_events", False)
    comp.set_editor_property("can_character_step_up_on", unreal.CanBeCharacterBase.ECB_NO)
    comp.set_editor_property("cast_shadow", CAST_SHADOWS)
    # Out of ray tracing, the distance fields and Lumen's scene: a 200 km mesh there is cost
    # without use (it is far past their reach).
    comp.set_editor_property("affect_distance_field_lighting", False)
    comp.set_editor_property("visible_in_ray_tracing", False)
    comp.set_editor_property("affect_dynamic_indirect_lighting", False)
    if not lib.set_actor_spatially_loaded(actor, False):
        raise RuntimeError("could not make DistantTerrain always loaded")
    return actor


def place_walls(meta, actor_sub):
    lib = unreal.WildernessBuildLibrary
    half = meta["size_m"] / 2 * 100.0
    t = WALL_M * 100.0
    zlo = (meta["zmin_m"] - meta["ref_elev_m"] - WALL_BELOW_M) * 100.0
    zhi = (meta["zmax_m"] - meta["ref_elev_m"] + WALL_ABOVE_M) * 100.0
    boxes = {
        "North": ((-half - t, -half - t), (half + t, -half)),
        "South": ((-half - t, half), (half + t, half + t)),
        "West": ((-half - t, -half - t), (-half, half + t)),
        "East": ((half, -half - t), (half + t, half + t)),
    }
    walls = []
    for name, ((x0, y0), (x1, y1)) in boxes.items():
        wall = lib.spawn_blocking_box(f"MapEdge_{name}", unreal.Vector(x0, y0, zlo), unreal.Vector(x1, y1, zhi))
        if wall is None:
            raise RuntimeError(f"could not make the {name} wall")
        wall.set_folder_path(FOLDER)
        wall.tags = [EDGE_TAG]
        if not lib.set_actor_spatially_loaded(wall, False):
            raise RuntimeError(f"could not make MapEdge_{name} always loaded")
        walls.append(wall)
    return walls


def set_fog(actor_sub):
    """Set the map's height fog (FOG_DENSITY, FOG_HEIGHT_FALLOFF) and fit it to the distant
    terrain (FOG_CUTOFF_M, FOG_MAX_OPACITY), and the sky atmosphere's aerial perspective
    (AERIAL_PERSPECTIVE_SCALE)."""
    for sky in [a for a in actor_sub.get_all_level_actors() if isinstance(a, unreal.SkyAtmosphere)]:
        sky.get_component_by_class(unreal.SkyAtmosphereComponent).set_editor_property(
            "aerial_pespective_view_distance_scale", AERIAL_PERSPECTIVE_SCALE)
    fogs = [a.get_component_by_class(unreal.ExponentialHeightFogComponent)
            for a in actor_sub.get_all_level_actors() if isinstance(a, unreal.ExponentialHeightFog)]
    for fog in fogs:
        fog.set_editor_property("fog_density", FOG_DENSITY)
        fog.set_editor_property("fog_height_falloff", FOG_HEIGHT_FALLOFF)
        fog.set_editor_property("fog_cutoff_distance", FOG_CUTOFF_M * 100.0)
        fog.set_editor_property("fog_max_opacity", FOG_MAX_OPACITY)
    if len(fogs) != 1:
        unreal.log_warning(f"Wilderness distant: {len(fogs)} height fog actors (expected 1)")
    return len(fogs)


def build(meta):
    """Replace the distant terrain and the edge walls in the open map."""
    if not os.path.isfile(MESH_FILE):
        raise RuntimeError(f"{MESH_FILE} is missing; run Tools/distant_mesh.py first")
    actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    removed = remove_old(actor_sub)
    mat = build_instance(build_material(meta))
    mesh = unreal.WildernessBuildLibrary.build_distant_terrain_mesh(MESH_FILE, MESH_PATH, mat)
    if mesh is None:
        raise RuntimeError("could not build the distant terrain mesh (see LogWildernessBuild)")
    eal.save_loaded_asset(mesh)
    if not os.path.isfile(EDGE_COVER_FILE):
        raise RuntimeError(f"{EDGE_COVER_FILE} is missing; run Tools/distant_mesh.py first")
    cover = unreal.WildernessBuildLibrary.build_edge_cover_data(EDGE_COVER_FILE, EDGE_COVER_PATH)
    if cover is None:
        raise RuntimeError("could not build the edge cover data (see LogWildernessBuild)")
    eal.save_loaded_asset(cover)
    place_terrain(mesh, actor_sub)
    walls = place_walls(meta, actor_sub)
    set_fog(actor_sub)
    log(f"placed DistantTerrain and {len(walls)} edge walls (replaced {removed} old actor(s))")


def main():
    """Add or update the distant terrain in the saved map DISTANT_MAP (default the Tetons)."""
    import build_nature
    map_path = os.environ.get("DISTANT_MAP", "/Game/Maps/Tetons")
    with open(os.path.join(PROJECT, "SourceData", "generated", "teton_terrain.json"), encoding="utf-8") as fh:
        meta = json.load(fh)
    if not unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).load_level(map_path):
        raise RuntimeError(f"could not open {map_path}")
    build(meta)
    if not build_nature.save_own_packages(map_path):
        raise RuntimeError("save failed")
    log(f"saved {map_path}")


if __name__ == "__main__":
    main()
    unreal.WildernessBuildLibrary.quit_editor_now()
