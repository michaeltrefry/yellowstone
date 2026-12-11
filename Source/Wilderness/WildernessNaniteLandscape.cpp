#include "WildernessNaniteLandscape.h"

#include "Algo/Find.h"
#include "Engine/Level.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "HAL/IConsoleManager.h"
#include "LandscapeMaterialInstanceConstant.h"
#include "LandscapeNaniteComponent.h"
#include "LandscapeProxy.h"

DEFINE_LOG_CATEGORY_STATIC(LogWildernessNaniteLandscape, Log, All);

static TAutoConsoleVariable<int32> CVarSharedLandscapeMaterial(
	TEXT("wild.SharedLandscapeMaterial"), 1,
	TEXT("Nanite landscape (WILD-17): 1 draws every component with the landscape's shared material instance "
		 "(one Nanite bin), 0 with each component's own instance (one bin per component)."),
	ECVF_Default);

namespace
{
/** True if Instance sets no parameter of its own except those named in Allowed. */
bool SetsOnly(const UMaterialInstance& Instance, std::initializer_list<FName> Allowed)
{
	for (const FTextureParameterValue& Value : Instance.TextureParameterValues)
	{
		if (!Algo::Find(Allowed, Value.ParameterInfo.Name))
		{
			return false;
		}
	}
	return Instance.VectorParameterValues.IsEmpty() && Instance.ScalarParameterValues.IsEmpty()
		&& Instance.DoubleVectorParameterValues.IsEmpty();
}

/**
 * LandscapeMaterial if Source, a landscape component's own instance, renders the same as it:
 * Source sets only its component's heightmap (which the Nanite mesh does not need), and its
 * parent, the combination instance, sets nothing over LandscapeMaterial (no paint layers).
 * Otherwise null.
 */
UMaterialInterface* SharedMaterial(UMaterialInterface* Source, UMaterialInterface* LandscapeMaterial)
{
	const ULandscapeMaterialInstanceConstant* Own = Cast<ULandscapeMaterialInstanceConstant>(Source);
	const ULandscapeMaterialInstanceConstant* Combination = Own ? Cast<ULandscapeMaterialInstanceConstant>(Own->Parent) : nullptr;
	if (!LandscapeMaterial || !Combination || Combination->Parent != LandscapeMaterial)
	{
		return nullptr;
	}
	return SetsOnly(*Own, {TEXT("Heightmap")}) && SetsOnly(*Combination, {}) ? LandscapeMaterial : nullptr;
}
}

bool UWildernessNaniteLandscape::ShouldCreateSubsystem(UObject* Outer) const
{
	const UWorld* World = Cast<UWorld>(Outer);
	return World && (World->WorldType == EWorldType::Game || World->WorldType == EWorldType::PIE)
		&& Super::ShouldCreateSubsystem(Outer);
}

void UWildernessNaniteLandscape::OnWorldBeginPlay(UWorld& InWorld)
{
	Super::OnWorldBeginPlay(InWorld);
	LevelAddedHandle = FWorldDelegates::LevelAddedToWorld.AddUObject(this, &UWildernessNaniteLandscape::OnLevelAdded);
	bSharedMaterial = CVarSharedLandscapeMaterial.GetValueOnGameThread() != 0;
	if (bSharedMaterial)
	{
		Apply(nullptr);
	}
}

void UWildernessNaniteLandscape::Deinitialize()
{
	FWorldDelegates::LevelAddedToWorld.Remove(LevelAddedHandle);
	Super::Deinitialize();
}

void UWildernessNaniteLandscape::OnLevelAdded(ULevel* Level, UWorld* World)
{
	if (bSharedMaterial && World == GetWorld() && World->HasBegunPlay())
	{
		Apply(Level);
	}
}

void UWildernessNaniteLandscape::Tick(float DeltaTime)
{
	const bool bShared = CVarSharedLandscapeMaterial.GetValueOnGameThread() != 0;
	if (bShared != bSharedMaterial && GetWorld()->HasBegunPlay())
	{
		bSharedMaterial = bShared;
		Apply(nullptr);
	}
}

TStatId UWildernessNaniteLandscape::GetStatId() const
{
	RETURN_QUICK_DECLARE_CYCLE_STAT(UWildernessNaniteLandscape, STATGROUP_Tickables);
}

void UWildernessNaniteLandscape::Apply(ULevel* Level)
{
	int32 NumComponents = 0, NumSlots = 0;
	TSet<UMaterialInterface*> Drawn;
	for (TActorIterator<ALandscapeProxy> It(GetWorld()); It; ++It)
	{
		if (Level && It->GetLevel() != Level)
		{
			continue;
		}
		TInlineComponentArray<ULandscapeNaniteComponent*> NaniteComponents(*It);
		for (ULandscapeNaniteComponent* Component : NaniteComponents)
		{
			const UStaticMesh* Mesh = Component->GetStaticMesh();
			if (!Mesh)
			{
				continue;
			}
			++NumComponents;
			Component->EmptyOverrideMaterials();
			const int32 NumMaterials = Mesh->GetStaticMaterials().Num();
			for (int32 Index = 0; Index < NumMaterials; ++Index)
			{
				UMaterialInterface* Own = Mesh->GetMaterial(Index);
				UMaterialInterface* Shared = bSharedMaterial ? SharedMaterial(Own, It->GetLandscapeMaterial()) : nullptr;
				if (Shared)
				{
					Component->SetMaterial(Index, Shared);
				}
				Drawn.Add(Shared ? Shared : Own);
				++NumSlots;
			}
		}
	}
	if (NumComponents > 0)
	{
		UE_LOG(LogWildernessNaniteLandscape, Display,
			TEXT("Wilderness Nanite landscape: %d components, %d material slots, %d distinct materials (%s)"),
			NumComponents, NumSlots, Drawn.Num(), bSharedMaterial ? TEXT("shared") : TEXT("own"));
	}
}
