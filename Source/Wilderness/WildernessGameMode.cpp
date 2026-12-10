#include "WildernessGameMode.h"

#include "WildernessCharacter.h"

#if !UE_BUILD_SHIPPING
#include "Engine/Engine.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "HAL/IConsoleManager.h"

namespace
{
// For frame-time A/B runs: hide the distant terrain around the playable map (WILD-18; the
// actor Tools/build_distant.py tags WildernessDistant). The map-edge walls stay.
void ApplyDistantTerrain(IConsoleVariable* Var)
{
	if (!GEngine)
	{
		return;
	}
	const bool bShow = Var->GetInt() != 0;
	for (const FWorldContext& Context : GEngine->GetWorldContexts())
	{
		UWorld* World = Context.World();
		if (!World || !World->IsGameWorld())
		{
			continue;
		}
		for (TActorIterator<AActor> It(World); It; ++It)
		{
			if (It->ActorHasTag(TEXT("WildernessDistant")))
			{
				It->SetActorHiddenInGame(!bShow);
			}
		}
	}
}

TAutoConsoleVariable<int32> CVarDistantTerrain(
	TEXT("wild.DistantTerrain"), 1,
	TEXT("The distant terrain around the playable map (WILD-18): 1 shown, 0 hidden (for A/B runs)."),
	FConsoleVariableDelegate::CreateStatic(&ApplyDistantTerrain),
	ECVF_Default);
}
#endif

AWildernessGameMode::AWildernessGameMode()
{
	DefaultPawnClass = AWildernessCharacter::StaticClass();
}
