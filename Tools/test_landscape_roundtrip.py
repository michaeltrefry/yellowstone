"""Experiment: import the 1/8-scale heightmap, then check heights after import,
after save, and after reloading the map. Isolates where height data is lost.
"""

import json
import os

import unreal

MAP = "/Game/Test/TerrainRoundTrip"
PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
GEN = os.path.join(PROJECT, "SourceData", "generated")
meta = json.load(open(os.path.join(GEN, "teton_terrain.json")))

level_editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
lib = unreal.WildernessBuildLibrary


def check(stage):
    ls = [a for a in actor_sub.get_all_level_actors() if isinstance(a, unreal.Landscape)]
    if not ls:
        unreal.log(f"Wilderness test [{stage}]: no landscape")
        return
    for name in ("GrandTeton", "JennyLakeEastShore"):
        lm = meta["landmarks"][name]
        got = lib.sample_landscape_height(ls[0], lm["x_cm"], lm["y_cm"])
        unreal.log(f"Wilderness test [{stage}] {name}: expected ~{lm['ground_z_cm'] / 100:.0f} m got {got / 100:.1f} m")


level_editor.new_level(MAP, True)
scale = list(meta["scale"])
scale[0] *= 8
scale[1] *= 8
landscape = lib.import_landscape_r16(
    os.path.join(GEN, "teton_height_small.r16"), 1017, 127, 1,
    unreal.Vector(*meta["location_cm"]), unreal.Vector(*scale), None, 4,
)
check("after import")
lib.create_water_zone(unreal.Vector(0, 0, 0), unreal.Vector2D(meta["size_m"] * 100, meta["size_m"] * 100))
check("after water zone")
for i, lake in enumerate(meta["lakes"][:3]):
    lib.create_lake(f"TestLake{i}", [unreal.Vector2D(x, y) for x, y in lake["outline_cm"]], lake["surface_z_cm"])
    check(f"after lake {i}")
brushes = [a for a in actor_sub.get_all_level_actors() if a.get_class().get_name() == "WaterBrushManager"]
unreal.log(f"Wilderness test: removing {len(brushes)} water brush manager(s)")
actor_sub.destroy_actors(brushes)
unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True)
check("after save")
level_editor.load_level("/Game/Maps/Wilderness")
level_editor.load_level(MAP)
check("after reload")
unreal.SystemLibrary.quit_editor()
