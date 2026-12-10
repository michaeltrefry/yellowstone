using UnrealBuildTool;

public class Wilderness : ModuleRules
{
	public Wilderness(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		// Headers sit at the module root; the editor module includes them.
		PublicIncludePaths.Add(ModuleDirectory);

		PublicDependencyModuleNames.AddRange(new string[]
		{
			"Core",
			"CoreUObject",
			"Engine",
			"InputCore",
			"EnhancedInput",
			"Landscape",
			"Slate",
			"SlateCore",
		});
	}
}
