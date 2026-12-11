"""The in-game map's assets (WILD-19), in the editor: Tools/import_map.sh runs this file.

Reads SourceData/generated/teton_map.png and teton_map.json (made by Tools/make_map_image.py from
the project's own terrain data, nothing from Fab) and writes, in /Game/Terrain:
- T_TetonMap: the picture, as a UI texture with mipmaps (the game draws it smaller than its
  2048 pixels).
- DA_TetonMap: a WildernessMapData (Source/Wilderness/WildernessMapData.h) pointing at it, with the
  picture's world corner and size, the labels and the coarse height grid.
The game loads DA_TetonMap by path; Config/DefaultGame.ini always cooks /Game/Terrain. No map changes.

The repo is public, so the assets must not hold this machine's paths. The picture goes in through the
classic TextureFactory, whose import data keeps only the source path relative to the asset
("../../SourceData/generated/teton_map.png") with its MD5; an Interchange import (the editor default)
also stores its node graph, whose IDs contain the absolute source path. A T_TetonMap with Interchange
import data is deleted and imported afresh. After saving, the script fails if either .uasset contains
the project's absolute path or a "users/" home folder, if the import did not happen (the editor can
leave the old texture in place), or if the import data's MD5 is not the PNG's.
"""

import hashlib
import json
import os
import re

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
GEN = os.path.join(PROJECT, "SourceData", "generated")
DEST = "/Game/Terrain"
TEXTURE = "T_TetonMap"
DATA = "DA_TetonMap"

eal = unreal.EditorAssetLibrary


def log(msg):
    unreal.log(f"Wilderness map: {msg}")


def asset_file(asset_path):
    """/Game/Terrain/X -> <project>/Content/Terrain/X.uasset"""
    return os.path.join(PROJECT, "Content", asset_path[len("/Game/"):] + ".uasset")


def check_no_local_paths(asset_path):
    """Fail if the saved package holds an absolute path of this machine (the repo is public)."""
    with open(asset_file(asset_path), "rb") as f:
        data = f.read()
    project = PROJECT.rstrip("/\\")
    needles = [project.encode("utf-8"), project.encode("utf-16-le"),
               os.path.expanduser("~").encode("utf-8"), os.path.expanduser("~").encode("utf-16-le")]
    found = [n for n in needles if n and n in data]
    if found or re.search(rb"(?i)users[/\\]", data) or re.search(rb"(?i)u\0s\0e\0r\0s\0[/\\]\0", data):
        raise RuntimeError(f"{asset_path} contains a local absolute path; it must not be committed")


def import_data_class(asset_path):
    """The class of an asset's import data ("none" if it has none). A function, so no reference to the
    loaded asset outlives the call."""
    data = unreal.load_asset(asset_path).get_editor_property("asset_import_data")
    return data.get_class().get_name() if data else "none"


def import_texture(png):
    with open(png, "rb") as f:
        md5 = hashlib.md5(f.read()).hexdigest()
    path = f"{DEST}/{TEXTURE}"
    old_kind = import_data_class(path) if eal.does_asset_exist(path) else "AssetImportData"
    if old_kind != "AssetImportData":
        log(f"{path} has {old_kind} import data; deleting it to import afresh")
        # Nothing may still hold the old texture, or the delete cannot unload its package.
        unreal.SystemLibrary.collect_garbage()
        if not eal.delete_asset(path):
            raise RuntimeError(f"could not delete {path}")
    task = unreal.AssetImportTask()
    task.set_editor_property("filename", png)
    task.set_editor_property("destination_path", DEST)
    task.set_editor_property("destination_name", TEXTURE)
    task.set_editor_property("automated", True)
    task.set_editor_property("replace_existing", True)
    task.set_editor_property("save", False)
    # The classic factory, not Interchange (see the docstring).
    task.set_editor_property("factory", unreal.TextureFactory())
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    imported = [str(p) for p in task.get_editor_property("imported_object_paths")]
    if not any(p.split(".")[0] == path for p in imported):
        # load_asset would still return the old texture: fail instead of carrying on with it.
        raise RuntimeError(f"import of {png} did not happen (imported: {imported})")
    tex = unreal.load_asset(path)
    if tex is None:
        raise RuntimeError(f"could not import {png}")
    import_data = tex.get_editor_property("asset_import_data")
    if import_data is None or import_data.get_class().get_name() != "AssetImportData":
        raise RuntimeError(f"{path} was imported with {import_data.get_class().get_name() if import_data else 'no'} import data")
    tex.set_editor_property("lod_group", unreal.TextureGroup.TEXTUREGROUP_UI)
    tex.set_editor_property("mip_gen_settings", unreal.TextureMipGenSettings.TMGS_SIMPLE_AVERAGE)
    tex.set_editor_property("never_stream", True)
    tex.set_editor_property("srgb", True)
    tex.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_DEFAULT)
    if not eal.save_loaded_asset(tex, False):
        raise RuntimeError(f"could not save {TEXTURE}")
    # The import data as saved (the asset registry tag): the PNG's MD5 and a relative path.
    info = eal.find_asset_data(path).get_tag_value("AssetImportData") or ""
    if md5 not in info:
        raise RuntimeError(f"{path}'s import data does not have the MD5 of {png} ({md5}): {info}")
    log(f"imported {png} (MD5 {md5}); import data: {info}")
    return tex


def write_data(meta, tex):
    path = f"{DEST}/{DATA}"
    data = unreal.load_asset(path) if eal.does_asset_exist(path) else None
    if data is None:
        factory = unreal.DataAssetFactory()
        factory.set_editor_property("data_asset_class", unreal.WildernessMapData)
        data = unreal.AssetToolsHelpers.get_asset_tools().create_asset(DATA, DEST, unreal.WildernessMapData, factory)
    if data is None:
        raise RuntimeError(f"could not create {path}")
    grid = meta["height_grid"]
    cells = grid["cells"]
    heights = grid["max_z_cm"]
    if len(heights) != cells * cells:
        raise RuntimeError(f"height grid has {len(heights)} values, expected {cells} x {cells}")
    labels = []
    for item in meta["labels"]:
        label = unreal.WildernessMapLabel()
        label.set_editor_property("text", item["text"])
        label.set_editor_property("world_xy", unreal.Vector2D(item["x_cm"], item["y_cm"]))
        labels.append(label)
    data.set_editor_property("image", tex)
    data.set_editor_property("world_min", unreal.Vector2D(*meta["world_min_cm"]))
    data.set_editor_property("world_size", meta["world_size_cm"])
    data.set_editor_property("labels", labels)
    data.set_editor_property("height_grid_cells", cells)
    data.set_editor_property("height_grid_max_z", heights)
    if not eal.save_loaded_asset(data, False):
        raise RuntimeError(f"could not save {DATA}")
    return data


def build():
    with open(os.path.join(GEN, "teton_map.json"), encoding="utf-8") as f:
        meta = json.load(f)
    tex = import_texture(os.path.join(GEN, meta["image"]))
    write_data(meta, tex)
    for name in (TEXTURE, DATA):
        check_no_local_paths(f"{DEST}/{name}")
    log(f"built {DEST}/{TEXTURE} ({tex.blueprint_get_size_x()} px) and {DEST}/{DATA} "
        f"({len(meta['labels'])} labels, {meta['height_grid']['cells']}^2 height grid)")


if __name__ == "__main__":
    try:
        build()
    except Exception:
        # Log it here: quitting below ends the process before the error would reach the log.
        import traceback
        unreal.log_error(traceback.format_exc())
    finally:
        # The missing "built" line marks a failure (Tools/import_map.sh checks for it).
        unreal.WildernessBuildLibrary.quit_editor_now()
