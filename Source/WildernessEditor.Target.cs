using UnrealBuildTool;

public class WildernessEditorTarget : TargetRules
{
	public WildernessEditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.AddRange(new string[] { "Wilderness", "WildernessEditor" });
	}
}
