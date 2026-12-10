"""World Partition streaming for the Tetons map (WILD-7).

Only the nature cells (Tools/build_nature.py) stream: each loads within LOADING_RANGE_M of
the player, and past that its forest shows as an HLOD: one Nanite mesh per cell merged from
its tree billboards (with their own materials), plus its aspens as instances. Everything else, the terrain, lakes and sky, stays loaded, so the
distant peaks always show and the ground is always there under the player.

The HLOD meshes are built from Fab meshes, so they are built locally and never committed
(Tools/build_hlods.sh; Tools/check_fab.py rejects them). A checkout without them plays, with
no forest past LOADING_RANGE_M.

    import streaming; streaming.configure()   # in an editor with the map open (build scripts)
    Tools/build_nature.sh                       # also runs configure()
"""

import unreal

TAG = "WildernessNature"
# Main grid: one cell per nature cell (build_nature.CELL_M, whose grid starts at -8 cells).
CELL_CM = 127000
# Nature cells within this distance of the player load in full; past it their HLOD shows.
LOADING_RANGE_M = 1500
# HLOD cells: loaded everywhere on the 20 km map (its diagonal is about 29 km).
HLOD_CELL_CM = 254000
HLOD_LOADING_RANGE_M = 32000
# The map's own merged-mesh HLOD layer, made with the map (e.g. Tetons_HLODLayer_Merged).
# Merged, not approximated: on a Mac neither the mesh approximation (Windows only) nor the
# mesh simplifier (ProxyLOD) is available, and the merged billboards keep their look.
HLOD_LAYER_SUFFIX = "_HLODLayer_Merged"

def log(msg):
    unreal.log(f"Wilderness streaming: {msg}")


def load_all_actors():
    """Load every actor of the open World Partition map in the editor (with streaming on, the
    editor loads none of the streamed ones by itself). Returns the loaded actors."""
    descs = unreal.WorldPartitionBlueprintLibrary.get_actor_descs()
    guids = [d.get_editor_property("guid") for d in descs]
    unreal.WorldPartitionBlueprintLibrary.load_actors(guids)
    return unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()


def is_hlod(actor):
    """A built HLOD actor (Tools/build_hlods.sh). The builder owns them, so the setup here
    leaves them alone. load_all_actors() asks for them too, though in UE 5.8 the editor
    does not load them."""
    return actor.get_class().get_name() == "WorldPartitionHLOD" or (
        hasattr(unreal, "WorldPartitionHLOD") and isinstance(actor, unreal.WorldPartitionHLOD))


def is_nature(actor):
    return not is_hlod(actor) and TAG in [str(t) for t in actor.tags]


def hlod_use(comp):
    """How a nature component goes into its cell's HLOD: "merge" for the billboards that
    still draw where the HLODs take over (they have a near limit and end past
    LOADING_RANGE_M), "instance" for meshes with no draw limit (the aspens: too detailed to
    merge), None for the rest (colliders, and full trees with billboards, the billboards
    drawn near without their top card, saplings and rocks, which have all stopped drawing
    before the HLODs start)."""
    if not comp.get_editor_property("visible") or comp.get_editor_property("hidden_in_game"):
        return None
    if not isinstance(comp, unreal.InstancedStaticMeshComponent):
        return None
    end = comp.get_editor_property("instance_end_cull_distance")
    # The end limit also leaves out, on purpose, the "mid" billboards (FAR_THIN_KEEP < 1):
    # they stop at build_nature.FAR_THIN_M (800 m), inside LOADING_RANGE_M, so merged they
    # would put back in the HLODs the trees the cells have already stopped drawing.
    if comp.get_editor_property("instance_min_draw_distance") > 0:
        return "merge" if end == 0 or end > LOADING_RANGE_M * 100 else None
    if end == 0:
        return "instance"
    return None


def configure_hlod_layer():
    world = unreal.EditorLevelLibrary.get_editor_world()
    path = world.get_outermost().get_name() + HLOD_LAYER_SUFFIX
    layer = unreal.load_asset(path)
    if layer is None:
        raise RuntimeError(f"{path} is missing")
    layer.set_editor_property("layer_type", unreal.HLODLayerType.MESH_MERGE)
    layer.set_editor_property("is_spatially_loaded", True)
    layer.set_editor_property("parent_layer", None)
    settings = layer.get_editor_property("hlod_builder_settings")
    merge = settings.get_editor_property("mesh_merge_settings")
    merge.set_editor_property("merge_materials", False)
    merge.set_editor_property("generate_light_map_uv", False)
    merge.set_editor_property("merge_physics_data", False)
    merge.set_editor_property("support_ray_tracing", False)
    merge.set_editor_property("allow_distance_field", False)
    nanite = merge.get_editor_property("nanite_settings")
    nanite.set_editor_property("enabled", True)
    merge.set_editor_property("nanite_settings", nanite)
    settings.set_editor_property("mesh_merge_settings", merge)
    return layer


def configure():
    """Turn streaming on in the open map and set it up as the module docstring says. The
    caller saves (build_nature.save_own_packages)."""
    lib = unreal.WildernessBuildLibrary
    actors = load_all_actors()
    if not lib.set_world_streaming_enabled(True):
        raise RuntimeError("could not enable streaming")
    layer = configure_hlod_layer()
    if not lib.set_streaming_grid(CELL_CM, LOADING_RANGE_M * 100, [layer], [HLOD_CELL_CM],
                                  [HLOD_LOADING_RANGE_M * 100]):
        raise RuntimeError("could not set the streaming grid")
    wp = unreal.EditorLevelLibrary.get_editor_world().get_world_settings().get_editor_property("world_partition")
    wp.set_editor_property("DefaultHLODLayer", None)
    cells = relevant = hlods = 0
    for actor in actors:
        if is_hlod(actor):
            hlods += 1
        elif is_nature(actor):
            cells += 1
            if not lib.set_actor_spatially_loaded(actor, True):
                raise RuntimeError(f"could not make {actor.get_actor_label()} stream")
            actor.set_editor_property("hlod_layer", layer)
            for comp in actor.get_components_by_class(unreal.PrimitiveComponent):
                use = hlod_use(comp)
                relevant += use is not None
                comp.set_editor_property("enable_auto_lod_generation", use is not None)
                comp.set_editor_property("hlod_batching_policy", unreal.HLODBatchingPolicy.INSTANCING
                                         if use == "instance" else unreal.HLODBatchingPolicy.NONE)
        elif actor.get_editor_property("is_spatially_loaded") and not isinstance(actor, unreal.Landscape):
            if not lib.set_actor_spatially_loaded(actor, False):
                raise RuntimeError(f"could not make {actor.get_actor_label()} always loaded")
    log(f"streaming on: {cells} nature cell(s) stream within {LOADING_RANGE_M} m, "
        f"{relevant} component(s) go into their HLODs; {hlods} built HLOD actor(s) left as they are")


def main():
    """Set up streaming on the map named by NATURE_MAP (default the Tetons) and save it,
    without rebuilding anything (Tools/streaming.sh)."""
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import build_nature
    map_path = os.environ.get("NATURE_MAP", "/Game/Maps/Tetons")
    build_nature.Meshes()  # load the nature meshes before the map shows them
    if not unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).load_level(map_path):
        raise RuntimeError(f"could not open {map_path}")
    configure()
    if not build_nature.save_own_packages(map_path):
        raise RuntimeError("save failed")
    log(f"saved {map_path}")


if __name__ == "__main__":
    main()
    unreal.WildernessBuildLibrary.quit_editor_now()
