"""The Fab asset table (Tools/nature_assets.json): load it, check its shape, and report
which kinds are missing from this checkout.

Placement scripts (WILD-5, WILD-6) take model paths only from here, so swapping a model
is one edit to the JSON. Fab assets are not in git (E1): a fresh clone has none of
them, and report() names the kinds that will be left out instead of failing.

Terrain kinds (terrain_*) hold material or texture paths; every other kind holds
mesh paths. Plain Python except report_in_editor(); report() takes the exists() check
as an argument, so the tests run without Unreal.
"""

import json
import os

TABLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nature_assets.json")

# The kinds WILD-F1 places. The table must name every one, even before it is downloaded.
REQUIRED_KINDS = (
    "grass", "wildflowers", "sagebrush",
    "lodgepole_pine", "engelmann_spruce", "aspen", "aspen_young",
    "boulders", "scree", "cliff_rock",
    "terrain_grass", "terrain_dirt", "terrain_rock", "terrain_snow",
)


def load(path=TABLE):
    """The table's kinds, after check(); raises ValueError naming every problem."""
    with open(path, encoding="utf-8") as f:
        table = json.load(f)
    problems = check(table)
    if problems:
        raise ValueError(f"{path}:\n  " + "\n  ".join(problems))
    return table["kinds"]


def check(table):
    """Problems with the table's shape, as a list of messages (empty when it is fine)."""
    kinds = table.get("kinds") if isinstance(table, dict) else None
    if not isinstance(kinds, dict):
        return ["no 'kinds' object"]
    problems = [f"kind '{k}' is missing" for k in REQUIRED_KINDS if k not in kinds]
    for name, kind in kinds.items():
        if not isinstance(kind, dict):
            problems.append(f"{name}: not an object")
            continue
        unknown = set(kind) - {"collision", "near", "far"}
        if unknown:
            problems.append(f"{name}: unknown fields {sorted(unknown)}")
        if not isinstance(kind.get("collision"), bool):
            problems.append(f"{name}: 'collision' must be true or false")
        for field in ("near", "far"):
            paths = kind.get(field)
            if not isinstance(paths, list):
                problems.append(f"{name}: '{field}' must be a list")
                continue
            for p in paths:
                if not isinstance(p, str) or not p.startswith("/Game/") or "." in p or p.endswith("/"):
                    problems.append(f"{name}: '{p}' is not a package path like /Game/Folder/Asset")
            if len(set(paths)) != len(paths):
                problems.append(f"{name}: '{field}' lists a path twice")
        if not kind.get("near") and kind.get("far"):
            problems.append(f"{name}: has 'far' meshes but no 'near' ones")
    return problems


def present(kinds, exists):
    """Each kind's near and far paths, keeping only the assets exists() finds."""
    return {
        name: {f: [p for p in kind[f] if exists(p)] for f in ("near", "far")}
        for name, kind in kinds.items()
    }


def report(kinds, exists, log=print):
    """Log one line per kind and one summary line; returns the missing kinds' names.

    A kind is missing when none of its near assets is in this checkout (never
    downloaded, or a fresh clone). Assets listed but absent are named too, since a
    half-downloaded pack or a typo in a path looks the same.
    """
    found = present(kinds, exists)
    missing = []
    for name, kind in kinds.items():
        absent = [p for f in ("near", "far") for p in kind[f] if p not in found[name][f]]
        if not found[name]["near"]:
            missing.append(name)
            why = "not in the table yet" if not kind["near"] else "none of its assets are in this checkout"
            log(f"Wilderness nature: {name} missing ({why})")
        else:
            log(f"Wilderness nature: {name} ok, {len(found[name]['near'])} near"
                f" + {len(found[name]['far'])} far")
            for p in absent:
                log(f"Wilderness nature: {name} asset not found: {p}")
    log("Wilderness nature: missing kinds: " + (", ".join(missing) if missing else "none"))
    return missing


def report_in_editor():
    """report() inside the Unreal editor, after the asset registry has finished its
    startup scan (before that, installed assets can read as missing)."""
    import unreal

    unreal.AssetRegistryHelpers.get_asset_registry().wait_for_completion()
    return report(load(), unreal.EditorAssetLibrary.does_asset_exist, unreal.log)
