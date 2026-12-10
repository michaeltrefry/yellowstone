"""Check the built forests and rocks (WILD-6) in a saved map; run by Tools/check_nature.sh.

In the editor (read-only, nothing is saved):
- counts the instances of each kind in the map's nature cells (near meshes only; far
  meshes and colliders are counted separately);
- writes every instance's world XY to Saved/Nature/check_instances.bin (+ .json) for the
  lake check, which runs afterwards in plain Python (nature_placement.py --check-lakes);
- collision test (E5): for SAMPLES instances of each kind, sweeps the player's capsule
  (radius 40 cm, half-height 92 cm, "Pawn" profile, as AWildernessCharacter) horizontally
  through the instance, ignoring the terrain and water: through a tree's trunk with the
  capsule's foot 10 cm above the tree's base, through the centre of a rock's bounds. If
  another instance's collider is in the way, it tries the next of four directions and,
  for rocks, last a sweep straight down onto the rock.
  Full-size trees, boulders and cliff rock must be stopped by their own collider (a rock
  whose every path ends on a neighbour's collider counts as blocked, at most
  MAX_ENCLOSED per kind). Scree
  and saplings must not stop it: no hit on any visual mesh (they have no collider; a
  neighbour's collider in the way does not count either way).
- first calls each cell's UWildernessNatureCollision as BeginPlay does in the game; in a
  checkout without a Fab pack it turns off the colliders of the missing meshes, and SAMPLES
  sweeps through those colliders must then all pass (no invisible walls).
- fails if a kind whose meshes this checkout has has no instances in the map.
"""

import array
import json
import math
import os
import random
import sys

import unreal

PROJECT = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
sys.path.insert(0, os.path.join(PROJECT, "Tools"))
import build_nature  # noqa: E402
import streaming  # noqa: E402

SAMPLES = 40
MAX_ENCLOSED = 2  # samples per kind that may count as blocked only by a neighbour
RADIUS, HALF_HEIGHT = 40.0, 92.0


def log(msg):
    unreal.log(f"Wilderness check: {msg}")


def mesh_path(comp):
    if isinstance(comp, unreal.InstancedStaticMeshComponent):
        mesh = comp.get_editor_property("static_mesh")
    else:
        mesh = comp.get_skinned_asset()
    return mesh.get_path_name().split(".")[0] if mesh else None


def sweep(world, start, end, ignore):
    """The blocking hit of the player's capsule from start to end, as a tuple, or None."""
    hit = unreal.SystemLibrary.capsule_trace_single_by_profile(
        world, start, end, RADIUS, HALF_HEIGHT, "Pawn", False, ignore,
        unreal.DrawDebugTrace.NONE, True)
    if isinstance(hit, tuple):  # some versions return (blocked, hit)
        hit = hit[1] if hit[0] else None
    if hit is None:
        return None
    t = hit.to_tuple()
    return t if t[0] else None


def hit_target(hit, centre, tolerance, collider):
    """What the hit is: "own" if it is the hidden collider whose bounds centre is within
    tolerance (cm) of centre, "visual" if it is a visual mesh, None if nothing or another
    instance's collider."""
    if hit is None:
        return None
    comp, item = hit[10], hit[13]
    if not isinstance(comp, unreal.InstancedStaticMeshComponent) or mesh_path(comp) != build_nature.COLLIDER:
        return "visual"
    c = comp.get_instance_transform(item, True).transform_location(unreal.Vector(*collider.centre))
    return "own" if (c - centre).length() <= tolerance else None


def pick(groups, rng, n):
    """n random (component, instance index) pairs from groups [(component, count)]."""
    total = sum(count for _, count in groups)
    out = []
    for k in sorted(rng.sample(range(total), min(n, total))):
        for comp, count in groups:
            if k < count:
                out.append((comp, k))
                break
            k -= count
    return out


def main():
    meshes = build_nature.Meshes(fix_materials=False)  # nothing is created or saved
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    # With streaming on, the editor loads none of the nature cells by itself.
    actors = streaming.load_all_actors()
    cells = [a for a in actors if streaming.is_nature(a)]
    ignore = [a for a in actors if isinstance(a, (unreal.LandscapeProxy, unreal.WaterBody, unreal.WaterZone))
              or a.get_class().get_name() in ("WildernessLake",)]
    lib = unreal.WildernessBuildLibrary

    sapling_paths = {m.path for k, (full, small, far) in meshes.kinds.items() if k in ("lodgepole_pine", "engelmann_spruce", "aspen") for m in small}
    far_paths = {m.path for (full, small, far) in meshes.kinds.values() for m in far}
    far_paths |= {m.path for m in meshes.impostors.values()}  # the far meshes where baked (WILD-23)
    # Kinds can share meshes (engelmann_spruce uses the lodgepole meshes for now), and then
    # their instances share components: such instances are counted as "kind+kind".
    kinds_of = {}
    for k, groups in meshes.kinds.items():
        for path in {m.path for group in groups for m in group}:
            kinds_of.setdefault(path, []).append(k)
    # What BeginPlay does in the game: colliders whose visual mesh is missing are turned off.
    guarded = 0
    for cell in cells:
        for guard in cell.get_components_by_class(unreal.WildernessNatureCollision):
            guarded += guard.disable_orphan_colliders()
    counts, far_count, colliders, missing = {}, 0, 0, 0
    orphans = []  # (collider component, instance count): turned off, their mesh is missing
    samples = {}
    out = array.array("f")
    index = []
    for cell in cells:
        for comp in cell.get_components_by_class(unreal.PrimitiveComponent):
            if not isinstance(comp, (unreal.InstancedStaticMeshComponent, unreal.InstancedSkinnedMeshComponent)):
                continue
            path = mesh_path(comp)
            locs = lib.get_instance_locations(comp)
            if path == build_nature.COLLIDER:
                colliders += len(locs)
                if comp.get_collision_enabled() == unreal.CollisionEnabled.NO_COLLISION:
                    orphans.append((comp, len(locs)))
                continue
            if path is None:
                # Its mesh did not load (a checkout without that Fab pack).
                missing += len(locs)
                index.append({"kind": "missing mesh", "count": len(locs)})
                for v in locs:
                    out.append(v.x)
                    out.append(v.y)
                continue
            if comp.get_collision_enabled() != unreal.CollisionEnabled.NO_COLLISION:
                raise RuntimeError(f"{cell.get_actor_label()} {path}: visual mesh has collision")
            if path in far_paths:
                # The band components hold the same billboards again, drawn nearer.
                if not build_nature.is_band(comp):
                    far_count += len(locs)
                continue
            kind = "+".join(sorted(kinds_of.get(path, ["unknown"])))
            counts[kind] = counts.get(kind, 0) + len(locs)
            role = "sapling" if (path in sapling_paths or kind == "aspen_young") else "full"
            samples.setdefault((kind, role), []).append((comp, len(locs)))
            index.append({"kind": kind, "count": len(locs)})
            for v in locs:
                out.append(v.x)
                out.append(v.y)

    for kind in sorted(counts):
        log(f"{kind}: {counts[kind]} instances")
    log(f"total {sum(counts.values())} instances, {far_count} far, {colliders} colliders, {len(cells)} cells")
    if missing or guarded:
        log(f"{missing} instances whose mesh is missing; {guarded} collider component(s) turned off "
            f"({sum(n for _, n in orphans)} colliders)")
    # A kind whose meshes this checkout has must have instances: zero means the map was
    # built without it, or its instances could not be read (and the lake count would pass
    # on nothing).
    empty = [k for k in meshes.kinds if not any(k in key.split("+") for key in counts)]
    if empty:
        raise RuntimeError(f"no instances of {', '.join(empty)}, although this checkout has their meshes")

    dump = os.path.join(build_nature.PLACEMENT, "check_instances")
    with open(dump + ".bin", "wb") as fh:
        if sys.byteorder != "little":
            out.byteswap()
        out.tofile(fh)
    with open(dump + ".json", "w", encoding="utf-8") as fh:
        json.dump(index, fh)
    log(f"wrote {dump}.bin")

    rng = random.Random(6)
    failures = 0
    for (kind, role), groups in sorted(samples.items()):
        first = kind.split("+")[0]  # kinds sharing a mesh share the collision setting
        should_block = role == "full" and meshes.table[first]["collision"]
        tree = "trunk_cm" in build_nature.KIND_SETTINGS[first]
        picked = pick(groups, rng, SAMPLES)
        blocked = 0
        enclosed = 0
        for comp, i in picked:
            t = comp.get_instance_transform(i, True)
            info = meshes.by_path[mesh_path(comp)][1]
            if tree:
                # Its own trunk collider is centred half the trunk height above the base.
                base = t.translation
                centre = unreal.Vector(base.x, base.y, base.z + HALF_HEIGHT + 10.0)
                expected = unreal.Vector(base.x, base.y, base.z + build_nature.KIND_SETTINGS[first]["trunk_cm"][1] * 0.5)
                reach = RADIUS + 60.0
            else:
                # A rock's collider is centred on the rock's bounds centre.
                centre = t.transform_location(unreal.Vector(*info.centre))
                expected = centre
                reach = RADIUS + 0.5 * max(info.size[0], info.size[1]) * t.scale3d.x + 100.0
            # Rocks and trees can stand close together: if another instance's collider is in
            # the way, approach from the next quarter instead, and last (rocks) from above.
            yaw = rng.uniform(0, 2 * math.pi)
            paths = []
            for turn in range(4):
                d = unreal.Vector(math.cos(yaw + turn * math.pi / 2), math.sin(yaw + turn * math.pi / 2), 0.0)
                paths.append((centre + d * reach, centre - d * reach))
            if not tree:
                up = unreal.Vector(0.0, 0.0, HALF_HEIGHT + RADIUS + info.size[2] * t.scale3d.z + 100.0)
                paths.append((centre + up, centre))
            for start, end in paths:
                hit = sweep(world, start, end, ignore)
                what = hit_target(hit, expected, 5.0, meshes.collider)
                if hit is None or what is not None:
                    break
            # Every path ended on another instance's collider (rocks lying against each
            # other): the player cannot reach this one either, so it counts as blocked,
            # but no more than MAX_ENCLOSED of the samples may pass that way.
            if should_block and what is None and hit is not None:
                enclosed += 1
                what = "own"
            if (what == "own") if should_block else (what == "visual"):
                blocked += 1
            if ((what == "own") if should_block else (what == "visual")) != should_block:
                got = "nothing" if hit is None else f"{hit[10].get_name()} at {hit[5]}"
                log(f"  {kind} ({role}) at {expected}: sweep hit {got}")
        expect = len(picked) if should_block else 0
        ok = blocked == expect and enclosed <= MAX_ENCLOSED
        failures += 0 if ok else 1
        note = f" ({enclosed} only by a neighbour's collider)" if enclosed else ""
        log(f"collision {kind} ({role}): {blocked} of {len(picked)} sweeps blocked{note}, expected {expect} "
            f"{'OK' if ok else 'FAIL'}")
    # Colliders turned off because their mesh is missing must not block: sweep through them.
    if orphans:
        blocked = 0
        picked = pick(orphans, rng, SAMPLES)
        for comp, i in picked:
            t = comp.get_instance_transform(i, True)
            centre = t.transform_location(unreal.Vector(*meshes.collider.centre))
            half = 0.5 * max(meshes.collider.size[0] * t.scale3d.x, meshes.collider.size[1] * t.scale3d.y)
            yaw = rng.uniform(0, 2 * math.pi)
            d = unreal.Vector(math.cos(yaw), math.sin(yaw), 0.0) * (RADIUS + half + 100.0)
            hit = sweep(world, centre + d, centre - d, ignore)
            if hit is not None:
                blocked += 1
                log(f"  missing mesh at {centre}: sweep hit {hit[10].get_name()} at {hit[5]}")
        ok = blocked == 0
        failures += 0 if ok else 1
        log(f"collision where the mesh is missing: {blocked} of {len(picked)} sweeps blocked, expected 0 "
            f"{'OK' if ok else 'FAIL'}")
    log("collision test " + ("passed" if failures == 0 else f"FAILED for {failures} group(s)"))


main()
unreal.WildernessBuildLibrary.quit_editor_now()
