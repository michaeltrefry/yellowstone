#include "WildernessNatureCollision.h"

#include "Components/SkinnedMeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "GameFramework/Actor.h"

DEFINE_LOG_CATEGORY_STATIC(LogWildernessNature, Log, All);

UWildernessNatureCollision::UWildernessNatureCollision()
{
	PrimaryComponentTick.bCanEverTick = false;
}

bool UWildernessNatureCollision::HasMesh(const UPrimitiveComponent* Visual)
{
	if (const UStaticMeshComponent* Static = Cast<UStaticMeshComponent>(Visual))
	{
		return Static->GetStaticMesh() != nullptr;
	}
	if (const USkinnedMeshComponent* Skinned = Cast<USkinnedMeshComponent>(Visual))  // also instanced skinned
	{
		return Skinned->GetSkinnedAsset() != nullptr;
	}
	return false;
}

int32 UWildernessNatureCollision::DisableOrphanColliders()
{
	int32 Disabled = 0;
	for (const FWildernessColliderPair& Pair : Pairs)
	{
		if (Pair.Collider && !HasMesh(Pair.Visual) && Pair.Collider->GetCollisionEnabled() != ECollisionEnabled::NoCollision)
		{
			Pair.Collider->SetCollisionEnabled(ECollisionEnabled::NoCollision);
			++Disabled;
		}
	}
	if (Disabled > 0)
	{
		UE_LOG(LogWildernessNature, Log, TEXT("%s: %d collider(s) turned off, their meshes are missing"),
			*GetNameSafe(GetOwner()), Disabled);
	}
	return Disabled;
}

void UWildernessNatureCollision::BeginPlay()
{
	Super::BeginPlay();
	DisableOrphanColliders();
}
