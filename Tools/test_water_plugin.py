"""Water-plugin lake check: the 1/8-resolution Teton landscape with Jenny and Leigh
lakes built as AWaterBodyLake actors in one water zone, saved as
/Game/Test/WaterPluginTest (git-ignored). Run the game on that map with
-AutoPhoto to look at the water. Delete Content/Test/WaterPluginTest* first.

Checks the two failures of the earlier plugin attempt: lakes rendering only a
patch at their centroid, and a WaterBrushManager flattening the terrain at save.
"""

import json
import math
import os

import sys

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
MAP = "/Game/Test/WaterPluginTest"
GEN = os.path.join(PROJECT, "SourceData", "generated")
with open(os.path.join(GEN, "teton_terrain.json")) as fh:
    meta = json.load(fh)

sys.path.insert(0, os.path.join(PROJECT, "Tools"))
import wilderness_plugin_water  # noqa: E402

level_editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
lib = unreal.WildernessBuildLibrary
LAKES = {1: "JennyLake", 2: "LeighLake"}


def spawn(cls, loc, rot=(0, 0, 0)):
    return actor_sub.spawn_actor_from_class(cls, unreal.Vector(*loc), unreal.Rotator(roll=rot[0], pitch=rot[1], yaw=rot[2]))


def actors_of(class_name):
    return [a for a in actor_sub.get_all_level_actors() if a.get_class().get_name() == class_name]


def check_peaks(landscape, when):
    for name in ("GrandTeton", "MountMoran", "JennyLakeEastShore"):
        mark = meta["landmarks"][name]
        z = lib.sample_landscape_height(landscape, mark["x_cm"], mark["y_cm"])
        diff_m = (z - mark["ground_z_cm"]) / 100
        unreal.log(f"Wilderness water plugin: {when} {name} terrain {z / 100:.0f} m, DEM {mark['ground_z_cm'] / 100:.0f} m "
                   f"({diff_m:+.0f} m)")
        # 1/8 resolution smooths the peaks by tens of metres; a clamped terrain is off by hundreds.
        if abs(diff_m) > 150:
            raise RuntimeError(f"terrain at {name} is {diff_m:+.0f} m off the DEM {when}")


def terrain_material():
    """MI_TetonTerrain (made by build_ground.py, committed with the map) when this checkout has it,
    else the committed M_TetonTerrain with its plain defaults."""
    for path in ("/Game/Terrain/MI_TetonTerrain", "/Game/Terrain/M_TetonTerrain"):
        if unreal.EditorAssetLibrary.does_asset_exist(path):
            return unreal.load_asset(path)
    raise RuntimeError("no terrain material; run Tools/build_ground.sh or build_tetons first")


if unreal.EditorAssetLibrary.does_asset_exist(MAP):
    raise RuntimeError(f"{MAP} exists; delete it first")
level_editor.new_level(MAP, True)
scale = list(meta["scale"])
scale[0] *= 8
scale[1] *= 8
landscape = lib.import_landscape_r16(os.path.join(GEN, "teton_height_small.r16"), 1017, 127, 1,
                                     unreal.Vector(*meta["location_cm"]), unreal.Vector(*scale),
                                     terrain_material(), 4)
lib.set_world_streaming_enabled(False)
check_peaks(landscape, "before lakes")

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

wilderness_plugin_water.build_lakes(meta, only=set(LAKES))

def check_lake_meshes(strict=True):
    """Each lake's generated meshes must span its shoreline, not the default spline."""
    for lake in actors_of("WaterBodyLake"):
        outline = meta["lakes"][[i for i, n in LAKES.items() if n == lake.get_actor_label()][0]]["outline_cm"]
        want_m = (max(p[0] for p in outline) - min(p[0] for p in outline)) / 100
        for spline in lake.get_components_by_class(unreal.SplineComponent):
            _origin, extent, _radius = unreal.SystemLibrary.get_component_bounds(spline)
            unreal.log(f"Wilderness water plugin: {lake.get_actor_label()} {spline.get_name()} "
                       f"{spline.get_number_of_spline_points()} points, {extent.x / 50:.0f} m wide")
            pts = [spline.get_location_at_spline_point(i, unreal.SplineCoordinateSpace.WORLD) for i in (0, 40, 80)]
            unreal.log(f"Wilderness water plugin:   points {[(round(p.x), round(p.y), round(p.z)) for p in pts]}, "
                       f"expected {[tuple(round(v) for v in outline[i]) for i in (0, 40, 80)]}")
        body = lake.get_component_by_class(unreal.WaterBodyComponent)
        for prop in ("water_material", "water_static_mesh_material", "underwater_post_process_material", "water_info_material"):
            mat = body.get_editor_property(prop)
            unreal.log(f"Wilderness water plugin: {lake.get_actor_label()} {prop} {mat.get_path_name() if mat else None}")
        for comp in lake.get_components_by_class(unreal.PrimitiveComponent):
            _origin, extent, _radius = unreal.SystemLibrary.get_component_bounds(comp)
            mats = [comp.get_material(i).get_path_name() for i in range(comp.get_num_materials()) if comp.get_material(i)]
            unreal.log(f"Wilderness water plugin: {lake.get_actor_label()} [{comp.get_class().get_name()}] {comp.get_name()} "
                       f"visible={comp.is_visible()} hidden_in_game={comp.get_editor_property('hidden_in_game')} "
                       f"{extent.x / 50:.0f} m wide, materials {mats}")
        for comp in lake.get_components_by_class(unreal.StaticMeshComponent):
            mesh = comp.get_editor_property("static_mesh")
            _origin, extent, _radius = unreal.SystemLibrary.get_component_bounds(comp)
            size_m = extent.x / 50
            unreal.log(f"Wilderness water plugin: {lake.get_actor_label()} {comp.get_name()} "
                       f"{mesh.get_name() if mesh else 'no mesh'} {size_m:.0f} m wide (shoreline {want_m:.0f} m), "
                       f"scale {comp.get_world_scale()}")
            if strict and comp.get_name() == "LakeMeshComponent" and size_m < 0.9 * want_m:
                raise RuntimeError(f"{lake.get_actor_label()} lake mesh is {size_m:.0f} m wide, shoreline {want_m:.0f} m")


def finish():
    """Runs after the editor has ticked: the plugin regenerates a lake's meshes from its
    spline on a later tick, and a map saved before that keeps the default shape."""
    check_lake_meshes()
    for z in actors_of("WaterZone"):
        mesh = z.get_editor_property("water_mesh")
        unreal.log(f"Wilderness water plugin: zone {z.get_actor_label()} "
                   f"extent {z.get_editor_property('zone_extent')} "
                   f"resolution {z.get_editor_property('render_target_resolution')} "
                   f"local {z.get_editor_property('enable_local_only_tessellation')} "
                   f"{z.get_editor_property('local_tessellation_extent')} "
                   f"tile {mesh.get_editor_property('tile_size')}")
    unreal.log(f"Wilderness water plugin: {len(actors_of('WaterBrushManager'))} WaterBrushManager(s), "
               f"{len(actors_of('WaterBodyLake'))} lake(s), {len(actors_of('WildernessLake'))} swim area(s), "
               f"{len(actors_of('WaterZone'))} zone(s)")

    start = meta["landmarks"]["JennyLakeEastShore"]
    peak = meta["landmarks"]["GrandTeton"]
    yaw = math.degrees(math.atan2(peak["y_cm"] - start["y_cm"], peak["x_cm"] - start["x_cm"]))
    spawn(unreal.PlayerStart, (start["x_cm"], start["y_cm"], start["ground_z_cm"] + 200), (0, 0, yaw))

    if not unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True):
        raise RuntimeError("save failed")
    check_peaks(landscape, "after save")
    unreal.log("Wilderness water plugin: saved " + MAP)


finish()
unreal.WildernessBuildLibrary.quit_editor_now()
