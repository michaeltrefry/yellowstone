"""Rebuild only the lake water material (/Game/Water/M_LakeWater) in place, e.g.
after changing its colour. Lakes reference it by path, so maps need no rebuild."""

import os
import sys

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
sys.path.insert(0, os.path.join(PROJECT, "Tools"))
import wilderness_water  # noqa: E402

mat = wilderness_water.build_water_material()
unreal.log(f"Wilderness: rebuilt {mat.get_path_name()} with "
           f"{unreal.MaterialEditingLibrary.get_num_material_expressions(mat)} nodes")
unreal.WildernessBuildLibrary.quit_editor_now()
