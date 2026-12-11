"""Build /Game/Maps/Tetons from SourceData/generated/teton_terrain.json.

Run through Tools/build_tetons.ps1, which clears the previous map first and
starts the editor on another map so this one is not loaded.
"""

import json
import math
import os
import sys

import unreal

MAP_PATH = "/Game/Maps/Tetons"
GRID_SIZE_COMPONENTS = 4  # streaming proxy = 4x4 components ~ 1.27 km

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
GENERATED = os.path.join(PROJECT, "SourceData", "generated")
sys.path.insert(0, os.path.join(PROJECT, "Tools"))
import build_cloud_shadows  # noqa: E402
import build_distant  # noqa: E402
import build_ground  # noqa: E402
import build_nature  # noqa: E402
import streaming  # noqa: E402
import wilderness_plugin_water  # noqa: E402

level_editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)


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

    atmosphere = spawn(unreal.SkyAtmosphere, label="SkyAtmosphere")
    atmosphere.get_component_by_class(unreal.SkyAtmosphereComponent).set_editor_property(
        "aerial_pespective_view_distance_scale", build_distant.AERIAL_PERSPECTIVE_SCALE)
    clouds = spawn(unreal.VolumetricCloud, label="Clouds")
    # Fewer self-shadow samples per cloud ray: about 2 ms less GPU time a frame with no
    # visible change (WILD-5, docs/HANDOFF.md "Frame rate").
    clouds.get_component_by_class(unreal.VolumetricCloudComponent).set_editor_property(
        "shadow_view_sample_count_scale", 0.3)

    sky = spawn(unreal.SkyLight, (0, 0, 300000), label="SkyLight")
    sky_light = sky.get_component_by_class(unreal.SkyLightComponent)
    sky_light.set_mobility(unreal.ComponentMobility.MOVABLE)
    sky_light.set_editor_property("real_time_capture", True)

    fog = spawn(unreal.ExponentialHeightFog, (0, 0, 0), label="HeightFog")
    fog_comp = fog.get_component_by_class(unreal.ExponentialHeightFogComponent)
    # Density and height falloff: build_distant.set_fog sets them (FOG_DENSITY, FOG_HEIGHT_FALLOFF).
    fog_comp.set_editor_property("fog_density", build_distant.FOG_DENSITY)
    fog_comp.set_editor_property("fog_height_falloff", build_distant.FOG_HEIGHT_FALLOFF)
    fog_comp.set_editor_property("enable_volumetric_fog", True)

    post = spawn(unreal.PostProcessVolume, label="PostProcess")
    post.set_editor_property("unbound", True)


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
    # Load the nature meshes (and name the Fab kinds this checkout lacks; the map builds
    # without them, E3) before anything in the map shows them.
    nature_meshes = build_nature.Meshes()

    if unreal.EditorAssetLibrary.does_asset_exist(MAP_PATH):
        raise RuntimeError(f"{MAP_PATH} still exists; run Tools/build_tetons.ps1, which clears it")
    if not level_editor.new_level(MAP_PATH, True):
        raise RuntimeError(f"could not create {MAP_PATH}")

    # The textured ground and its grass (WILD-5); Tools/ground_cover.py wrote its maps.
    material = build_ground.build(meta["ref_elev_m"], assign_to_map=False)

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
    # Render the terrain through Nanite so its material's displacement shows (WILD-17).
    build_ground.enable_nanite(landscape)

    build_sky()
    # The moving cloud shadows' materials (WILD-16); the game applies them to the sun.
    build_cloud_shadows.build()
    wilderness_plugin_water.build_lakes(meta)
    # The terrain beyond the playable map, to the horizon, and the walls at its edge (WILD-18);
    # Tools/distant_mesh.py wrote its mesh file (build_tetons.sh runs it).
    build_distant.build(meta)
    place_player_start(meta)
    build_nature.build(landscape, meshes=nature_meshes)
    # Only the nature cells stream; the terrain (~260 MB of heightmap), lakes and sky stay
    # loaded. The HLODs of the far forest are built afterwards (build_tetons.sh runs
    # Tools/build_hlods.sh).
    streaming.configure()

    # Our folders only: the nature meshes and materials are loaded from Fab packs, which
    # must never be resaved.
    if not build_nature.save_own_packages():
        raise RuntimeError("save failed")
    # Saving merges edit layers again; check that what was saved is still the real terrain.
    verify_heights(landscape, meta)
    unreal.log(f"Wilderness: built {MAP_PATH}")


main()
unreal.WildernessBuildLibrary.quit_editor_now()
