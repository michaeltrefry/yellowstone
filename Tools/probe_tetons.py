"""Read-only probe: report landscape actors and sampled heights in the saved Tetons map."""

import json
import os

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
meta = json.load(open(os.path.join(PROJECT, "SourceData", "generated", "teton_terrain.json")))

level_editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
level_editor.load_level("/Game/Maps/Tetons")
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()
landscapes = [a for a in actors if isinstance(a, unreal.Landscape)]
proxies = [a for a in actors if isinstance(a, unreal.LandscapeStreamingProxy)]
unreal.log(f"Wilderness probe: {len(landscapes)} landscapes, {len(proxies)} streaming proxies loaded")
for ls in landscapes:
    unreal.log(f"Wilderness probe: landscape {ls.get_actor_label()} at {ls.get_actor_location()} scale {ls.get_actor_scale3d()}")
    for name, lm in meta["landmarks"].items():
        got = unreal.WildernessBuildLibrary.sample_landscape_height(ls, lm["x_cm"], lm["y_cm"])
        unreal.log(f"Wilderness probe: {name}: expected {lm['ground_z_cm'] / 100:.1f} m got {got / 100:.1f} m")
unreal.WildernessBuildLibrary.quit_editor_now()
