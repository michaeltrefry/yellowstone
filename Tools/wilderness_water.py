"""Lake water for the Wilderness maps: a single-layer-water material and per-lake
surface meshes (see UWildernessBuildLibrary::CreateLakeSurface).

Imported by the editor build scripts (build_tetons.py, test_water.py).
"""

import unreal

MATERIAL_DIR = "/Game/Water"
MATERIAL_NAME = "M_LakeWater"
MESH_DIR = "/Game/Water/Lakes"

LAKE_NAMES = {0: "JacksonLake", 1: "JennyLake", 2: "LeighLake"}
MIN_LAKE_KM2 = 0.03

mel = unreal.MaterialEditingLibrary

# Wind ripples as a tangent-space normal. Two noise fields drift in different
# directions; ripples flatten with distance so far water reads as a calm mirror
# (and doesn't shimmer).
RIPPLE_HLSL = r"""
struct F
{
    float hash(float2 p)
    {
        float3 p3 = frac(float3(p.xyx) * 0.1031);
        p3 += dot(p3, p3.yzx + 33.33);
        return frac((p3.x + p3.y) * p3.z);
    }
    float vnoise(float2 x)
    {
        float2 i = floor(x);
        float2 f = frac(x);
        float2 u = f * f * (3.0 - 2.0 * f);
        return lerp(lerp(hash(i), hash(i + float2(1, 0)), u.x),
                    lerp(hash(i + float2(0, 1)), hash(i + float2(1, 1)), u.x), u.y);
    }
    float waves(float2 p, float t)
    {
        float h = 0.0;
        h += 0.50 * vnoise(p / 3.1 + float2(0.21, 0.13) * t);
        h += 0.30 * vnoise(p / 1.3 + float2(-0.17, 0.29) * t);
        h += 0.15 * vnoise(p / 0.55 + float2(0.37, -0.23) * t);
        return h;
    }
};
F f;

float2 p = WorldPos.xy / 100.0;          // metres
float e = 0.05;
float h = f.waves(p, Time);
float dx = (f.waves(p + float2(e, 0), Time) - h) / e;
float dy = (f.waves(p + float2(0, e), Time) - h) / e;
float dist = length(WorldPos - CameraPos) / 100.0;
float strength = 0.10 * saturate(1.0 - dist / 1500.0);
return normalize(float3(-dx * strength, -dy * strength, 1.0));
"""


def _constant3(mat, rgb, x, y):
    node = mel.create_material_expression(mat, unreal.MaterialExpressionConstant3Vector, x, y)
    node.set_editor_property("constant", unreal.LinearColor(rgb[0], rgb[1], rgb[2], 1.0))
    return node


def _constant(mat, value, x, y):
    node = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, x, y)
    node.set_editor_property("r", value)
    return node


def _connect_input(src, dst, names):
    """Connect src to the first input of dst that accepts one of these names."""
    for name in names:
        if mel.connect_material_expressions(src, "", dst, name):
            return
    raise RuntimeError(f"no input named any of {names} on {dst.get_name()}")


def build_water_material():
    asset_path = f"{MATERIAL_DIR}/{MATERIAL_NAME}"
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        mat = unreal.load_asset(asset_path)
        # delete_all_material_expressions leaves custom output nodes behind, and a
        # second Single Layer Water output stops the material compiling.
        mel.delete_all_material_expressions(mat)
        for node in mel.get_material_expressions(mat):
            mel.delete_material_expression(mat, node)
        if mel.get_num_material_expressions(mat):
            raise RuntimeError(f"could not clear {asset_path}")
    else:
        mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            MATERIAL_NAME, MATERIAL_DIR, unreal.Material, unreal.MaterialFactoryNew()
        )


    world_pos = mel.create_material_expression(mat, unreal.MaterialExpressionWorldPosition, -1000, 300)
    camera = mel.create_material_expression(mat, unreal.MaterialExpressionCameraPositionWS, -1000, 400)
    time = mel.create_material_expression(mat, unreal.MaterialExpressionTime, -1000, 500)
    ripples = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, -600, 300)
    ripples.set_editor_property("code", RIPPLE_HLSL)
    ripples.set_editor_property("description", "Ripples")
    ripples.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)
    inputs = []
    for name in ("WorldPos", "CameraPos", "Time"):
        ci = unreal.CustomInput()
        ci.set_editor_property("input_name", name)
        inputs.append(ci)
    ripples.set_editor_property("inputs", inputs)
    mel.connect_material_expressions(world_pos, "", ripples, "WorldPos")
    mel.connect_material_expressions(camera, "", ripples, "CameraPos")
    mel.connect_material_expressions(time, "", ripples, "Time")
    mel.connect_material_property(ripples, "", unreal.MaterialProperty.MP_NORMAL)

    mel.connect_material_property(_constant3(mat, (0.0, 0.0, 0.0), -300, 0), "", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(_constant(mat, 0.02, -300, 100), "", unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(_constant(mat, 0.5, -300, 150), "", unreal.MaterialProperty.MP_SPECULAR)
    # Opacity blends a surface layer (foam) over the water; none here.
    mel.connect_material_property(_constant(mat, 0.0, -300, 200), "", unreal.MaterialProperty.MP_OPACITY)

    # Per-cm coefficients of a clear, cold mountain lake: red gone within a couple
    # of metres, blue carried deepest, and only faint scattering so deep water
    # reads dark and the reflections stand out.
    out = mel.create_material_expression(mat, unreal.MaterialExpressionSingleLayerWaterMaterialOutput, -300, 600)
    _connect_input(_constant3(mat, (0.0001, 0.00025, 0.0003), -600, 600), out,
                   ("ScatteringCoefficients", "Scattering Coefficients"))
    _connect_input(_constant3(mat, (0.0045, 0.0014, 0.0008), -600, 700), out,
                   ("AbsorptionCoefficients", "Absorption Coefficients"))
    _connect_input(_constant(mat, 0.1, -600, 800), out, ("PhaseG", "Phase G"))

    # Single Layer Water: depth-based absorption and scattering, refraction of the
    # lake bed, and Lumen reflections of the mountains. Set last: the material
    # doesn't compile as water until the water output node is wired.
    mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_SINGLE_LAYER_WATER)
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE)
    mat.set_editor_property("two_sided", False)
    mel.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat)
    return mat


def lake_label(index, lake, alpine_count):
    if index in LAKE_NAMES:
        return LAKE_NAMES[index]
    return f"Lake_{lake['elevation_m']:.0f}m_{alpine_count}"


def build_lakes(meta, only=None, mesh_dir=MESH_DIR):
    """Create a surface for every lake in teton_terrain.json at least MIN_LAKE_KM2
    in area (or just the lake indices in `only`), with meshes saved in mesh_dir,
    which must not hold meshes of the same names. Returns the lake actors."""
    material = build_water_material()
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
        actor = unreal.WildernessBuildLibrary.create_lake_surface(
            label, outline, lake["surface_z_cm"], material, mesh_dir
        )
        if actor is None:
            raise RuntimeError(f"could not create {label}")
        lakes.append(actor)
    unreal.log(f"Wilderness: built {len(lakes)} lake surface(s)")
    return lakes
