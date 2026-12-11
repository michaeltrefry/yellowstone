"""Quick lake check: a 1/8-resolution Teton landscape with Jenny Lake, Leigh Lake
and sky, saved as /Game/Test/WaterTest (meshes in /Game/Test/Lakes). Run the game
on that map with -AutoPhoto to look at the water. Clear Content/Test first.
"""

import json
import math
import os
import sys

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
sys.path.insert(0, os.path.join(PROJECT, "Tools"))
import wilderness_water  # noqa: E402

MAP = "/Game/Test/WaterTest"
GEN = os.path.join(PROJECT, "SourceData", "generated")
with open(os.path.join(GEN, "teton_terrain.json")) as fh:
    meta = json.load(fh)

level_editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
lib = unreal.WildernessBuildLibrary


def spawn(cls, loc, rot=(0, 0, 0)):
    return actor_sub.spawn_actor_from_class(cls, unreal.Vector(*loc), unreal.Rotator(roll=rot[0], pitch=rot[1], yaw=rot[2]))


def terrain_material():
    """MI_TetonTerrain (made by build_ground.py, committed with the map) when this checkout has it,
    else the committed M_TetonTerrain with its plain defaults."""
    for path in ("/Game/Terrain/MI_TetonTerrain", "/Game/Terrain/M_TetonTerrain"):
        if unreal.EditorAssetLibrary.does_asset_exist(path):
            return unreal.load_asset(path)
    raise RuntimeError("no terrain material; run Tools/build_ground.sh or build_tetons first")


if unreal.EditorAssetLibrary.does_asset_exist(MAP):
    raise RuntimeError(f"{MAP} exists; delete Content/Test first")
level_editor.new_level(MAP, True)
scale = list(meta["scale"])
scale[0] *= 8
scale[1] *= 8
landscape = lib.import_landscape_r16(os.path.join(GEN, "teton_height_small.r16"), 1017, 127, 1,
                                     unreal.Vector(*meta["location_cm"]), unreal.Vector(*scale),
                                     terrain_material(), 4)
lib.set_world_streaming_enabled(False)

sun = spawn(unreal.DirectionalLight, (0, 0, 300000), (0, -24, 180))
sun_light = sun.get_component_by_class(unreal.DirectionalLightComponent)
sun_light.set_mobility(unreal.ComponentMobility.MOVABLE)
sun_light.set_editor_property("atmosphere_sun_light", True)
sun_light.set_editor_property("intensity", 10.0)
spawn(unreal.SkyAtmosphere, (0, 0, 0))
sky = spawn(unreal.SkyLight, (0, 0, 300000))
sky_comp = sky.get_component_by_class(unreal.SkyLightComponent)
sky_comp.set_mobility(unreal.ComponentMobility.MOVABLE)
sky_comp.set_editor_property("real_time_capture", True)

for lake in wilderness_water.build_lakes(meta, only={1, 2}, mesh_dir="/Game/Test/Lakes"):
    origin, extent = lake.get_actor_bounds(False)
    unreal.log(f"Wilderness water: {lake.get_actor_label()} bounds {extent.x / 50:.0f} x {extent.y / 50:.0f} m "
               f"at ({origin.x / 100:.0f}, {origin.y / 100:.0f}, {origin.z / 100:.1f}) m")

start = meta["landmarks"]["JennyLakeEastShore"]
peak = meta["landmarks"]["GrandTeton"]
yaw = math.degrees(math.atan2(peak["y_cm"] - start["y_cm"], peak["x_cm"] - start["x_cm"]))
spawn(unreal.PlayerStart, (start["x_cm"], start["y_cm"], start["ground_z_cm"] + 200), (0, 0, yaw))

if not unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True):
    raise RuntimeError("save failed")
unreal.log("Wilderness water: saved " + MAP)
unreal.WildernessBuildLibrary.quit_editor_now()
