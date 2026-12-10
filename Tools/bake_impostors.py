"""Octahedral impostors of the full-size pines (WILD-23), baked in the editor.

From the air the pack's billboards (two crossed vertical cards and a horizontal one) read as
flat paper cut-outs. An impostor is one camera-facing quad whose material picks, for the
direction it is seen from, pictures of the real mesh taken from that direction, so the tree
keeps its shape and its lighting (the pictures hold base colour and normals, lit live) from
the ground and from above.

For every full-size near mesh of a kind with far meshes (lodgepole_pine and the spruce that use
its meshes; see Tools/nature_assets.json) this script makes, in IMPOSTOR_ROOT/<mesh name>/:

- T_<mesh>_ImpColor: FRAMES x FRAMES pictures of the mesh (the square root of the base colour:
  a render target saved as an sRGB texture fails the texture build in UE 5.8), one per view
  direction on a hemi-octahedral grid (directions from the horizon to straight down).
- T_<mesh>_ImpNormal: the same pictures' normals (RG, in each picture's own axes) and coverage (B).
- SM_<mesh>_Impostor: a vertical quad around the tree (Nanite), placed with the tree's own
  transform; its material turns it towards the camera (world position offset).
- MI_<mesh>_Impostor: MATERIAL with those textures and the quad's size.

These are made from Fab meshes, so IMPOSTOR_ROOT is a top-level Content folder that is not
ours: .gitignore and Tools/check_fab.py keep it out of git. MATERIAL (/Game/Nature) is our own
math and engine textures only, and is committed; this script makes it.

How the pictures are taken: all FRAMES x FRAMES copies of the mesh stand in one grid, each
turned so that its view direction faces one orthographic scene capture, which renders the grid
at CAPTURE x CAPTURE (base colour, normals, depth) in one go. A shader pass then shrinks that
to ATLAS x ATLAS, averaging the covered pixels and spreading colour into the empty ones (so
filtering at the edges does not darken them). Nanite simplifies the needles away when a tree
is drawn small (r.Nanite.MaxPixelsPerEdge), so the capture is large and runs with
r.Nanite.MaxPixelsPerEdge 1.

Scene captures of Nanite meshes render nothing until the editor has ticked a few frames, and
-ExecutePythonScript runs before that (and exits when the script returns). So this runs from
-ExecCmds="py ..." and does its work from a tick callback: Tools/bake_impostors.sh.
IMPOSTOR_REBAKE=1 rebakes meshes that already have impostors (and rebuilds MATERIAL);
IMPOSTOR_MESHES=a,b only those mesh names (an unknown name fails the run).

MATERIAL is rebuilt and saved only when it is missing, when the hash of its HLSL and settings
(material_hash, kept in the asset's MATERIAL_HASH_TAG metadata) has changed, or on
IMPOSTOR_REBAKE, so a run with nothing to bake leaves the committed asset untouched.

An impostor is drawn only when its quad's material slot 0 is its own material instance and
that instance reads its own two atlases (impostor_problem; build_nature.py checks the same
before it uses one). The bake saves the textures, then the instance, then the quad with the
instance already set, so a run that stops part-way leaves no quad that would draw nothing.

The runtime side (the material's two HLSL nodes) must use the same grid, frame axes and
cell size; the functions below are shared with Tools/test_bake_impostors.py.
"""

import math
import os
import sys

try:
    import unreal
except ImportError:  # the unit tests import the plain-Python helpers
    unreal = None

if unreal is not None:
    PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
    sys.path.insert(0, os.path.join(PROJECT, "Tools"))
import nature_assets  # noqa: E402

IMPOSTOR_ROOT = "/Game/FabImpostors"
MATERIAL = "/Game/Nature/M_PineImpostor"
FRAMES = 12          # pictures per side of the hemi-octahedral grid
ATLAS = 2048         # texture size
CAPTURE = 8192       # capture size (4 capture pixels per texture pixel each way)
CELL_MARGIN = 1.04   # a picture's side over the tree's bounding-sphere diameter
SAPLING_MAX_M = 4.0  # as build_nature: shorter meshes are saplings, which get no far mesh
# Pixels whose captured depth is past this many cm (from the capture plane) are background.
CAPTURE_DISTANCE = 100000.0
BACKGROUND_DEPTH = 2.0 * CAPTURE_DISTANCE
# Ticks to capture before the kept capture, so Nanite streams the meshes in and the material
# shaders are ready.
WARMUP_TICKS = 90
# Where the copies stand while they are captured: far above the starter map's sky and clouds
# (the capture shows only them).
BAKE_ORIGIN = (0.0, 0.0, 3000000.0)
# Upper bound of the material's world position offset (cm): Nanite clamps the offset to it and
# widens its culling bounds by it.
MAX_WPO_CM = 3000.0
# The sharpest-allowed texture detail for far trees: mips averaged further leave a thin crown's
# coverage under the 0.5 cut-off, and far forest vanished (WILD-23). Reading a sharper mip keeps
# the coverage right on average; temporal anti-aliasing smooths the rest.
MAX_MIP = 2.0
# Metadata tag on MATERIAL holding material_hash() of the build that made it.
MATERIAL_HASH_TAG = "WildernessImpostorHash"


# --- the grid (plain Python, shared with the HLSL below and the tests) ------------------

def normalize(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v)


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def frame_direction(i, j, n=FRAMES):
    """Unit direction (tree space, from the tree towards the viewer) of picture column i, row j:
    the hemi-octahedral grid point o = (2i/(n-1)-1, 2j/(n-1)-1). The grid's corners are on the
    horizon, its middle points straight down."""
    ox, oy = 2.0 * i / (n - 1) - 1.0, 2.0 * j / (n - 1) - 1.0
    px, py = (ox + oy) * 0.5, (ox - oy) * 0.5
    return normalize((px, py, 1.0 - abs(px) - abs(py)))


def grid_position(d, n=FRAMES):
    """Inverse of frame_direction for any direction with d.z >= 0: (column, row) as floats."""
    s = abs(d[0]) + abs(d[1]) + d[2]
    px, py = d[0] / s, d[1] / s
    ox, oy = px + py, px - py
    return ((ox * 0.5 + 0.5) * (n - 1), (oy * 0.5 + 0.5) * (n - 1))


def pixel_cells(v, n=FRAMES):
    """Python port of CELL_SELECT_HLSL (the pixel stage's choice of pictures): for a view
    direction v (tree space, from the tree towards the viewer), the three grid cells
    (column, row) of the grid triangle that v falls in and their weights. The weighted mean
    of the cells is grid_position(v), so the blend moves smoothly across the grid.
    test_bake_impostors.py pins the HLSL this was written against: change both together."""
    vx, vy, vz = v[0], v[1], max(v[2], 0.0)
    t = abs(vx) + abs(vy) + vz
    px, py = vx / t, vy / t
    gx, gy = ((px + py) * 0.5 + 0.5) * (n - 1.0), ((px - py) * 0.5 + 0.5) * (n - 1.0)
    bx, by = (min(max(math.floor(g), 0.0), n - 2.0) for g in (gx, gy))
    fx, fy = (min(max(g - b, 0.0), 1.0) for g, b in ((gx, bx), (gy, by)))
    if fx + fy < 1.0:
        return [(bx, by), (bx + 1, by), (bx, by + 1)], [1.0 - fx - fy, fx, fy]
    return [(bx + 1, by + 1), (bx + 1, by), (bx, by + 1)], [fx + fy - 1.0, 1.0 - fy, 1.0 - fx]


def frame_axes(d):
    """(right, up) of the picture seen from direction d: up is world up projected onto the
    picture plane, right = d x up (so right, up, d map to the capture's +Y, +Z, -X)."""
    up = (-d[0] * d[2], -d[1] * d[2], 1.0 - d[2] * d[2])
    if math.sqrt(dot(up, up)) < 1e-4:
        up = (-1.0, 0.0, 0.0)
    up = normalize(up)
    return normalize(cross(d, up)), up


def copy_rotation_axes(d):
    """Where the tree's X, Y and Z axes go when its copy is turned so that d faces the capture
    (which looks along +X, right +Y, up +Z): the rotation maps right -> +Y, up -> +Z, d -> -X."""
    right, up = frame_axes(d)
    return tuple((-d[k], right[k], up[k]) for k in range(3))


def cell_centre(i, j, cell, n=FRAMES):
    """Capture-plane offset (Y, Z) of picture (i, j): column i to the right, row j downwards."""
    return ((i + 0.5 - n * 0.5) * cell, (n * 0.5 - j - 0.5) * cell)


def tree_box(lo, hi):
    """The quad and picture sizes for a mesh with bounds lo..hi (cm): the centre, the half
    width a (the bounds' horizontal half diagonal), the half height c, the bounding-sphere
    radius and the picture size."""
    centre = tuple((l + h) * 0.5 for l, h in zip(lo, hi))
    a = math.hypot(hi[0] - lo[0], hi[1] - lo[1]) * 0.5
    c = (hi[2] - lo[2]) * 0.5
    radius = math.hypot(a, c)
    return centre, a, c, radius, 2.0 * radius * CELL_MARGIN


def mesh_name(mesh_path):
    return mesh_path.rsplit("/", 1)[1]


def impostor_paths(mesh_path):
    """Asset paths of the impostor of the near mesh mesh_path."""
    name = mesh_name(mesh_path)
    base = name[3:] if name.startswith("SM_") else name
    folder = f"{IMPOSTOR_ROOT}/{name}"
    return {"folder": folder, "mesh": f"{folder}/SM_{base}_Impostor", "material": f"{folder}/MI_{base}_Impostor",
            "color": f"{folder}/T_{base}_ImpColor", "normal": f"{folder}/T_{base}_ImpNormal"}


MISSING = "not baked"


def impostor_problem(paths, quad_exists, mi_exists, slot0, atlases):
    """Why the impostor with these impostor_paths cannot be drawn, or None if it can.
    slot0 is the package path of the quad's material slot 0, atlases those of the instance's
    ColorAtlas and NormalAtlas (None where unset). A quad still on the parent material reads
    the engine's black placeholder atlases: coverage 0, so its trees would vanish."""
    if not quad_exists and not mi_exists:
        return MISSING
    if not quad_exists:
        return f"no quad mesh {paths['mesh']}"
    if not mi_exists:
        return f"no material instance {paths['material']}"
    if slot0 != paths["material"]:
        return f"its quad's material slot 0 is {slot0}, not {paths['material']}"
    for key, got in zip(("color", "normal"), atlases):
        if got != paths[key]:
            return f"its {key} atlas is {got}, not {paths[key]}"
    return None


def _package(obj):
    return obj.get_path_name().split(".")[0] if obj else None


def check_impostor(mesh_path):
    """impostor_problem for the near mesh mesh_path, read from the assets (editor only)."""
    lib = unreal.EditorAssetLibrary
    paths = impostor_paths(mesh_path)
    quad_exists, mi_exists = lib.does_asset_exist(paths["mesh"]), lib.does_asset_exist(paths["material"])
    slot0, atlases = None, (None, None)
    if quad_exists and mi_exists:
        quad = unreal.load_asset(paths["mesh"])
        mi = unreal.load_asset(paths["material"])
        slot0 = _package(quad.get_material(0)) if isinstance(quad, unreal.StaticMesh) else None
        if isinstance(mi, unreal.MaterialInstanceConstant):
            get = unreal.MaterialEditingLibrary.get_material_instance_texture_parameter_value
            atlases = tuple(_package(get(mi, n)) if lib.does_asset_exist(paths[k]) else None
                            for n, k in (("ColorAtlas", "color"), ("NormalAtlas", "normal")))
    return impostor_problem(paths, quad_exists, mi_exists, slot0, atlases)


# --- HLSL ----------------------------------------------------------------------------------

# Shared by both nodes: the picture axes (frame_axes above) and the grid (frame_direction).
COMMON_HLSL = r"""
struct ImpGrid
{
    float3 Up(float3 d)
    {
        float3 u = float3(-d.x * d.z, -d.y * d.z, 1.0 - d.z * d.z);
        float l = length(u);
        return l > 1e-4 ? u / l : float3(-1.0, 0.0, 0.0);
    }
    float3 Dir(float2 cell, float n)
    {
        float2 o = cell / (n - 1.0) * 2.0 - 1.0;
        float2 p = float2(o.x + o.y, o.x - o.y) * 0.5;
        return normalize(float3(p, 1.0 - abs(p.x) - abs(p.y)));
    }
};
ImpGrid G;
"""

# Vertex stage (World Position Offset). The quad's vertices sit at the tree centre +-QuadA along
# the quad (its normal is the tree's local +Y) and +-QuadC up; UV0 says which corner. The node
# finds the centre, turns the quad towards the viewer (the camera, or the light in a shadow
# view) and sizes it to the tree's silhouette seen from there: QuadA wide and
# QuadC cos(e) + QuadA sin(e) tall at elevation e, plus the perspective of the tree's depth.
# Outputs for the pixel stage: the corner in tree units (Q), the view direction in tree space
# (VL), the tree's +Y axis (NXY) and the texture mip (Mip).
# Merged HLOD meshes have no instance transform: their scale reads 1, and the tree axes come from
# the vertex normal, which the merge keeps.
VS_HLSL = COMMON_HLSL + r"""
float s = max(length(LocalUp), 1e-3);
float3 N = normalize(float3(VN.xy, 0.0) + float3(1e-6, 0.0, 0.0));
float3 X = float3(N.y, -N.x, 0.0);
float2 sgn = float2(UV.x * 2.0 - 1.0, 1.0 - UV.y * 2.0);
float3 C = WorldPos - s * (sgn.x * QuadA * X + float3(0.0, 0.0, sgn.y * QuadC));
bool ortho = ResolvedView.ViewToClip[3][3] >= 1.0;
float3 v = ortho ? -ResolvedView.ViewForward : normalize(CamPos - C);
float3 up = G.Up(v);
float3 right = cross(v, up);
float sinE = abs(v.z);
float cosE = sqrt(saturate(1.0 - v.z * v.z));
float2 ext = float2(QuadA, QuadC * cosE + QuadA * sinE);
if (!ortho)
{
    float D = length(CamPos - C);
    float depth = s * (QuadC * sinE + QuadA * cosE);
    ext *= D / max(D - depth, 0.25 * D);
}
float2 q = sgn * ext;
Q = q;
VL = float3(dot(v, X), dot(v, N), v.z);
NXY = N.xy;
// Texture detail for the view being drawn: its pixels per cm at the tree (the projection scale
// over the distance, or alone in an orthographic view such as a directional light's shadow,
// whose texels the virtual shadow map already sizes to about one screen pixel).
float pxPerCm = 0.5 * ResolvedView.ViewSizeAndInvSize.y * ResolvedView.ViewToClip[1][1]
    / (ortho ? 1.0 : max(length(CamPos - C), 1.0));
float texPerCm = (AtlasSize / Frames) / CellSize;
Mip = clamp(log2(texPerCm / max(pxPerCm * s, 1e-6)), 0.0, MaxMip);
return C + s * (q.x * right + q.y * up) - WorldPos;
"""

# The pixel stage's choice of pictures: the grid triangle the view direction v falls in, and
# the weights of its three cells (ported to Python as pixel_cells; keep the two in step).
CELL_SELECT_HLSL = r"""float2 p = v.xy / (abs(v.x) + abs(v.y) + v.z);
float2 g = (float2(p.x + p.y, p.x - p.y) * 0.5 + 0.5) * (Frames - 1.0);
float2 b = clamp(floor(g), 0.0, Frames - 2.0);
float2 f = saturate(g - b);
float2 cells[3];
float w[3];
if (f.x + f.y < 1.0)
{
    cells[0] = b; cells[1] = b + float2(1, 0); cells[2] = b + float2(0, 1);
    w[0] = 1.0 - f.x - f.y; w[1] = f.x; w[2] = f.y;
}
else
{
    cells[0] = b + 1.0; cells[1] = b + float2(1, 0); cells[2] = b + float2(0, 1);
    w[0] = f.x + f.y - 1.0; w[1] = 1.0 - f.y; w[2] = 1.0 - f.x;
}
"""

# Pixel stage: the three pictures nearest the view direction (a triangle of the grid, weighted
# by where the direction falls in it). Each is read where the view ray through this pixel
# crosses that picture's plane. Returns base colour; NormalWS and Opacity (coverage).
PS_HLSL = COMMON_HLSL + r"""
float3 v = VL;
v.z = max(v.z, 0.0);
v = normalize(v + float3(0.0, 0.0, 1e-5));
float3 up = G.Up(v);
float3 right = cross(v, up);
float3 P = Q.x * right + Q.y * up;
""" + CELL_SELECT_HLSL + r"""float texels = AtlasSize / Frames;
float3 col = 0.0;
float3 nrm = 0.0;
float cov = 0.0;
[unroll]
for (int i = 0; i < 3; i++)
{
    float3 d = G.Dir(cells[i], Frames);
    float3 fu = G.Up(d);
    float3 fr = cross(d, fu);
    float3 Pf = P - v * (dot(P, d) / max(dot(v, d), 0.2));
    float2 fuv = float2(dot(Pf, fr), -dot(Pf, fu)) / CellSize + 0.5;
    fuv = clamp(fuv, 1.0 / texels, 1.0 - 1.0 / texels);
    float2 auv = (cells[i] + fuv) / Frames;
    float3 c = ColorTex.SampleLevel(ColorTexSampler, auv, Mip).rgb;
    c *= c;
    float3 n = NormalTex.SampleLevel(NormalTexSampler, auv, Mip).rgb;
    float2 nxy = n.xy * 2.0 - 1.0;
    float3 nf = float3(nxy, sqrt(saturate(1.0 - dot(nxy, nxy))));
    col += w[i] * c;
    cov += w[i] * n.b;
    nrm += w[i] * (nf.x * fr + nf.y * fu + nf.z * d);
}
float3 X = float3(NXY.y, -NXY.x, 0.0);
float3 Y = float3(NXY.x, NXY.y, 0.0);
NormalWS = normalize(nrm.x * X + nrm.y * Y + float3(0.0, 0.0, nrm.z) + 1e-6);
Opacity = cov;
return col;
"""

# The bake's shrinking pass (drawn into the ATLAS-sized targets): Mode 0 writes base colour,
# Mode 1 the picture-space normal (RG) and coverage (B). The capture looks along +X with +Y
# right and +Z up, so a world normal n is (n.y, n.z, -n.x) in picture axes.
COMPOSITE_HLSL = r"""
float scale = InSize / OutSize;
int taps = (int)scale;
float2 first = (floor(UV * OutSize) * scale + 0.5) / InSize;
float3 c = 0.0;
float3 n = 0.0;
float cov = 0.0;
for (int y = 0; y < taps; y++)
{
    for (int x = 0; x < taps; x++)
    {
        float2 t = first + float2(x, y) / InSize;
        if (Dep.SampleLevel(DepSampler, t, 0).r < Background)
        {
            cov += 1.0;
            c += Bc.SampleLevel(BcSampler, t, 0).rgb;
            n += Nrm.SampleLevel(NrmSampler, t, 0).rgb;
        }
    }
}
float coverage = cov / (taps * taps);
if (cov == 0.0)
{
    // Spread colour and normal into the empty pixels around the tree, from the nearest ring
    // that has any, so filtering and mips do not pull in black.
    float2 centre = (floor(UV * OutSize) + 0.5) / OutSize;
    for (int r = 1; r <= 6 && cov == 0.0; r++)
    {
        for (int k = 0; k < 16; k++)
        {
            float a = k * 0.39269908;
            float2 t = centre + float2(cos(a), sin(a)) * r / OutSize;
            if (Dep.SampleLevel(DepSampler, t, 0).r < Background)
            {
                cov += 1.0;
                c += Bc.SampleLevel(BcSampler, t, 0).rgb;
                n += Nrm.SampleLevel(NrmSampler, t, 0).rgb;
            }
        }
    }
}
if (cov == 0.0)
    return Mode < 0.5 ? sqrt(float3(0.05, 0.06, 0.04)) : float3(0.5, 0.5, 0.0);
c /= cov;
n = normalize(n + 1e-6);
float3 nf = float3(n.y, n.z, -n.x);
if (Mode < 0.5)
    return sqrt(c);
return float3(nf.xy * 0.5 + 0.5, coverage);
"""


def log(msg):
    unreal.log(f"Wilderness impostors: {msg}")


# --- materials -----------------------------------------------------------------------------

def _clear(mat):
    mel = unreal.MaterialEditingLibrary
    # One delete_all_material_expressions call leaves about half of them (UE 5.8).
    for _ in range(32):
        if mel.get_num_material_expressions(mat) == 0:
            return
        mel.delete_all_material_expressions(mat)
    raise RuntimeError(f"could not clear {mat.get_path_name()}")


def _custom(mat, desc, code, output_type, inputs, extra_outputs, x, y):
    mel = unreal.MaterialEditingLibrary
    c = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, x, y)
    c.set_editor_property("code", code)
    c.set_editor_property("description", desc)
    c.set_editor_property("output_type", output_type)
    cis = []
    for name in inputs:
        ci = unreal.CustomInput()
        ci.set_editor_property("input_name", name)
        cis.append(ci)
    c.set_editor_property("inputs", cis)
    outs = []
    for name, t in extra_outputs:
        co = unreal.CustomOutput()
        co.set_editor_property("output_name", name)
        co.set_editor_property("output_type", t)
        outs.append(co)
    c.set_editor_property("additional_outputs", outs)
    return c


def _scalar(mat, name, value, x, y):
    e = unreal.MaterialEditingLibrary.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, x, y)
    e.set_editor_property("parameter_name", name)
    e.set_editor_property("default_value", value)
    return e


def _texture(mat, name, tex, sampler_type, x, y):
    e = unreal.MaterialEditingLibrary.create_material_expression(mat, unreal.MaterialExpressionTextureObjectParameter, x, y)
    e.set_editor_property("parameter_name", name)
    e.set_editor_property("texture", tex)
    e.set_editor_property("sampler_type", sampler_type)
    e.set_editor_property("sampler_source", unreal.SamplerSourceMode.SSM_CLAMP_WORLD_GROUP_SETTINGS)
    return e


def _compiled(mat, name):
    mel = unreal.MaterialEditingLibrary
    mel.recompile_material(mat)
    stats = mel.get_statistics(mat)
    if stats.num_pixel_shader_instructions <= 0:
        raise RuntimeError(f"{name} did not compile; see LogMaterial / LogShaderCompilers above")
    log(f"{name}: {stats.num_vertex_shader_instructions} vertex and {stats.num_pixel_shader_instructions} "
        f"pixel shader instructions, {stats.num_samplers} samplers")
    return mat


def material_hash():
    """Hash of everything build_material puts into MATERIAL: its HLSL, the constants it uses
    and its own code."""
    import hashlib
    import inspect
    parts = (VS_HLSL, PS_HLSL, repr((FRAMES, ATLAS, MAX_MIP, MAX_WPO_CM)), inspect.getsource(build_material))
    return hashlib.sha1("\0".join(parts).encode("utf-8")).hexdigest()


def build_material(force=False):
    """MATERIAL: the impostor quad's material, with engine textures as placeholders (each mesh's
    instance sets its own). Our own: no Fab content, so it is committed. Left as it is (not
    saved) when its stored hash matches material_hash(), unless force."""
    lib, mel = unreal.EditorAssetLibrary, unreal.MaterialEditingLibrary
    folder, name = MATERIAL.rsplit("/", 1)
    want = material_hash()
    if lib.does_asset_exist(MATERIAL):
        mat = unreal.load_asset(MATERIAL)
        if not force and lib.get_metadata_tag(mat, MATERIAL_HASH_TAG) == want:
            log(f"{MATERIAL}: up to date")
            return mat
        _clear(mat)
    else:
        mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, folder, unreal.Material,
                                                                     unreal.MaterialFactoryNew())
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
    mat.set_editor_property("opacity_mask_clip_value", 0.5)
    mat.set_editor_property("two_sided", True)
    mat.set_editor_property("tangent_space_normal", False)
    mat.set_editor_property("max_world_position_offset_displacement", MAX_WPO_CM)
    for usage in (unreal.MaterialUsage.MATUSAGE_INSTANCED_STATIC_MESHES, unreal.MaterialUsage.MATUSAGE_NANITE,
                  unreal.MaterialUsage.MATUSAGE_STATIC_LIGHTING):
        mel.set_material_usage(mat, usage)
    st = unreal.MaterialSamplerType
    cvt = unreal.CustomMaterialOutputType
    src = {
        "WorldPos": mel.create_material_expression(mat, unreal.MaterialExpressionWorldPosition, -1400, -300),
        "VN": mel.create_material_expression(mat, unreal.MaterialExpressionVertexNormalWS, -1400, -200),
        "UV": mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -1400, -100),
        "CamPos": mel.create_material_expression(mat, unreal.MaterialExpressionCameraPositionWS, -1400, 0),
        "QuadA": _scalar(mat, "QuadA", 200.0, -1400, 100),
        "QuadC": _scalar(mat, "QuadC", 800.0, -1400, 200),
        "CellSize": _scalar(mat, "CellSize", 1700.0, -1400, 300),
        "Frames": _scalar(mat, "Frames", float(FRAMES), -1400, 400),
        "AtlasSize": _scalar(mat, "AtlasSize", float(ATLAS), -1400, 500),
        "MaxMip": _scalar(mat, "MaxMip", MAX_MIP, -1600, 500),
        "ColorTex": _texture(mat, "ColorAtlas", unreal.load_asset("/Engine/EngineResources/Black"),
                             st.SAMPLERTYPE_LINEAR_COLOR, -1400, 700),
        "NormalTex": _texture(mat, "NormalAtlas", unreal.load_asset("/Engine/EngineResources/Black"),
                              st.SAMPLERTYPE_LINEAR_COLOR, -1400, 850),
    }
    # The tree's scale: the length of its local up axis in world space (1 in a merged HLOD mesh).
    up = mel.create_material_expression(mat, unreal.MaterialExpressionConstant3Vector, -1600, 600)
    up.set_editor_property("constant", unreal.LinearColor(0, 0, 1, 0))
    tv = mel.create_material_expression(mat, unreal.MaterialExpressionTransform, -1400, 600)
    tv.set_editor_property("transform_source_type", unreal.MaterialVectorCoordTransformSource.TRANSFORMSOURCE_LOCAL)
    tv.set_editor_property("transform_type", unreal.MaterialVectorCoordTransform.TRANSFORM_WORLD)
    mel.connect_material_expressions(up, "", tv, "")
    src["LocalUp"] = tv

    vs_inputs = ["WorldPos", "VN", "UV", "CamPos", "LocalUp", "QuadA", "QuadC", "CellSize", "Frames", "AtlasSize",
                 "MaxMip"]
    vs = _custom(mat, "ImpostorVS", VS_HLSL, cvt.CMOT_FLOAT3, vs_inputs,
                 [("Q", cvt.CMOT_FLOAT2), ("VL", cvt.CMOT_FLOAT3), ("NXY", cvt.CMOT_FLOAT2), ("Mip", cvt.CMOT_FLOAT1)],
                 -900, -200)
    for n in vs_inputs:
        mel.connect_material_expressions(src[n], "", vs, n)
    mel.connect_material_property(vs, "", unreal.MaterialProperty.MP_WORLD_POSITION_OFFSET)
    interp = {}
    for i, n in enumerate(("Q", "VL", "NXY", "Mip")):
        vi = mel.create_material_expression(mat, unreal.MaterialExpressionVertexInterpolator, -600, -300 + 120 * i)
        mel.connect_material_expressions(vs, n, vi, "")
        interp[n] = vi
    ps_inputs = ["Q", "VL", "NXY", "Mip", "ColorTex", "NormalTex", "CellSize", "Frames", "AtlasSize"]
    ps = _custom(mat, "ImpostorPS", PS_HLSL, cvt.CMOT_FLOAT3, ps_inputs,
                 [("NormalWS", cvt.CMOT_FLOAT3), ("Opacity", cvt.CMOT_FLOAT1)], -300, 200)
    for n in ps_inputs:
        mel.connect_material_expressions(interp[n] if n in interp else src[n], "", ps, n)
    mel.connect_material_property(ps, "", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(ps, "NormalWS", unreal.MaterialProperty.MP_NORMAL)
    mel.connect_material_property(ps, "Opacity", unreal.MaterialProperty.MP_OPACITY_MASK)
    rough = _scalar(mat, "Roughness", 0.85, -300, 500)
    spec = _scalar(mat, "Specular", 0.3, -300, 600)
    mel.connect_material_property(rough, "", unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(spec, "", unreal.MaterialProperty.MP_SPECULAR)
    _compiled(mat, MATERIAL)
    lib.set_metadata_tag(mat, MATERIAL_HASH_TAG, want)
    if not lib.save_loaded_asset(mat, False):
        raise RuntimeError(f"could not save {MATERIAL}")
    log(f"{MATERIAL}: rebuilt and saved")
    return mat


def composite_material():
    """The bake's shrinking pass, kept with the impostors (IMPOSTOR_ROOT, not in git)."""
    lib, mel = unreal.EditorAssetLibrary, unreal.MaterialEditingLibrary
    path = f"{IMPOSTOR_ROOT}/M_ImpostorComposite"
    if lib.does_asset_exist(path):
        mat = unreal.load_asset(path)
        _clear(mat)
    else:
        mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            path.rsplit("/", 1)[1], IMPOSTOR_ROOT, unreal.Material, unreal.MaterialFactoryNew())
    mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    st = unreal.MaterialSamplerType
    black = unreal.load_asset("/Engine/EngineResources/Black")
    src = {
        "UV": mel.create_material_expression(mat, unreal.MaterialExpressionTextureCoordinate, -900, -200),
        "Bc": _texture(mat, "Bc", black, st.SAMPLERTYPE_LINEAR_COLOR, -900, 0),
        "Nrm": _texture(mat, "Nrm", black, st.SAMPLERTYPE_LINEAR_COLOR, -900, 150),
        "Dep": _texture(mat, "Dep", black, st.SAMPLERTYPE_LINEAR_COLOR, -900, 300),
        "InSize": _scalar(mat, "InSize", float(CAPTURE), -900, 450),
        "OutSize": _scalar(mat, "OutSize", float(ATLAS), -900, 550),
        "Background": _scalar(mat, "Background", BACKGROUND_DEPTH, -900, 650),
        "Mode": _scalar(mat, "Mode", 0.0, -900, 750),
    }
    names = list(src)
    c = _custom(mat, "ImpostorComposite", COMPOSITE_HLSL, unreal.CustomMaterialOutputType.CMOT_FLOAT3, names, [],
                -400, 0)
    for n in names:
        mel.connect_material_expressions(src[n], "", c, n)
    mel.connect_material_property(c, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    _compiled(mat, "impostor composite")
    if not lib.save_loaded_asset(mat, False):
        raise RuntimeError(f"could not save {path}")
    return mat


# --- the quad mesh -------------------------------------------------------------------------

def build_quad(path, centre, a, c, material):
    """A vertical quad (local XZ plane through centre, normal local +Y) 2a wide and 2c tall, UV0
    (0,0) at its top left, as a Nanite mesh with one material slot."""
    lib = unreal.EditorAssetLibrary
    # Rebuilding a loaded mesh in place crashes UE 5.8 (its render resources are freed while
    # still in use), so a rebake makes the mesh anew.
    if lib.does_asset_exist(path) and not lib.delete_asset(path):
        raise RuntimeError(f"could not replace {path}")
    if not lib.duplicate_asset("/Engine/BasicShapes/Plane", path):
        raise RuntimeError(f"could not make {path}")
    mesh = unreal.load_asset(path)
    desc = mesh.create_static_mesh_description()
    group = desc.create_polygon_group()
    cx, cy, cz = centre
    corners = ((-a, c, 0.0, 0.0), (a, c, 1.0, 0.0), (a, -c, 1.0, 1.0), (-a, -c, 0.0, 1.0))
    instances = []
    for x, z, u, v in corners:
        vid = desc.create_vertex()
        desc.set_vertex_position(vid, unreal.Vector(cx + x, cy, cz + z))
        vi = desc.create_vertex_instance(vid)
        desc.set_vertex_instance_uv(vi, unreal.Vector2D(u, v), 0)
        instances.append(vi)
    # (create_polygon's Python binding takes no vertex list in UE 5.8.)
    desc.create_triangle(group, [instances[0], instances[3], instances[2]])
    desc.create_triangle(group, [instances[0], instances[2], instances[1]])
    mesh.build_from_static_mesh_descriptions([desc], False, False)
    mesh.set_material(0, material)
    nanite = mesh.get_editor_property("nanite_settings")
    nanite.set_editor_property("enabled", True)
    unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem).set_nanite_settings(mesh, nanite, True)
    if not lib.save_loaded_asset(mesh, False):
        raise RuntimeError(f"could not save {path}")
    return mesh


# --- the bake (tick-driven) -----------------------------------------------------------------

def targets(world):
    rtl = unreal.RenderingLibrary
    fmt = unreal.TextureRenderTargetFormat
    black = unreal.LinearColor(0, 0, 0, 0)
    return {
        "bc": rtl.create_render_target2d(world, CAPTURE, CAPTURE, fmt.RTF_RGBA16F, black),
        "nrm": rtl.create_render_target2d(world, CAPTURE, CAPTURE, fmt.RTF_RGBA16F, black),
        "dep": rtl.create_render_target2d(world, CAPTURE, CAPTURE, fmt.RTF_R32F, unreal.LinearColor(1e9, 0, 0, 0)),
        "color": rtl.create_render_target2d(world, ATLAS, ATLAS, fmt.RTF_RGBA8, black),
        "normal": rtl.create_render_target2d(world, ATLAS, ATLAS, fmt.RTF_RGBA8, black),
    }


class Bake:
    """One mesh: copies, capture, then (on later ticks) the composite and the assets."""

    def __init__(self, world, mesh_path, rts, composite, material):
        self.world, self.path, self.rts, self.composite, self.material = world, mesh_path, rts, composite, material
        self.mesh = unreal.load_asset(mesh_path)
        box = self.mesh.get_bounding_box()
        self.lo = (box.min.x, box.min.y, box.min.z)
        self.hi = (box.max.x, box.max.y, box.max.z)
        self.centre, self.a, self.c, self.radius, self.cell = tree_box(self.lo, self.hi)
        self.actors = []
        self.ticks = 0
        sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        ox, oy, oz = BAKE_ORIGIN
        for j in range(FRAMES):
            for i in range(FRAMES):
                d = frame_direction(i, j)
                qx, qy, qz = copy_rotation_axes(d)
                rot = unreal.MathLibrary.make_rot_from_xz(unreal.Vector(*qx), unreal.Vector(*qz))
                cy, cz = cell_centre(i, j, self.cell)
                qc = [self.centre[0] * qx[k] + self.centre[1] * qy[k] + self.centre[2] * qz[k] for k in range(3)]
                loc = unreal.Vector(ox - qc[0], oy + cy - qc[1], oz + cz - qc[2])
                actor = sub.spawn_actor_from_class(unreal.StaticMeshActor, loc, rot)
                actor.static_mesh_component.set_static_mesh(self.mesh)
                actor.static_mesh_component.set_editor_property("cast_shadow", False)
                self.actors.append(actor)
        cap = sub.spawn_actor_from_class(unreal.SceneCapture2D, unreal.Vector(ox - CAPTURE_DISTANCE, oy, oz),
                                         unreal.Rotator(0, 0, 0))
        self.actors.append(cap)
        cc = cap.capture_component2d
        cc.set_editor_property("projection_type", unreal.CameraProjectionMode.ORTHOGRAPHIC)
        cc.set_editor_property("ortho_width", FRAMES * self.cell)
        cc.set_editor_property("primitive_render_mode", unreal.SceneCapturePrimitiveRenderMode.PRM_USE_SHOW_ONLY_LIST)
        cc.set_editor_property("capture_every_frame", False)
        cc.set_editor_property("capture_on_movement", False)
        for a in self.actors[:-1]:
            cc.show_only_actor_components(a)
        self.cc = cc

    def capture(self, which):
        src = {"bc": unreal.SceneCaptureSource.SCS_BASE_COLOR, "nrm": unreal.SceneCaptureSource.SCS_NORMAL,
               "dep": unreal.SceneCaptureSource.SCS_SCENE_DEPTH}[which]
        self.cc.set_editor_property("capture_source", src)
        self.cc.set_editor_property("texture_target", self.rts[which])
        self.cc.capture_scene()

    def tick(self):
        """True when this mesh is done."""
        self.ticks += 1
        if self.ticks <= WARMUP_TICKS:
            self.capture("bc")
            return False
        for which in ("bc", "nrm", "dep"):
            self.capture(which)
        self.finish()
        return True

    def finish(self):
        rtl = unreal.RenderingLibrary
        if os.environ.get("IMPOSTOR_DEBUG"):
            out = os.path.join(PROJECT, "Saved", "Impostors")
            os.makedirs(out, exist_ok=True)
            for k in ("bc", "nrm", "dep"):
                rtl.export_render_target(self.world, self.rts[k], out, f"{mesh_name(self.path)}_{k}")
        mid = unreal.MaterialLibrary.create_dynamic_material_instance(self.world, self.composite)
        for k, n in (("bc", "Bc"), ("nrm", "Nrm"), ("dep", "Dep")):
            mid.set_texture_parameter_value(n, self.rts[k])
        paths = impostor_paths(self.path)
        made = {}
        for mode, key in ((0.0, "color"), (1.0, "normal")):
            mid.set_scalar_parameter_value("Mode", mode)
            rtl.draw_material_to_render_target(self.world, self.rts[key], mid)
            if os.environ.get("IMPOSTOR_DEBUG"):
                rtl.export_render_target(self.world, self.rts[key], os.path.join(PROJECT, "Saved", "Impostors"),
                                         f"{mesh_name(self.path)}_{key}")
            made[key] = self.save_texture(self.rts[key], paths[key], coverage=(key == "normal"))
        for a in self.actors:
            a.destroy_actor()
        self.actors = []
        # The instance first, so the quad is saved only ever with it (see impostor_problem).
        mi = self.save_instance(paths["material"], made)
        build_quad(paths["mesh"], self.centre, self.a, self.c, mi)
        problem = check_impostor(self.path)
        if problem is not None:
            raise RuntimeError(f"{mesh_name(self.path)}: impostor unusable after the bake: {problem}")
        log(f"{mesh_name(self.path)}: a {self.a:.0f} cm, c {self.c:.0f} cm, picture {self.cell:.0f} cm -> "
            f"{paths['folder']}")

    def save_texture(self, rt, path, coverage):
        lib = unreal.EditorAssetLibrary
        folder, name = path.rsplit("/", 1)
        if lib.does_asset_exist(path):
            tex = unreal.load_asset(path)
            unreal.RenderingLibrary.convert_render_target_to_texture2d_editor_only(self.world, rt, tex)
        else:
            tex = unreal.RenderingLibrary.render_target_create_static_texture2d_editor_only(
                rt, name, unreal.TextureCompressionSettings.TC_BC7, unreal.TextureMipGenSettings.TMGS_FROM_TEXTURE_GROUP)
            made = tex.get_path_name().split(".")[0]
            if made != path:
                if not lib.rename_asset(made, path):
                    raise RuntimeError(f"could not move {made} to {path}")
                tex = unreal.load_asset(path)
        tex.set_editor_properties({"compression_settings": unreal.TextureCompressionSettings.TC_BC7,
                                   "mip_gen_settings": unreal.TextureMipGenSettings.TMGS_FROM_TEXTURE_GROUP,
                                   "lod_group": unreal.TextureGroup.TEXTUREGROUP_WORLD,
                                   "address_x": unreal.TextureAddress.TA_CLAMP,
                                   "address_y": unreal.TextureAddress.TA_CLAMP,
                                   # The texture streamer judges the detail a mesh needs from its UVs,
                                   # which here span the quad while the material reads one picture
                                   # (1/FRAMES of the texture each way): it would keep these blurry.
                                   "never_stream": True,
                                   # Averaged into small mips, a thin crown's coverage falls under the
                                   # material's 0.5 cut-off and far trees vanish. This rescales each
                                   # mip's coverage (blue) so as much of it stays above 0.5 as in the
                                   # full-size texture.
                                   "do_scale_mips_for_alpha_coverage": coverage,
                                   "alpha_coverage_thresholds": unreal.Vector4(0.0, 0.0, 0.5 if coverage else 0.0, 0.0)})
        if not lib.save_loaded_asset(tex, False):
            raise RuntimeError(f"could not save {path}")
        return tex

    def save_instance(self, path, textures):
        lib, mel = unreal.EditorAssetLibrary, unreal.MaterialEditingLibrary
        folder, name = path.rsplit("/", 1)
        if lib.does_asset_exist(path):
            mi = unreal.load_asset(path)
        else:
            mi = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
                name, folder, unreal.MaterialInstanceConstant, unreal.MaterialInstanceConstantFactoryNew())
        mi.set_editor_property("parent", self.material)
        mel.clear_all_material_instance_parameters(mi)
        mel.set_material_instance_texture_parameter_value(mi, "ColorAtlas", textures["color"])
        mel.set_material_instance_texture_parameter_value(mi, "NormalAtlas", textures["normal"])
        for n, v in (("QuadA", self.a), ("QuadC", self.c), ("CellSize", self.cell), ("Frames", float(FRAMES)),
                     ("AtlasSize", float(ATLAS))):
            mel.set_material_instance_scalar_parameter_value(mi, n, v)
        mel.update_material_instance(mi)
        if not lib.save_loaded_asset(mi, False):
            raise RuntimeError(f"could not save {path}")
        return mi


def meshes_to_bake():
    """Full-size near meshes of the kinds with far meshes, once each (the spruce share the
    lodgepole's), that this checkout has; minus those already baked unless IMPOSTOR_REBAKE.
    IMPOSTOR_MESHES=a,b: only those (rebaked); a name that is none of them fails."""
    lib = unreal.EditorAssetLibrary
    table = nature_assets.load()
    only = [m for m in os.environ.get("IMPOSTOR_MESHES", "").split(",") if m]
    rebake = bool(os.environ.get("IMPOSTOR_REBAKE")) or bool(only)
    full = []  # full-size near mesh paths, once each
    for kind in table.values():
        if not kind.get("far"):
            continue
        for path in kind["near"]:
            if path in full or not lib.does_asset_exist(path):
                continue
            mesh = unreal.load_asset(path)
            if not isinstance(mesh, unreal.StaticMesh):
                continue
            box = mesh.get_bounding_box()
            if box.max.z - box.min.z >= SAPLING_MAX_M * 100:
                full.append(path)
    names = [mesh_name(p) for p in full]
    unknown = sorted(set(only) - set(names))
    if unknown:
        raise RuntimeError(f"IMPOSTOR_MESHES names no full-size pine mesh of this checkout: {', '.join(unknown)} "
                           f"(they are: {', '.join(names) or 'none'})")
    out = []
    for path in full:
        if only and mesh_name(path) not in only:
            continue
        if not rebake:
            problem = check_impostor(path)
            if problem is None:
                log(f"{mesh_name(path)}: already baked (IMPOSTOR_REBAKE=1 to rebake)")
                continue
            if problem != MISSING:
                log(f"{mesh_name(path)}: rebaking: {problem}")
        out.append(path)
    return out


_state = {}


def _tick(_dt):
    s = _state
    # Building textures and meshes can tick Slate, which calls this again from inside itself.
    if s.get("busy"):
        return
    s["busy"] = True
    try:
        s["ticks"] += 1
        if s["ticks"] < 10:
            return
        if s.get("bake") is None:
            if not s["todo"]:
                log(f"done: {s['done']} impostor(s) baked")
                unreal.unregister_slate_post_tick_callback(s["handle"])
                unreal.WildernessBuildLibrary.quit_editor_now()
                return
            path = s["todo"].pop(0)
            log(f"baking {path}")
            s["bake"] = Bake(s["world"], path, s["rts"], s["composite"], s["material"])
            return
        if s["bake"].tick():
            s["bake"] = None
            s["done"] += 1
    except Exception as e:  # noqa: BLE001 (any failure must end the editor run, not hang it)
        _fail(e)
    finally:
        s["busy"] = False


def _fail(e):
    unreal.log_error(f"Wilderness impostors: FAILED: {e!r}")
    import traceback
    unreal.log_error(traceback.format_exc())
    unreal.WildernessBuildLibrary.quit_editor_now()


def main():
    try:
        _start()
    except Exception as e:  # noqa: BLE001 (any failure must end the editor run, not hang it)
        _fail(e)


def _start():
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    for cmd in ("r.Nanite.MaxPixelsPerEdge 1", "r.TextureStreaming 0"):
        unreal.SystemLibrary.execute_console_command(world, cmd)
    unreal.AssetRegistryHelpers.get_asset_registry().wait_for_completion()
    material = build_material(force=bool(os.environ.get("IMPOSTOR_REBAKE")))
    todo = meshes_to_bake()
    log(f"{len(todo)} mesh(es) to bake: {', '.join(mesh_name(p) for p in todo) or 'none'}")
    _state.update(world=world, todo=todo, done=0, ticks=0, bake=None, material=material,
                  composite=composite_material() if todo else None, rts=targets(world) if todo else None)
    _state["handle"] = unreal.register_slate_post_tick_callback(_tick)


if __name__ == "__main__":
    main()
