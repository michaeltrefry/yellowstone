"""Look of the Water-plugin lakes: our own material instances of the plugin's lake
materials and per-lake Gerstner waves, tuned for a clear, calm mountain lake.

Imported by the editor build scripts (build_tetons.py, test_water_plugin.py).
Re-running build_lake_assets() re-applies the values to the existing material
instances, so a colour change needs no map rebuild; a wave change does.
"""

import unreal

from wilderness_water import MIN_LAKE_KM2, LAKE_NAMES, lake_label

ASSET_DIR = "/Game/Water"
MATERIAL = "MI_TetonLakeWater"
LOD_MATERIAL = "MI_TetonLakeWater_LOD"

PLUGIN_MATERIAL = "/Water/Materials/WaterSurface/Water_Material_Lake"
PLUGIN_LOD_MATERIAL = "/Water/Materials/WaterSurface/LODs/Water_Material_Lake_LOD"

# Material parameter overrides (names as in the plugin's Water_Material).
VECTORS = {
    "Absorption": (220.0, 700.0, 1250.0, 8.0),
    "Scattering": (0.02, 0.04, 0.05, 0.5),
}
SCALARS = {}

# Gerstner wave generator: a light breeze on a mountain lake, a few cm high.
WAVE_GENERATOR = {
    "num_waves": 16,
    "min_wavelength": 60.0,
    "max_wavelength": 800.0,
    "min_amplitude": 0.5,
    "max_amplitude": 6.0,
    "small_wave_steepness": 0.3,
    "large_wave_steepness": 0.15,
}

mel = unreal.MaterialEditingLibrary
assets = unreal.EditorAssetLibrary


def _path(name):
    return f"{ASSET_DIR}/{name}"


def _material_instance(name, parent_path):
    path = _path(name)
    if assets.does_asset_exist(path):
        mi = unreal.load_asset(path)
    else:
        mi = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            name, ASSET_DIR, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
        mi.set_editor_property("parent", unreal.load_asset(parent_path))
    for param, rgba in VECTORS.items():
        mel.set_material_instance_vector_parameter_value(mi, param, unreal.LinearColor(*rgba))
    for param, value in SCALARS.items():
        mel.set_material_instance_scalar_parameter_value(mi, param, value)
    mel.update_material_instance(mi)
    assets.save_loaded_asset(mi)
    return mi


def _generator():
    gen = unreal.GerstnerWaterWaveGeneratorSimple()
    for prop, value in WAVE_GENERATOR.items():
        gen.set_editor_property(prop, value)
    return gen


def build_lake_assets():
    """Create or update the lake materials; returns (material, lod_material)."""
    return (_material_instance(MATERIAL, PLUGIN_MATERIAL),
            _material_instance(LOD_MATERIAL, PLUGIN_LOD_MATERIAL))


def apply_to_lake(lake, material, lod_material):
    body = lake.get_component_by_class(unreal.WaterBodyComponent)
    body.set_editor_property("water_material", material)
    body.set_editor_property("water_static_mesh_material", lod_material)
    waves = unreal.WildernessBuildLibrary.set_gerstner_waves(lake, _generator())
    amplitudes = sorted(round(w.get_editor_property("amplitude"), 1) for w in waves.get_editor_property("gerstner_waves"))
    unreal.log(f"Wilderness plugin water: {lake.get_actor_label()} waves {WAVE_GENERATOR}, amplitudes {amplitudes}")


def _actors_of(class_name):
    actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    return [a for a in actor_sub.get_all_level_actors() if a.get_class().get_name() == class_name]


def build_lakes(meta, only=None):
    """Create one water zone over the map and a plugin lake for every lake in
    teton_terrain.json at least MIN_LAKE_KM2 in area (or just the lake indices in
    `only`). Returns the AWaterBodyLake actors."""
    actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    # One zone over the whole map. Local-only tessellation keeps the water info texture
    # and the dynamic water mesh in a window around the viewer, so their resolution
    # isn't spread over 20 km; lakes outside it render as static meshes.
    size_cm = meta["size_m"] * 100.0
    zone = actor_sub.spawn_actor_from_class(unreal.WaterZone, unreal.Vector(0, 0, 0))
    zone.set_actor_label("WaterZone")
    zone.set_editor_property("zone_extent", unreal.Vector2D(size_cm, size_cm))
    zone.set_editor_property("enable_local_only_tessellation", True)
    zone.set_editor_property("local_tessellation_extent", unreal.Vector(800000.0, 800000.0, 400000.0))
    # The water info texture masks each lake's edge. At the default 1024² its texels are
    # ~20 m and shorelines that meet flat ground show as a staircase; 4096² is ~5 m.
    zone.set_editor_property("render_target_resolution", unreal.IntPoint(4096, 4096))

    lake_assets = build_lake_assets()
    lakes = []
    alpine = 0
    for i, lake in enumerate(meta["lakes"]):
        if lake["area_km2"] < MIN_LAKE_KM2:
            continue
        if i not in LAKE_NAMES:
            alpine += 1
        if only is not None and i not in only:
            continue
        label = lake_label(i, lake, alpine)
        outline = [unreal.Vector2D(x, y) for x, y in lake["outline_cm"]]
        actor = unreal.WildernessBuildLibrary.create_water_body_lake(label, outline, lake["surface_z_cm"])
        if actor is None:
            raise RuntimeError(f"could not create {label}")
        apply_to_lake(actor, *lake_assets)
        lakes.append(actor)

    # The editor adds a WaterBrushManager with the first water body even though no lake
    # affects the landscape. Left in, it clamped the whole terrain into a ~120 m band at save.
    brushes = _actors_of("WaterBrushManager")
    if brushes:
        actor_sub.destroy_actors(brushes)
    unreal.log(f"Wilderness: built {len(lakes)} plugin lake(s), removed {len(brushes)} WaterBrushManager(s)")
    return lakes
