"""Build /Game/Maps/Wilderness: sky, sun, clouds, fog and a placeholder ground.

Run headless:
  UnrealEditor-Cmd.exe Wilderness.uproject -ExecutePythonScript=Tools/build_starter_map.py -unattended -nosplash -nullrhi

The placeholder ground is replaced by the real landscape in a later step.
"""

import unreal

MAP_PATH = "/Game/Maps/Wilderness"

level_editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)


def spawn(cls, location=(0, 0, 0), rotation=(0, 0, 0), label=None):
    actor = actors.spawn_actor_from_class(
        cls,
        unreal.Vector(*location),
        unreal.Rotator(roll=rotation[0], pitch=rotation[1], yaw=rotation[2]),
    )
    if label:
        actor.set_actor_label(label)
    return actor


def component(actor, cls):
    return actor.get_component_by_class(cls)


# The map is the editor's startup map, so it is usually already loaded and
# cannot be deleted: rebuild it in place instead.
if unreal.EditorAssetLibrary.does_asset_exist(MAP_PATH):
    if not level_editor.load_level(MAP_PATH):
        raise RuntimeError(f"could not load {MAP_PATH}")
    actors.destroy_actors(
        [a for a in actors.get_all_level_actors() if not isinstance(a, unreal.WorldSettings)]
    )
elif not level_editor.new_level(MAP_PATH):
    raise RuntimeError(f"could not create {MAP_PATH}")

# Late-afternoon sun: low enough for long shadows and warm light.
sun = spawn(unreal.DirectionalLight, (0, 0, 2000), (0, -22, 135), "Sun")
sun_light = component(sun, unreal.DirectionalLightComponent)
sun_light.set_mobility(unreal.ComponentMobility.MOVABLE)
sun_light.set_editor_property("atmosphere_sun_light", True)
sun_light.set_editor_property("intensity", 10.0)
sun_light.set_editor_property("cast_cloud_shadows", True)

spawn(unreal.SkyAtmosphere, label="SkyAtmosphere")
clouds = spawn(unreal.VolumetricCloud, label="Clouds")
# Fewer self-shadow samples per cloud ray: about 2 ms less GPU time a frame with no
# visible change (WILD-5, docs/HANDOFF.md "Frame rate").
clouds.get_component_by_class(unreal.VolumetricCloudComponent).set_editor_property(
    "shadow_view_sample_count_scale", 0.3)

sky = spawn(unreal.SkyLight, (0, 0, 1000), label="SkyLight")
sky_light = component(sky, unreal.SkyLightComponent)
sky_light.set_mobility(unreal.ComponentMobility.MOVABLE)
sky_light.set_editor_property("real_time_capture", True)

fog = spawn(unreal.ExponentialHeightFog, (0, 0, 0), label="HeightFog")
fog_comp = component(fog, unreal.ExponentialHeightFogComponent)
fog_comp.set_editor_property("fog_density", 0.004)
fog_comp.set_editor_property("fog_height_falloff", 0.15)
fog_comp.set_editor_property("enable_volumetric_fog", True)

post = spawn(unreal.PostProcessVolume, label="PostProcess")
post.set_editor_property("unbound", True)

# Placeholder ground: a 4 km square so there is somewhere to walk.
plane_mesh = unreal.load_asset("/Engine/BasicShapes/Plane.Plane")
ground = spawn(unreal.StaticMeshActor, (0, 0, 0), label="PlaceholderGround")
ground.static_mesh_component.set_static_mesh(plane_mesh)
ground.set_actor_scale3d(unreal.Vector(4000, 4000, 1))

# A few boulders for a sense of scale and to test photo-mode focus.
rock_mesh = unreal.load_asset("/Engine/BasicShapes/Sphere.Sphere")
for i, (x, y, s) in enumerate([(1500, 300, 3), (2600, -900, 6), (5200, 1400, 12), (9000, -2500, 25)]):
    rock = spawn(unreal.StaticMeshActor, (x, y, s * 25), label=f"Boulder{i}")
    rock.static_mesh_component.set_static_mesh(rock_mesh)
    rock.set_actor_scale3d(unreal.Vector(s, s * 0.8, s * 0.6))

spawn(unreal.PlayerStart, (0, 0, 120), (0, 0, 0), "PlayerStart")

if not level_editor.save_current_level():
    raise RuntimeError("save failed")
unreal.log(f"Wilderness: built {MAP_PATH}")
unreal.WildernessBuildLibrary.quit_editor_now()
