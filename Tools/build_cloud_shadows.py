"""Moving cloud shadows on the ground (WILD-16): the two materials the game uses.

Run in the editor (build_tetons.py calls build(); Tools/build_cloud_shadows.sh runs this file
on its own). Neither material depends on a map, so rebuilding them touches no map.

What it makes (in /Game/Terrain, the project's own folder; both reference engine content only):
- M_CloudShadowMap: an unlit material that the game draws into a 512 x 512 render target every
  0.1 s (UWildernessCloudShadows, Source/Wilderness/WildernessCloudShadows.cpp). Each texel is
  one sun ray, named by where it crosses the plane Z = 0; the material marches it through the
  cloud layer (CloudSteps altitudes) and writes the light that gets through, exp(-optical
  depth). The cloud density is the engine's own cloud material, m_SimpleVolumetricCloud,
  rebuilt in CLOUD_HLSL: the same layout texture, height profiles and 3D noise, the same wind,
  coverage and density. The game copies those parameters and textures from the clouds' own
  material, so the shadows fall where the clouds are and drift with them.
- M_CloudShadowLight: the sun's light function. It follows each lit point's sun ray down to
  Z = 0, reads the render target there and dims the sun by it (CloudShadowStrength). A light
  function scales only the sun's direct light, on everything it lights: terrain, grass, trees
  and water, with no change to their materials; the sky light and bounce light stay.

The engine's own cloud shadow map does the same thing exactly, but cost about 3 ms a frame
(WILD-15 turned it off with r.VolumetricCloud.ShadowMap=0, Config/DefaultEngine.ini).
"""

import os
import sys

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
sys.path.insert(0, os.path.join(PROJECT, "Tools"))

TERRAIN_DIR = "/Game/Terrain"
MAP_MATERIAL = "M_CloudShadowMap"
LIGHT_MATERIAL = "M_CloudShadowLight"
CLOUD_DIR = "/Engine/EngineSky/VolumetricClouds"
# Altitudes sampled along each sun ray. The cloud types sit in thin bands of the layer; with 16
# steps the light that gets through is within 0.04 (RMS) of a 48-step march.
CLOUD_STEPS = 16

mel = unreal.MaterialEditingLibrary
assets = unreal.AssetToolsHelpers.get_asset_tools()
eal = unreal.EditorAssetLibrary


def log(msg):
    unreal.log(f"Wilderness cloud shadows: {msg}")


# The density of m_SimpleVolumetricCloud at one point, as its material graph computes it
# (storm, lightning, the third noise and the global cloud mask are left out: all off in that
# material's defaults and in the Tetons map):
#   layout position S = world / GlobalScale + (0.5, 0.5, 0) - placement
#   wind W = WindControls.rgb * WindControls.a * time / (pattern width / GlobalScale * 1000)
#   n2 = noise.r at S * Noise2.rgb + Noise2.a * W
#   n1 = noise.g at S * Noise1.rgb + Noise1.a * W + (a, a, b) * (n2 - Bias.g) * Strength.g,
#        a = 0.95 * altitude + 0.05, b = (2 |a - 0.5|)^2 (altitude: 0..1 in the layer)
#   p  = layout pattern at S.xy - 0.5 (r, g, b: three cloud types)
#   density = GlobalDensity * max(p * CloudType) * (max(profile(altitude, p) * CloudType) - 0.5
#             + (n1 - Bias.r + Coverage) * Strength.r), per metre, 0..1.
CLOUD_HLSL = r"""
float3 L = normalize(SunDir.xyz);
if (L.z < 0.01)
    return 1.0;
float2 Q = Origin.xy + UV * WindowSize;           // where this sun ray crosses Z = 0 (cm)
float gs = GlobalScale * 100000.0;                // km -> cm
float3 W = Wind.rgb * WindA * CloudTime / max(PatternSize / GlobalScale * 1000.0, 1e-3);
int n = (int)clamp(Steps, 1.0, 64.0);
float bottom = LayerBottomKm * 100000.0;
float height = LayerHeightKm * 100000.0;
float stepM = LayerHeightKm * 1000.0 / n / L.z;   // metres of sun ray per step
bool oneScale = TypeScale.g == TypeScale.r && TypeScale.b == TypeScale.r;
float od = 0.0;
for (int k = 0; k < n; k++)
{
    float alt = (k + 0.5) / n;
    float h = bottom + alt * height;
    float3 P = float3(Q + L.xy * (h / L.z), h);
    float3 S = P / gs + float3(0.5, 0.5, 0.0) - Placement.rgb;
    float n2 = Noise.SampleLevel(NoiseSampler, S * N2.rgb + N2A * W, 0).r;
    float a = 0.95 * alt + 0.05;
    float b = (2.0 * abs(a - 0.5)) * (2.0 * abs(a - 0.5));
    float d2 = (n2 - Bias.g) * Strength.g;
    float n1 = Noise.SampleLevel(NoiseSampler, S * N1.rgb + N1A * W + float3(a, a, b) * d2, 0).g;
    float2 puv = S.xy - 0.5;
    float3 p;
    if (oneScale)
        p = Pattern.SampleLevel(PatternSampler, puv * TypeScale.r, 0).rgb;
    else
        p = float3(Pattern.SampleLevel(PatternSampler, puv * TypeScale.r, 0).r,
                   Pattern.SampleLevel(PatternSampler, puv * TypeScale.g, 0).g,
                   Pattern.SampleLevel(PatternSampler, puv * TypeScale.b, 0).b);
    float3 pr = float3(Profile.SampleLevel(ProfileSampler, float2(alt, p.r), 0).r,
                       Profile.SampleLevel(ProfileSampler, float2(alt, p.g), 0).g,
                       Profile.SampleLevel(ProfileSampler, float2(alt, p.b), 0).b) * CloudType.rgb;
    float3 pt = p * CloudType.rgb;
    float g = max(pt.r, max(pt.g, pt.b));
    float shape = max(pr.r, max(pr.g, pr.b)) - 0.5 + (n1 - Bias.r + Coverage) * Strength.r;
    od += saturate(Density * g * shape) * stepM;
}
return exp(-od);
"""

# The sun's light function: the light that gets through along this point's sun ray, from the
# render target, faded to none over the outer tenth of the window so its edge never shows.
LIGHT_HLSL = r"""
float3 L = normalize(SunDir.xyz);
if (L.z < 0.01)
    return 1.0;
float2 Q = WorldPos.xy - L.xy * (WorldPos.z / L.z);
float2 uv = (Q - Origin.xy) / WindowSize;
float t = ShadowMap.SampleLevel(ShadowMapSampler, uv, 0).r;
float2 e = min(uv, 1.0 - uv);
float edge = saturate(min(e.x, e.y) / 0.1);
return lerp(1.0, t, edge * Strength);
"""


def fresh_material(name):
    path = f"{TERRAIN_DIR}/{name}"
    if eal.does_asset_exist(path):
        mat = unreal.load_asset(path)
        # One delete_all_material_expressions call leaves about half of them (UE 5.8).
        for _ in range(32):
            if mel.get_num_material_expressions(mat) == 0:
                break
            mel.delete_all_material_expressions(mat)
        if mel.get_num_material_expressions(mat):
            raise RuntimeError(f"could not clear {path}")
        return mat
    return assets.create_asset(name, TERRAIN_DIR, unreal.Material, unreal.MaterialFactoryNew())


def scalar(mat, name, value, x, y):
    e = mel.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, x, y)
    e.set_editor_property("parameter_name", name)
    e.set_editor_property("default_value", value)
    return e


def vector(mat, name, value, x, y):
    e = mel.create_material_expression(mat, unreal.MaterialExpressionVectorParameter, x, y)
    e.set_editor_property("parameter_name", name)
    e.set_editor_property("default_value", unreal.LinearColor(*value))
    return e


def engine_texture(path):
    """An engine texture the materials need; raises if the engine moved it (load_asset gives None
    and the material would compile but sample nothing)."""
    tex = unreal.load_asset(path)
    if tex is None:
        raise RuntimeError(f"engine texture {path} not found")
    return tex


def texture(mat, name, tex, sampler_type, x, y, clamp=False):
    e = mel.create_material_expression(mat, unreal.MaterialExpressionTextureObjectParameter, x, y)
    e.set_editor_property("parameter_name", name)
    e.set_editor_property("texture", tex)
    e.set_editor_property("sampler_type", sampler_type)
    if clamp:
        e.set_editor_property("sampler_source", unreal.SamplerSourceMode.SSM_CLAMP_WORLD_GROUP_SETTINGS)
    return e


def custom(mat, desc, code, inputs, x, y):
    c = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, x, y)
    c.set_editor_property("code", code)
    c.set_editor_property("description", desc)
    c.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT1)
    cis = []
    for name in inputs:
        ci = unreal.CustomInput()
        ci.set_editor_property("input_name", name)
        cis.append(ci)
    c.set_editor_property("inputs", cis)
    for name, src in inputs.items():
        # A vector parameter's main output is its RGB; (node, "A") connects its alpha.
        node, out = src if isinstance(src, tuple) else (src, "")
        mel.connect_material_expressions(node, out, c, name)
    return c


def finish(mat, name):
    mel.recompile_material(mat)
    stats = mel.get_statistics(mat)
    log(f"{name}: {stats.num_pixel_shader_instructions} pixel shader instructions, {stats.num_samplers} samplers")
    if stats.num_pixel_shader_instructions <= 0:
        raise RuntimeError(f"{name} did not compile; see LogMaterial / LogShaderCompilers above")
    if not eal.save_loaded_asset(mat, False):
        raise RuntimeError(f"could not save {name}")
    return mat


def build_map_material():
    """M_CloudShadowMap. Parameters named after m_SimpleVolumetricCloud's are copied from the
    clouds' material by the game; the defaults here are that material's."""
    mat = fresh_material(MAP_MATERIAL)
    mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    st = unreal.MaterialSamplerType
    x = -1200
    inputs = {
        "UV": mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, x, -600),
        "Origin": vector(mat, "WindowOrigin", (0.0, 0.0, 0.0, 0.0), x, -500),
        "WindowSize": scalar(mat, "WindowSize", 4.0e6, x, -400),
        "CloudTime": scalar(mat, "CloudTime", 0.0, x, -300),
        "SunDir": vector(mat, "SunDirection", (0.0, 0.0, 1.0, 0.0), x, -200),
        "LayerBottomKm": scalar(mat, "LayerBottomKm", 5.0, x, -100),
        "LayerHeightKm": scalar(mat, "LayerHeightKm", 10.0, x, 0),
        "Steps": scalar(mat, "CloudSteps", float(CLOUD_STEPS), x, 100),
        "PatternSize": scalar(mat, "PatternSize", 1024.0, x, 200),
        "GlobalScale": scalar(mat, "Layout_CloudGlobalScale", 256.0, x, 300),
        "Wind": vector(mat, "Layout_WindControls", (1.0, 1.0, 0.5, 1.0 / 3.0), x, 400),
        "N1": vector(mat, "Noise1_Coordinates", (4.167, 4.444, 9.091, 7.0), x, 500),
        "N2": vector(mat, "Noise2_Coordinates", (60.0, 60.0, 75.0, -6.0), x, 600),
        "Bias": vector(mat, "Noise_Bias", (0.5, 0.8, 0.5, 0.0), x, 700),
        "Strength": vector(mat, "Noise_Strength", (0.8, 0.08, 0.03, 2.5), x, 800),
        "CloudType": vector(mat, "Layout_CloudType", (1.0, 1.0, 1.0, 2.0), x, 900),
        "TypeScale": vector(mat, "Layout_CloudPerTypeScale", (1.0, 1.0, 1.0, 1.0), x, 1000),
        "Placement": vector(mat, "Layout_GlobalTexturePlacement", (0.0, 0.0, 0.0, 0.0), x, 1100),
        "Coverage": scalar(mat, "Cloud_GlobalCoverage", -0.2, x, 1200),
        "Density": scalar(mat, "Cloud_GlobalDensity", 0.008, x, 1300),
        "Pattern": texture(mat, "Layout_CloudGlobalPattern", engine_texture(f"{CLOUD_DIR}/T_CloudPattern"),
                           st.SAMPLERTYPE_LINEAR_COLOR, x, 1400),
        "Profile": texture(mat, "Layout_CloudHeightProfile", engine_texture(f"{CLOUD_DIR}/T_Profile_08"),
                           st.SAMPLERTYPE_LINEAR_COLOR, x, 1500),
        "Noise": texture(mat, "Noise_Texture3D", engine_texture(f"{CLOUD_DIR}/VT_PerlinWorley_Balanced"),
                         st.SAMPLERTYPE_COLOR, x, 1600),
    }
    for name in ("Wind", "N1", "N2"):
        inputs[name + "A"] = (inputs[name], "A")
    node = custom(mat, "CloudShadowMap", CLOUD_HLSL, inputs, -500, 0)
    mel.connect_material_property(node, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    return finish(mat, MAP_MATERIAL)


def build_light_material():
    """M_CloudShadowLight, the sun's light function. ShadowMap defaults to white (no shadow);
    the game sets the render target and the window."""
    mat = fresh_material(LIGHT_MATERIAL)
    mat.set_editor_property("material_domain", unreal.MaterialDomain.MD_LIGHT_FUNCTION)
    x = -900
    inputs = {
        "WorldPos": mel.create_material_expression(mat, unreal.MaterialExpressionWorldPosition, x, -300),
        "ShadowMap": texture(mat, "ShadowMap", engine_texture("/Engine/EngineResources/WhiteSquareTexture"),
                             unreal.MaterialSamplerType.SAMPLERTYPE_COLOR, x, -200, clamp=True),
        "Origin": vector(mat, "WindowOrigin", (0.0, 0.0, 0.0, 0.0), x, -100),
        "WindowSize": scalar(mat, "WindowSize", 4.0e6, x, 0),
        "SunDir": vector(mat, "SunDirection", (0.0, 0.0, 1.0, 0.0), x, 100),
        "Strength": scalar(mat, "CloudShadowStrength", 1.0, x, 200),
    }
    node = custom(mat, "CloudShadowLight", LIGHT_HLSL, inputs, -400, 0)
    mel.connect_material_property(node, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    return finish(mat, LIGHT_MATERIAL)


def build():
    build_map_material()
    build_light_material()
    log(f"built {TERRAIN_DIR}/{MAP_MATERIAL} and {TERRAIN_DIR}/{LIGHT_MATERIAL}")


if __name__ == "__main__":
    try:
        build()
    except Exception:
        # Log it here: quitting below ends the process before the error would reach the log.
        import traceback
        unreal.log_error(traceback.format_exc())
    finally:
        # Quit even when build() fails, so build_cloud_shadows.sh does not wait on an open editor;
        # the missing "built" line marks the failure.
        unreal.WildernessBuildLibrary.quit_editor_now()
