"""Build /Game/Maps/Tetons from SourceData/generated/teton_terrain.json.

Run through Tools/build_tetons.ps1, which clears the previous map first and
starts the editor on another map so this one is not loaded.
"""

import json
import math
import os

import unreal

MAP_PATH = "/Game/Maps/Tetons"
MATERIAL_DIR = "/Game/Terrain"
MATERIAL_NAME = "M_TetonTerrain"
GRID_SIZE_COMPONENTS = 4  # streaming proxy = 4x4 components ~ 1.27 km

LAKE_NAMES = {0: "JacksonLake", 1: "JennyLake", 2: "LeighLake"}
MIN_LAKE_KM2 = 0.03

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
GENERATED = os.path.join(PROJECT, "SourceData", "generated")

level_editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
mel = unreal.MaterialEditingLibrary

# Height/slope-driven terrain colour. Returns float4(base colour, roughness).
TERRAIN_HLSL = r"""
struct F
{
    float hash(float2 p)
    {
        float3 p3 = frac(float3(p.xyx) * 0.1031);
        p3 += dot(p3, p3.yzx + 33.33);
        return frac((p3.x + p3.y) * p3.z);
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
        return v / (1.0 - a * 2.0);  // normalise the octave sum to 0..1
    }
};
F f;

float3 P = WorldPos / 100.0;            // metres; Z = 0 at 2000 m elevation
float elev = P.z + RefElev;
float flatness = saturate(N.z);
float slope = 1.0 - flatness;

float macro = f.fbm(P.xy / 450.0, 4);
float mid = f.fbm(P.xy / 40.0, 4);
float micro = f.fbm(P.xy / 1.7, 3);

float snowLine = 3050.0 + (macro - 0.5) * 450.0;
float snow = saturate((elev - snowLine) / 140.0) * saturate((flatness - 0.50 + (mid - 0.5) * 0.2) / 0.15);

float treeline = 2950.0 + (macro - 0.5) * 300.0;
float steep = saturate((slope - 0.30 + (mid - 0.5) * 0.15) / 0.12);
float alpine = saturate((elev - treeline) / 220.0);
float rock = saturate(max(steep, alpine * 0.75));

float green = saturate((mid - 0.45) / 0.2) * saturate((2350.0 - elev) / 300.0 + 0.6);
float3 sage = float3(0.16, 0.17, 0.11);
float3 meadow = float3(0.07, 0.11, 0.035);
float3 dirt = float3(0.15, 0.12, 0.08);
float3 ground = lerp(sage, meadow, green * 0.8);
ground = lerp(ground, dirt, saturate((micro - 0.62) / 0.15) * 0.5);
ground *= 0.85 + 0.3 * micro;

float3 rockCol = lerp(float3(0.12, 0.115, 0.11), float3(0.24, 0.23, 0.21), mid);
rockCol *= 0.8 + 0.4 * micro;
float3 snowCol = float3(0.80, 0.83, 0.88) * (0.92 + 0.08 * micro);

float3 c = lerp(ground, rockCol, rock);
c = lerp(c, snowCol, snow);
float rough = lerp(lerp(0.95, 0.85, rock), 0.55, snow);
return float4(c, rough);
"""


def build_material(ref_elev_m):
    asset_path = f"{MATERIAL_DIR}/{MATERIAL_NAME}"
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        mat = unreal.load_asset(asset_path)
        mel.delete_all_material_expressions(mat)
    else:
        mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            MATERIAL_NAME, MATERIAL_DIR, unreal.Material, unreal.MaterialFactoryNew()
        )

    world_pos = mel.create_material_expression(mat, unreal.MaterialExpressionWorldPosition, -900, 0)
    normal = mel.create_material_expression(mat, unreal.MaterialExpressionVertexNormalWS, -900, 200)
    ref = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -900, 350)
    ref.set_editor_property("r", ref_elev_m)

    custom = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, -500, 0)
    custom.set_editor_property("code", TERRAIN_HLSL)
    custom.set_editor_property("description", "TetonTerrain")
    custom.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT4)
    inputs = []
    for name in ("WorldPos", "N", "RefElev"):
        ci = unreal.CustomInput()
        ci.set_editor_property("input_name", name)
        inputs.append(ci)
    custom.set_editor_property("inputs", inputs)
    mel.connect_material_expressions(world_pos, "", custom, "WorldPos")
    mel.connect_material_expressions(normal, "", custom, "N")
    mel.connect_material_expressions(ref, "", custom, "RefElev")

    rgb = mel.create_material_expression(mat, unreal.MaterialExpressionComponentMask, -200, 0)
    for ch, on in (("r", True), ("g", True), ("b", True), ("a", False)):
        rgb.set_editor_property(ch, on)
    alpha = mel.create_material_expression(mat, unreal.MaterialExpressionComponentMask, -200, 150)
    for ch, on in (("r", False), ("g", False), ("b", False), ("a", True)):
        alpha.set_editor_property(ch, on)
    mel.connect_material_expressions(custom, "", rgb, "")
    mel.connect_material_expressions(custom, "", alpha, "")
    mel.connect_material_property(rgb, "", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(alpha, "", unreal.MaterialProperty.MP_ROUGHNESS)

    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat)
    return mat


def spawn(cls, location=(0, 0, 0), rotation=(0, 0, 0), label=None):
    actor = actors.spawn_actor_from_class(
        cls,
        unreal.Vector(*location),
        unreal.Rotator(roll=rotation[0], pitch=rotation[1], yaw=rotation[2]),
    )
    if label:
        actor.set_actor_label(label)
    return actor


def build_sky():
    # Morning light from the east, the classic lighting on the Tetons' east face.
    sun = spawn(unreal.DirectionalLight, (0, 0, 300000), (0, -24, 180), "Sun")
    light = sun.get_component_by_class(unreal.DirectionalLightComponent)
    light.set_mobility(unreal.ComponentMobility.MOVABLE)
    light.set_editor_property("atmosphere_sun_light", True)
    light.set_editor_property("intensity", 10.0)
    light.set_editor_property("cast_cloud_shadows", True)

    spawn(unreal.SkyAtmosphere, label="SkyAtmosphere")
    spawn(unreal.VolumetricCloud, label="Clouds")

    sky = spawn(unreal.SkyLight, (0, 0, 300000), label="SkyLight")
    sky_light = sky.get_component_by_class(unreal.SkyLightComponent)
    sky_light.set_mobility(unreal.ComponentMobility.MOVABLE)
    sky_light.set_editor_property("real_time_capture", True)

    fog = spawn(unreal.ExponentialHeightFog, (0, 0, 0), label="HeightFog")
    fog_comp = fog.get_component_by_class(unreal.ExponentialHeightFogComponent)
    fog_comp.set_editor_property("fog_density", 0.0015)
    fog_comp.set_editor_property("fog_height_falloff", 0.05)
    fog_comp.set_editor_property("enable_volumetric_fog", True)

    post = spawn(unreal.PostProcessVolume, label="PostProcess")
    post.set_editor_property("unbound", True)


def build_lakes(meta):
    size_cm = meta["size_m"] * 100.0
    unreal.WildernessBuildLibrary.create_water_zone(
        unreal.Vector(0, 0, 0), unreal.Vector2D(size_cm, size_cm)
    )
    alpine = 0
    for i, lake in enumerate(meta["lakes"]):
        if lake["area_km2"] < MIN_LAKE_KM2:
            continue
        if i in LAKE_NAMES:
            label = LAKE_NAMES[i]
        else:
            alpine += 1
            label = f"Lake_{lake['elevation_m']:.0f}m_{alpine}"
        outline = [unreal.Vector2D(x, y) for x, y in lake["outline_cm"]]
        if unreal.WildernessBuildLibrary.create_lake(label, outline, lake["surface_z_cm"]) is None:
            raise RuntimeError(f"could not create {label}")

    # Spawning a lake auto-creates a WaterBrushManager, a landscape edit-layer brush
    # that carves water bodies into the terrain. Our lake beds are already in the
    # heightmap, and when the brush merges at save time it clamps the whole
    # terrain into a narrow height band (Grand Teton saved at 711 m). Remove it.
    brushes = [a for a in actors.get_all_level_actors() if a.get_class().get_name() == "WaterBrushManager"]
    actors.destroy_actors(brushes)
    unreal.log(f"Wilderness: removed {len(brushes)} water brush manager(s)")


def place_player_start(meta):
    start = meta["landmarks"]["JennyLakeEastShore"]
    peak = meta["landmarks"]["GrandTeton"]
    yaw = math.degrees(math.atan2(peak["y_cm"] - start["y_cm"], peak["x_cm"] - start["x_cm"]))
    spawn(unreal.PlayerStart, (start["x_cm"], start["y_cm"], start["ground_z_cm"] + 200), (0, 0, yaw), "PlayerStart")


def verify_heights(landscape, meta):
    """Fail the build if the imported terrain doesn't match the DEM at known points."""
    for name in ("GrandTeton", "MountMoran", "JennyLakeEastShore"):
        lm = meta["landmarks"][name]
        got = unreal.WildernessBuildLibrary.sample_landscape_height(landscape, lm["x_cm"], lm["y_cm"])
        expected = lm["ground_z_cm"]
        unreal.log(f"Wilderness: height check {name}: expected {expected / 100:.1f} m, got {got / 100:.1f} m")
        if abs(got - expected) > 500.0:  # 5 m
            raise RuntimeError(f"terrain height wrong at {name}: {got} vs {expected} cm")


def main():
    with open(os.path.join(GENERATED, "teton_terrain.json")) as fh:
        meta = json.load(fh)

    if unreal.EditorAssetLibrary.does_asset_exist(MAP_PATH):
        raise RuntimeError(f"{MAP_PATH} still exists; run Tools/build_tetons.ps1, which clears it")
    if not level_editor.new_level(MAP_PATH, True):
        raise RuntimeError(f"could not create {MAP_PATH}")

    material = build_material(meta["ref_elev_m"])

    landscape = unreal.WildernessBuildLibrary.import_landscape_r16(
        os.path.join(GENERATED, meta["heightmap"]),
        meta["verts"], meta["quads_per_section"], meta["sections_per_component"],
        unreal.Vector(*meta["location_cm"]), unreal.Vector(*meta["scale"]),
        material, GRID_SIZE_COMPONENTS,
    )
    if landscape is None:
        raise RuntimeError("landscape import failed")
    landscape.set_actor_label("Tetons")
    verify_heights(landscape, meta)

    # The whole 20 km terrain stays loaded so distant peaks are always visible and
    # the ground exists under the spawn point (~260 MB of heightmap). Streaming
    # comes back, with long ranges and HLODs, when foliage is added.
    if not unreal.WildernessBuildLibrary.set_world_streaming_enabled(False):
        raise RuntimeError("could not disable streaming")

    build_sky()
    build_lakes(meta)
    place_player_start(meta)

    if not unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True):
        raise RuntimeError("save failed")
    # Saving merges edit layers again; check that what was saved is still the real terrain.
    verify_heights(landscape, meta)
    unreal.log(f"Wilderness: built {MAP_PATH}")


main()
unreal.SystemLibrary.quit_editor()
