"""Place the forests and rocks (WILD-6) in the open map from Saved/Nature/placement.bin.

Run Tools/nature_placement.py first (plain python3; Unreal's Python has no numpy). This
editor side turns each record into a mesh instance:

- Meshes come only from Tools/nature_assets.json (nature_assets.py). Kinds or meshes not
  in this checkout are left out with a log line, never an error (a clone without the Fab
  packs still builds and plays).
- The map is cut into CELL_M square cells (4 x 4 landscape components, the landscape's
  own streaming-proxy grid). Each cell with anything in it is one actor, "Nature_<row>_<col>"
  in the Nature folder, holding one instanced component per mesh. World Partition saves
  each as its own external actor, so when streaming returns (WILD-7) the cells stream and
  get HLODs like any other actor.
- Full-size instances pick among the kind's meshes at least SAPLING_MAX_M tall, saplings
  (role 1) among the shorter ones. Full-size trees of kinds with "far" meshes swap to the
  far mesh of the nearest height, scaled to the same height, which draws from
  BILLBOARD_START_M (the near mesh draws on under it out to NEAR_END_M); out to
  TOP_CARD_M that billboard draws without its horizontal top card (a second component,
  the "band"), since from the ground the card reads as a disc across the trunk; saplings
  stop drawing at SAPLING_END_M.
- Where Tools/bake_impostors.py has made an impostor of the near mesh (WILD-23), the
  impostor draws from IMPOSTOR_START_M instead of the far billboard: one camera-facing quad
  that shows the real tree from the direction it is seen from, so the forest keeps rounded
  crowns from above. The billboard band then stops at IMPOSTOR_START_M.
- Collision (E5): visual meshes never collide. Kinds with "collision": true get a hidden
  cylinder per full-size instance instead: the trunk for trees, about 85% of the rock's
  bounds for rocks. Saplings and scree get none. Colliders are grouped per visual mesh,
  and each cell gets a UWildernessNatureCollision that turns a group off at BeginPlay
  if its mesh did not load (a checkout without the Fab packs: no invisible walls).

- Past the edge (WILD-24) the trees and rocks of Saved/Nature/placement_band.bin stand on
  the distant terrain mesh at their recorded height (no landscape there), in cells
  "NatureEdge_<row>_<col>" on the same grid, which stream and get HLODs like the rest. They
  need only what can be seen from inside the map: no colliders (the player cannot get
  there), near trees only within BAND_NEAR_M of the edge (the switch to the impostor or
  billboard, NEAR_END_M), billboard bands and cards within their own end distance.

Run on its own to rebuild only the nature of a map (keeps terrain, sky and lakes):
    NATURE_MAP=/Game/Maps/Tetons Tools/build_nature.sh
build_tetons.py calls build() at the end of a full rebuild.
"""

import array
import json
import math
import os
import sys

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
sys.path.insert(0, os.path.join(PROJECT, "Tools"))
import nature_assets  # noqa: E402
import bake_impostors  # noqa: E402

PLACEMENT = os.path.join(PROJECT, "Saved", "Nature")
TAG = "WildernessNature"
FOLDER = "Nature"
CELL_M = 1270.0
MAP_ORIGIN_CM = -1016000.0
SAPLING_MAX_M = 4.0
COLLIDER = "/Engine/BasicShapes/Cylinder"
# Local copies of Fab materials that lack the "used with instanced static meshes" flag
# (the Pinus_Contorta pack was saved without it, so instanced it would render the default
# material). A top-level Content folder that is not ours, so .gitignore and
# Tools/check_fab.py keep it out of git; the pack folders themselves are never modified.
FIX_ROOT = "/Game/FabUsageFixes"

# Per kind: where the near mesh stops and the far one starts (kinds with far meshes),
# where instances stop drawing (0 = never), shadows, and the collider (trees: trunk
# radius at scale 1 and height; rocks: fraction of the mesh bounds).
NEAR_END_M = 55.0
# The far meshes (billboards) start here, inside NEAR_END_M: with r.Nanite.MaxPixelsPerEdge=4
# the near meshes lose most of their needles from about 20-25 m (Nanite simplifies the needle
# cards away), and the billboards drawn over them fill the crowns out again while the near
# meshes still give the trunks and branches. A clean switch at this distance looked flat.
BILLBOARD_START_M = 20.0
# Billboards nearer than this draw without their horizontal top card (TOP_CARD_SLOT), drawn
# with HIDDEN_MATERIAL instead: seen from the ground it reads as a flat disc across the
# trunk. Past it the card stays, so a forest seen from above still has crowns.
TOP_CARD_M = 120.0
TOP_CARD_SLOT = "Top_baked"
# Impostors (WILD-23, Tools/bake_impostors.py) draw from here, where the near meshes stop; the
# band of billboards then draws from BILLBOARD_START_M to here only. From the air the
# billboards' crossed cards read as flat paper; the impostors keep the tree's shape.
IMPOSTOR_START_M = NEAR_END_M
# Our own material that draws nothing (masked, opacity 0); build_nature makes it.
HIDDEN_MATERIAL = "/Game/Nature/M_HiddenCard"
# Saplings stand under the canopy: they stop drawing here and get no far mesh.
SAPLING_END_M = 35.0
# Far meshes draw out to here: past the map's diagonal, so the whole map (in practice a
# cell stops drawing once it streams out, and its HLOD takes over; Tools/streaming.py).
# Beyond FAR_THIN_M only FAR_THIN_KEEP of them still draw. Without streaming that thinning
# saved several ms over the valley; with it every billboard draws (KEEP 1.0), so the forest
# is as dense up close as in the HLODs past it.
FAR_END_M = 30000.0
FAR_THIN_M = 800.0
FAR_THIN_KEEP = 1.0
WPO_DISABLE_M = 45.0
KIND_SETTINGS = {
    "lodgepole_pine": dict(cull_m=0, shadow=True, trunk_cm=(18.0, 400.0)),
    "engelmann_spruce": dict(cull_m=0, shadow=True, trunk_cm=(28.0, 400.0)),
    "aspen": dict(cull_m=0, shadow=True, trunk_cm=(15.0, 400.0)),
    "aspen_young": dict(cull_m=400, shadow=True),
    "boulders": dict(cull_m=300, shadow=True, rock_fraction=0.85),
    "scree": dict(cull_m=120, shadow=False),
    "cliff_rock": dict(cull_m=600, shadow=True, rock_fraction=0.85),
}

FIELDS = ("x", "y", "qx", "qy", "qz", "qw", "scale", "sink", "variant", "role")
NF = len(FIELDS)
# Past the edge: one more field, the ground height (world cm) on the distant mesh.
BAND_FIELDS = FIELDS + ("z",)
# Half the playable map's width (cm): the band starts there.
EDGE_HALF_CM = -MAP_ORIGIN_CM
# How far past the edge (m) each group past the edge can be seen from inside the map: its
# end draw distance (configure).
BAND_NEAR_M = NEAR_END_M


def log(msg):
    unreal.log(f"Wilderness nature: {msg}")


class MeshInfo:
    """A loaded mesh with its bounds (cm, at scale 1). asset is None if it could not be
    loaded as a mesh (the other fields are then unset)."""

    def __init__(self, path, fix_materials=True):
        self.path = path
        self.asset = unreal.load_asset(path)
        if not isinstance(self.asset, (unreal.StaticMesh, unreal.SkinnedAsset)):
            unreal.log_warning(f"Wilderness nature: {path} exists but did not load as a mesh "
                               f"({type(self.asset).__name__}); left out")
            self.asset = None
            return
        if isinstance(self.asset, unreal.StaticMesh):
            box = self.asset.get_bounding_box()
            self.lo = (box.min.x, box.min.y, box.min.z)
            self.hi = (box.max.x, box.max.y, box.max.z)
        else:
            b = self.asset.get_bounds()
            o, e = b.origin, b.box_extent
            self.lo = (o.x - e.x, o.y - e.y, o.z - e.z)
            self.hi = (o.x + e.x, o.y + e.y, o.z + e.z)
        self.size = tuple(h - l for l, h in zip(self.lo, self.hi))
        self.materials = instancing_materials(self.asset) if fix_materials else []
        # The material slot of a billboard's horizontal top card, or None.
        self.top_slot = None
        if isinstance(self.asset, unreal.StaticMesh):
            self.top_slot = top_card_slot(
                [str(m.material_slot_name) for m in self.asset.get_editor_property("static_materials")])
        self.centre = tuple((l + h) * 0.5 for l, h in zip(self.lo, self.hi))
        self.height = self.size[2]


def top_card_slot(names):
    """Index of the material slot named TOP_CARD_SLOT (any case) in names, or None."""
    lower = [n.lower() for n in names]
    return lower.index(TOP_CARD_SLOT.lower()) if TOP_CARD_SLOT.lower() in lower else None


def is_band(comp):
    """True for a band component: billboards drawn near without their top card (out to
    TOP_CARD_M, or to IMPOSTOR_START_M where impostors take over)."""
    return (comp.get_editor_property("instance_min_draw_distance") == int(BILLBOARD_START_M * 100)
            and comp.get_editor_property("instance_end_cull_distance") in (int(TOP_CARD_M * 100),
                                                                           int(IMPOSTOR_START_M * 100)))


_hidden = []


def hidden_material():
    """HIDDEN_MATERIAL, made and saved if missing: masked with an opacity mask of 0, usable on
    instanced and Nanite meshes, so a section drawn with it shows nothing."""
    if _hidden:
        return _hidden[0]
    lib = unreal.EditorAssetLibrary
    mat = unreal.load_asset(HIDDEN_MATERIAL) if lib.does_asset_exist(HIDDEN_MATERIAL) else None
    if mat is None:
        folder, name = HIDDEN_MATERIAL.rsplit("/", 1)
        mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            name, folder, unreal.Material, unreal.MaterialFactoryNew())
        if mat is None:
            raise RuntimeError(f"could not create {HIDDEN_MATERIAL}")
        mel = unreal.MaterialEditingLibrary
        mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
        mat.set_editor_property("two_sided", True)
        zero = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -300, 0)
        zero.set_editor_property("r", 0.0)
        mel.connect_material_property(zero, "", unreal.MaterialProperty.MP_OPACITY_MASK)
        for usage in (unreal.MaterialUsage.MATUSAGE_INSTANCED_STATIC_MESHES, unreal.MaterialUsage.MATUSAGE_NANITE):
            mel.set_material_usage(mat, usage)
        mel.recompile_material(mat)
        if not lib.save_loaded_asset(mat, False):
            raise RuntimeError(f"could not save {HIDDEN_MATERIAL}")
        log(f"made {HIDDEN_MATERIAL}")
    _hidden.append(mat)
    return mat


def fixed_material(mat):
    """mat, or a local copy of it (and of its parents) usable on instanced static meshes."""
    base = mat.get_base_material()
    if base is None or base.get_editor_property("used_with_instanced_static_meshes"):
        return mat
    src = mat.get_path_name().split(".")[0]
    dst = FIX_ROOT + src[len("/Game"):]
    changed = not unreal.EditorAssetLibrary.does_asset_exist(dst)
    if changed and not unreal.EditorAssetLibrary.duplicate_asset(src, dst):
        raise RuntimeError(f"could not copy {src} to {dst}")
    copy = unreal.load_asset(dst)
    if isinstance(copy, unreal.Material):
        if not copy.get_editor_property("used_with_instanced_static_meshes"):
            unreal.MaterialEditingLibrary.set_material_usage(copy, unreal.MaterialUsage.MATUSAGE_INSTANCED_STATIC_MESHES)
            changed = True
        if not copy.get_editor_property("used_with_instanced_static_meshes"):
            raise RuntimeError(f"could not set the instanced-mesh usage on {dst}")
    else:
        parent = fixed_material(mat.get_editor_property("parent"))
        if copy.get_editor_property("parent") != parent:
            unreal.MaterialEditingLibrary.set_material_instance_parent(copy, parent)
            changed = True
    if changed:
        if not unreal.EditorAssetLibrary.save_loaded_asset(copy, False):
            raise RuntimeError(f"could not save {dst}")
        log(f"made {dst} usable on instanced meshes")
    return copy


def instancing_materials(asset):
    """Per material slot of a static mesh: a fixed copy where the mesh's own material can't be
    instanced, else None (keep the mesh's material)."""
    if not isinstance(asset, unreal.StaticMesh):
        return []
    out = []
    for i in range(len(asset.get_editor_property("static_materials"))):
        mat = asset.get_material(i)
        fixed = fixed_material(mat) if mat else mat
        out.append(fixed if fixed is not mat else None)
    return out


def read_placement(stem="placement", fields=FIELDS):
    with open(os.path.join(PLACEMENT, f"{stem}.json"), encoding="utf-8") as fh:
        meta = json.load(fh)
    if tuple(meta["fields"]) != fields:
        raise RuntimeError(f"{stem}.bin has fields {meta['fields']}; rerun Tools/nature_placement.py")
    nf = len(fields)
    data = array.array("f")
    with open(os.path.join(PLACEMENT, f"{stem}.bin"), "rb") as fh:
        data.frombytes(fh.read())
    if sys.byteorder != "little":
        data.byteswap()
    out, start = {}, 0
    for kind in meta["kinds"]:
        n = kind["count"]
        out[kind["name"]] = data[start * nf:(start + n) * nf]
        start += n
    if start * nf != len(data):
        raise RuntimeError(f"{stem}.bin does not match {stem}.json; rerun Tools/nature_placement.py")
    return out


def read_band_placement():
    """placement_band.bin, or {} if nature_placement.py wrote none (an older run)."""
    if not os.path.isfile(os.path.join(PLACEMENT, "placement_band.json")):
        log("no Saved/Nature/placement_band.bin: nothing past the edge (rerun Tools/nature_placement.py)")
        return {}
    return read_placement("placement_band", BAND_FIELDS)


def band_sees(what, settings, d_m, has_far=True):
    """Whether a group past the edge, d_m past it, can be seen from inside the map (has_far:
    the kind has far meshes, so its near trees stop at NEAR_END_M)."""
    if what == "collider":
        return False
    if what == "near" and "trunk_cm" in settings and has_far:
        return d_m < BAND_NEAR_M
    if what == "sapling":
        return d_m < SAPLING_END_M
    if what == "band":
        return d_m < TOP_CARD_M
    if what == "cards":
        return d_m < IMPOSTOR_START_M
    return True


def rotate(q, v):
    """FQuat::RotateVector."""
    qx, qy, qz, qw = q
    tx = 2.0 * (qy * v[2] - qz * v[1])
    ty = 2.0 * (qz * v[0] - qx * v[2])
    tz = 2.0 * (qx * v[1] - qy * v[0])
    return (v[0] + qw * tx + (qy * tz - qz * ty),
            v[1] + qw * ty + (qz * tx - qx * tz),
            v[2] + qw * tz + (qx * ty - qy * tx))


def transform(loc, q, scale3):
    t = unreal.Transform()
    t.translation = unreal.Vector(*loc)
    t.rotation = unreal.Quat(*q)
    t.scale3d = unreal.Vector(*scale3)
    return t


class Meshes:
    """The meshes this checkout has for each kind, loaded, with their bounds and any
    material fixes. Load before any instanced component shows them: registering one makes
    the editor set the missing usage flags in memory, which would hide the problem.
    fix_materials=False (checks) makes and saves no material copies."""

    def __init__(self, fix_materials=True):
        unreal.AssetRegistryHelpers.get_asset_registry().wait_for_completion()
        exists = unreal.EditorAssetLibrary.does_asset_exist
        self.table = nature_assets.load()
        nature_assets.report(self.table, exists, unreal.log)
        found = nature_assets.present(self.table, exists)
        self.collider = MeshInfo(COLLIDER)
        if self.collider.asset is None:
            raise RuntimeError(f"engine mesh {COLLIDER} did not load")
        self.kinds = {}  # kind: (full-size meshes, sapling meshes, far meshes)
        self.impostors = {}  # full-size near mesh path: its impostor (a MeshInfo)
        for name in KIND_SETTINGS:
            near = [m for m in (MeshInfo(p, fix_materials) for p in found[name]["near"]) if m.asset is not None]
            if not near:
                log(f"{name}: no meshes in this checkout, left out")
                continue
            if "trunk_cm" in KIND_SETTINGS[name]:
                # Trees: the short meshes are saplings.
                full = [m for m in near if m.height >= SAPLING_MAX_M * 100] or near
                small = [m for m in near if m.height < SAPLING_MAX_M * 100]
            else:
                full, small = near, near
            far = [m for m in (MeshInfo(p, fix_materials) for p in found[name]["far"]) if m.asset is not None]
            for m in far:
                if m.top_slot is None:
                    # Then that billboard has no band and draws whole from BILLBOARD_START_M,
                    # so its top card (if it has one under another name) shows as a disc.
                    unreal.log_warning(f"Wilderness nature: WARNING {name}: far mesh {m.path} has no "
                                       f"'{TOP_CARD_SLOT}' material slot; its top card is not hidden "
                                       f"within {TOP_CARD_M:.0f} m")
            self.kinds[name] = (full, small, far)
            if far and os.environ.get("NATURE_IMPOSTORS", "1") != "0":
                new = [m.path for m in full if m.path not in self.impostors]
                for near, imp in find_impostors(new, bake_impostors.check_impostor, bake_impostors.impostor_paths,
                                                unreal.log_warning).items():
                    info = MeshInfo(imp, fix_materials=False)
                    if info.asset is not None:
                        self.impostors[near] = info
            imps = sum(m.path in self.impostors for m in full) if far else 0
            log(f"{name}: {len(full)} full-size, {len(small)} sapling, {len(far)} far meshes, "
                f"{imps} impostors")
        self.index()

    def index(self):
        """by_path: {mesh path: (kind, MeshInfo)} for the kinds in self.kinds (call again
        after narrowing them: kinds share meshes, and a path must name a kind still built)."""
        self.by_path = {m.path: (k, m) for k, v in self.kinds.items() for group in v for m in group}
        for near, imp in self.impostors.items():
            if near in self.by_path:
                self.by_path[imp.path] = (self.by_path[near][0], imp)


def find_impostors(near_paths, check, paths, warn):
    """{near mesh path: its impostor mesh path} for the near meshes whose impostor can be
    drawn (check(path) is None: bake_impostors.check_impostor). A quad whose material slot 0
    is not its own instance (a bake that stopped part-way) reads black placeholder atlases
    and draws nothing, so those trees keep their billboards, with a warning that names the
    mesh. Meshes never baked (bake_impostors.MISSING) keep them silently."""
    out = {}
    for near in near_paths:
        problem = check(near)
        if problem is None:
            out[near] = paths(near)["mesh"]
        elif problem != bake_impostors.MISSING:
            warn(f"Wilderness nature: WARNING impostor of {near} not used ({problem}); its trees keep "
                 f"their billboards. Run IMPOSTOR_MESHES={bake_impostors.mesh_name(near)} "
                 f"Tools/bake_impostors.sh to bake it again.")
    return out


def cell_of(x, y):
    return int((y - MAP_ORIGIN_CM) // (CELL_M * 100)), int((x - MAP_ORIGIN_CM) // (CELL_M * 100))


def gather(placement, meshes, region, band=False):
    """{cell: {("near" | "sapling" | "band" | "far" | "mid" | "cards" | "impostor" | "collider",
    mesh path): [transforms]}} (a collider group holds the colliders of that near mesh's
    instances; a band group the same billboards as the far group, drawn nearer without their
    top card; where the near mesh has an impostor, the impostor group replaces the far one,
    with the near mesh's own transforms, and the cards group the band, drawn only up to
    IMPOSTOR_START_M), the number of instances of each kind, and
    {(cell, mesh path): [ground point of each collider]}. band: records past the edge
    (BAND_FIELDS), whose Z is their own and whose groups only what band_sees keeps."""
    cells = {}
    counts = {}
    ground_at = {}
    for name, (full, small, far) in meshes.kinds.items():
        rec = placement.get(name, [])
        settings = KIND_SETTINGS[name]
        nf = len(BAND_FIELDS) if band else NF
        n = len(rec) // nf
        placed = 0
        for i in range(n):
            x, y, qx, qy, qz, qw, s, sink, variant, role = rec[i * nf:i * nf + NF]
            ground = rec[i * nf + NF] if band else 0.0
            d_m = (max(abs(x), abs(y)) - EDGE_HALF_CM) / 100.0
            if region and not (region[0] <= x < region[1] and region[2] <= y < region[3]):
                continue
            pool = full if role == 0 else small
            if not pool:
                continue
            mesh = pool[min(int(variant * len(pool)), len(pool) - 1)]
            q = (qx, qy, qz, qw)
            z = ground - sink * mesh.height * s
            groups = cells.setdefault(cell_of(x, y), {})
            sees = (lambda what: band_sees(what, settings, d_m, bool(far))) if band else (lambda what: True)  # noqa: E731
            what = "sapling" if role and "trunk_cm" in settings else "near"
            if sees(what):
                groups.setdefault((what, mesh.path), []).append(transform((x, y, z), q, (s, s, s)))
            placed += 1
            if far and role == 0:
                f = min(far, key=lambda m: abs(m.height - mesh.height))
                fs = s * mesh.height / f.height
                t = transform((x, y, z), q, (fs, fs, fs))
                imp = getattr(meshes, "impostors", {}).get(mesh.path)
                if imp is not None:
                    if f.top_slot is not None and IMPOSTOR_START_M > BILLBOARD_START_M and sees("cards"):
                        groups.setdefault(("cards", f.path), []).append(t)
                    groups.setdefault(("impostor", imp.path), []).append(transform((x, y, z), q, (s, s, s)))
                else:
                    if f.top_slot is not None and sees("band"):
                        groups.setdefault(("band", f.path), []).append(t)
                    # Past FAR_THIN_M only every few billboards still draws (a fixed pick by position).
                    what = "far" if thin_keep(x, y) else "mid"
                    groups.setdefault((what, f.path), []).append(t)
            if role == 0 and meshes.table[name]["collision"] and sees("collider"):
                # One collider component per visual mesh, so it can be paired with that
                # mesh's component (see UWildernessNatureCollision).
                groups.setdefault(("collider", mesh.path), []).append(collider(meshes.collider, settings, mesh, x, y, z, q, s))
                # Snapped to the ground under the tree or rock, not under the collider's centre.
                ground_at.setdefault((cell_of(x, y), mesh.path), []).append(unreal.Vector2D(x, y))
        counts[name] = placed
    # Groups emptied by band_sees leave no empty cell behind.
    return {k: v for k, v in cells.items() if v}, counts, ground_at


def thin_keep(x, y):
    """True for the FAR_THIN_KEEP share of trees whose billboard draws past FAR_THIN_M."""
    h = math.sin(x * 0.0012989 + y * 0.0078233) * 43758.5453
    return h - math.floor(h) < FAR_THIN_KEEP


def collider(c, settings, mesh, x, y, z, q, s):
    """Transform of the hidden cylinder c: the trunk of a tree, or most of a rock's bounds."""
    if "trunk_cm" in settings:
        radius, height = settings["trunk_cm"]
        size = (2 * radius * s, 2 * radius * s, height)
        centre = (0.0, 0.0, height * 0.5)
    else:
        f = settings["rock_fraction"]
        size = tuple(d * s * f for d in mesh.size)
        centre = tuple(v * s for v in mesh.centre)
    scale3 = tuple(d / cd for d, cd in zip(size, c.size))
    # Offset so the scaled collider's bounds centre lands on the wanted centre.
    off = tuple(w - cc * sc for w, cc, sc in zip(centre, c.centre, scale3))
    dx, dy, dz = rotate(q, off)
    return transform((x + dx, y + dy, z + dz), q, scale3)


def configure(comp, what, settings, mesh_info, has_far):
    if what == "collider":
        comp.set_collision_profile_name("BlockAll")
        comp.set_editor_property("visible", False)
        comp.set_editor_property("hidden_in_game", True)
        comp.set_editor_property("cast_shadow", False)
        return
    comp.set_collision_profile_name("NoCollision")
    for slot, mat in enumerate(mesh_info.materials):
        if mat is not None:
            comp.set_material(slot, mat)
    comp.set_editor_property("cast_shadow", settings["shadow"])
    end_m = NEAR_END_M if what == "near" and has_far else settings["cull_m"]
    start_m = 0
    if what in ("band", "cards"):
        comp.set_material(mesh_info.top_slot, hidden_material())
        start_m, end_m = BILLBOARD_START_M, TOP_CARD_M if what == "band" else IMPOSTOR_START_M
        # Out of ray tracing and the distance fields. For the band, the far component puts the
        # same trees there. The cards' trees are there only as the near meshes, out to
        # NEAR_END_M: past it nothing of them is (the impostors stay out, see below). Both keep
        # cast_shadow: shadows follow the draw distances.
        comp.set_editor_property("visible_in_ray_tracing", False)
        comp.set_editor_property("affect_distance_field_lighting", False)
    if what in ("far", "mid"):
        # Both the HISM and the Nanite proxies ignore the draw distances unless an end
        # distance is set too, so far meshes would also draw up close.
        end_m = FAR_END_M if what == "far" else FAR_THIN_M
        start_m = BILLBOARD_START_M if mesh_info.top_slot is None else TOP_CARD_M
    if what == "impostor":
        # The material turns each quad towards the viewer (world position offset) at every
        # distance, so no WPO cut-off. In a shadow view it faces the light; Rigid keeps the
        # virtual shadow map's cached pages, which an offset would otherwise redraw every frame.
        start_m, end_m = IMPOSTOR_START_M, FAR_END_M
        comp.set_editor_property("shadow_cache_invalidation_behavior",
                                 unreal.ShadowCacheInvalidationBehavior.RIGID)
        # Ray tracing and the distance fields would see the quad as it is stored (a flat card
        # turned with the tree), not as the material turns it.
        comp.set_editor_property("visible_in_ray_tracing", False)
        comp.set_editor_property("affect_distance_field_lighting", False)
    if what == "sapling":
        end_m = SAPLING_END_M
    if end_m > 0:
        # The whole component stops drawing once its cell is out of reach, so the renderer
        # does not have to cull its instances one by one (the bounds are the cell's).
        comp.set_cull_distance((end_m + CELL_M * 0.75) * 100)
    # The near limit is the min draw distance. An instanced static mesh's "start cull
    # distance" is where instances begin to fade out, not where they begin to draw; set to
    # NEAR_END_M it left every billboard drawing from 0 m, so each near pine showed its
    # billboard's horizontal top card as a disc halfway up the trunk (WILD-21).
    comp.set_editor_property("instance_min_draw_distance", int(start_m * 100))
    comp.set_editor_property("instance_end_cull_distance", int(end_m * 100))
    if isinstance(comp, unreal.InstancedStaticMeshComponent) and what != "impostor":
        comp.set_editor_property("world_position_offset_disable_distance", int(WPO_DISABLE_M * 100))


# Package roots the builds write (the map, its external actors and objects, the terrain
# material, the lakes). FabUsageFixes copies are saved where they are made.
OWN_ROOTS = ("/Game/Maps/", "/Game/__ExternalActors__/Maps/", "/Game/__ExternalObjects__/Maps/",
             "/Game/Terrain/", "/Game/Water/")


TEST_ROOT = "/Game/Test/"


def own_roots(map_path=None):
    """Package-name prefixes the builds may save: OWN_ROOTS, plus, when the build targets a
    test map under TEST_ROOT, that map's own packages (its HLOD layers "<map>_...", external
    actors and objects). The map package itself is matched exactly (is_own); a prefix of
    the bare map path would also match a sibling map such as WaterTest2. Never a pack folder."""
    if not map_path or not map_path.startswith(TEST_ROOT):
        return OWN_ROOTS
    rel = map_path[len("/Game"):]
    return OWN_ROOTS + (f"{map_path}_", f"{map_path}/", f"/Game/__ExternalActors__{rel}/",
                        f"/Game/__ExternalObjects__{rel}/")


def is_own(package_name, map_path=None):
    """Whether save_own_packages may save this package (see own_roots)."""
    is_test_map = bool(map_path) and map_path.startswith(TEST_ROOT)
    return (is_test_map and package_name == map_path) or package_name.startswith(own_roots(map_path))


def save_own_packages(map_path=None):
    """Save the dirty packages under own_roots(map_path). Loading Fab meshes and materials
    can dirty them; those are left unsaved (and named in the log), so a build never
    rewrites a pack."""
    utils = unreal.EditorLoadingAndSavingUtils
    dirty = list(utils.get_dirty_map_packages()) + list(utils.get_dirty_content_packages())
    own = [p for p in dirty if is_own(p.get_name(), map_path)]
    other = sorted(p.get_name() for p in dirty if not is_own(p.get_name(), map_path))
    if other:
        log(f"not saving {len(other)} dirty package(s) outside our folders: {', '.join(other[:5])}"
            + (" ..." if len(other) > 5 else ""))
    return utils.save_packages(own, True) if own else True


def delete_existing():
    import streaming
    sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    # With streaming on, the editor loads none of the cells by itself.
    old = [a for a in streaming.load_all_actors() if streaming.is_nature(a)]
    for a in old:
        sub.destroy_actor(a)
    log(f"removed {len(old)} old nature cell(s)")


def build(landscape, region=None, meshes=None):
    """Replace the nature cells in the open map. region = (xmin, xmax, ymin, ymax) cm, or
    None for the whole map. Pass meshes (a Meshes) loaded before the map if the map
    already shows nature meshes."""
    meshes = meshes or Meshes()
    delete_existing()
    if not meshes.kinds:
        log("no nature meshes in this checkout; the map has no trees or rocks")
        return {}

    cells, counts, ground_at = gather(read_placement(), meshes, region)
    band_cells, band_counts, _ = gather(read_band_placement(), meshes, region, band=True)
    lib = unreal.WildernessBuildLibrary
    components = 0
    every = [(key, groups, False) for key, groups in sorted(cells.items())]
    every += [(key, groups, True) for key, groups in sorted(band_cells.items())]
    for (row, col), groups, past_edge in every:
        centre = (MAP_ORIGIN_CM + (col + 0.5) * CELL_M * 100, MAP_ORIGIN_CM + (row + 0.5) * CELL_M * 100, 0.0)
        label = f"NatureEdge_{row}_{col}" if past_edge else f"Nature_{row:02d}_{col:02d}"
        actor = lib.spawn_empty_actor(label, unreal.Vector(*centre))
        actor.set_folder_path(FOLDER)
        actor.tags = [TAG]
        made = {}
        for (what, key), transforms in sorted(groups.items()):
            name, info = meshes.by_path[key]
            if what == "collider":
                info = meshes.collider
            at = ground_at[((row, col), key)] if what == "collider" else []
            # Past the edge each transform carries its own ground height.
            comp = lib.add_mesh_instances(actor, info.asset, transforms, None if past_edge else landscape, at)
            if comp is None:
                raise RuntimeError(f"could not add instances of {key}")
            configure(comp, what, KIND_SETTINGS[name], info, bool(meshes.kinds[name][2]))
            lib.register_instances(comp)
            made[(what, key)] = comp
            components += 1
        # Colliders stay off in a checkout whose visual mesh is missing (no invisible walls).
        pairs = [unreal.WildernessColliderPair(collider=comp, visual=made[("near", key)])
                 for (what, key), comp in made.items() if what == "collider"]
        if pairs and lib.add_nature_collision(actor, pairs) is None:
            raise RuntimeError(f"could not add the collision guard to cell {row}, {col}")
    for name, n in counts.items():
        log(f"{name}: {n} instances, {band_counts.get(name, 0)} past the edge")
    log(f"{len(cells)} cells and {len(band_cells)} past the edge, {components} components")
    return counts


def main():
    """Rebuild only the nature of the map named by NATURE_MAP and save it. The editor starts
    on another map (see build_nature.sh) so the meshes load before the map shows them."""
    map_path = os.environ.get("NATURE_MAP", "/Game/Maps/Tetons")
    meshes = Meshes()
    if not unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).load_level(map_path):
        raise RuntimeError(f"could not open {map_path}")
    sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    landscapes = [a for a in sub.get_all_level_actors() if isinstance(a, unreal.Landscape)]
    if len(landscapes) != 1:
        raise RuntimeError(f"expected one landscape in {map_path}, found {len(landscapes)}")
    if os.environ.get("NATURE_KINDS"):
        # Quick tests: only these kinds (comma-separated).
        keep = os.environ["NATURE_KINDS"].split(",")
        meshes.kinds = {k: v for k, v in meshes.kinds.items() if k in keep}
        meshes.index()
    region = None
    if os.environ.get("NATURE_REGION"):
        region = tuple(float(v) for v in os.environ["NATURE_REGION"].split(","))
    build(landscapes[0], region, meshes)
    import streaming
    streaming.configure()
    if not save_own_packages(map_path):
        raise RuntimeError("save failed")
    log(f"saved {map_path}")


if __name__ == "__main__":
    main()
    unreal.WildernessBuildLibrary.quit_editor_now()
