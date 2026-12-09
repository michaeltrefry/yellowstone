"""Editor check of the Fab asset table: logs which kinds are in this checkout and
which are missing ("Wilderness nature: ..." lines), then quits. Mac:

  "$UE/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor" Wilderness.uproject \
      -ExecutePythonScript="$PWD/Tools/check_nature_assets.py" -unattended -nullrhi -stdout -FullStdOutLogOutput \
      | grep 'Wilderness nature'

build_tetons.py logs the same lines at the start of every map build.
"""

import os
import sys

import unreal

sys.path.insert(0, os.path.join(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()), "Tools"))
import nature_assets  # noqa: E402

unreal.AssetRegistryHelpers.get_asset_registry().wait_for_completion()
nature_assets.report(nature_assets.load(), unreal.EditorAssetLibrary.does_asset_exist, unreal.log)
unreal.WildernessBuildLibrary.quit_editor_now()
