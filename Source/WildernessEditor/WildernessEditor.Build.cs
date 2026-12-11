using UnrealBuildTool;

public class WildernessEditor : ModuleRules
{
	public WildernessEditor(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[]
		{
			"Core",
			"CoreUObject",
			"Engine",
		});

		PrivateDependencyModuleNames.AddRange(new string[]
		{
			"UnrealEd",
			"AssetRegistry",
			"Landscape",
			"MaterialEditor",
			"Foliage",
			"GeometryCore",
			"MeshDescription",
			"StaticMeshDescription",
			"Water",
			"Wilderness",
		});
	}
}
