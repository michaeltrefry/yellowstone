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

nature_assets.report_in_editor()
unreal.WildernessBuildLibrary.quit_editor_now()
