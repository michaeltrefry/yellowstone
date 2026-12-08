#include "WildernessMovementComponent.h"

#include "Engine/World.h"
#include "GameFramework/Character.h"
#include "GameFramework/PhysicsVolume.h"
#include "WildernessLake.h"

UWildernessMovementComponent::UWildernessMovementComponent()
{
	// Float with the head and shoulders out: at rest Buoyancy x immersion = 1, so
	// about 77% of the capsule sits under water and the eyes stay above it.
	Buoyancy = 1.3f;
}

void UWildernessMovementComponent::BeginPlay()
{
	Super::BeginPlay();

	UWorld* World = GetWorld();
	if (World && World->IsGameWorld())
	{
		// With no brush it overlaps nothing, so the engine never selects it on its own;
		// only GetPhysicsVolume() below hands it out.
		FActorSpawnParameters Params;
		Params.ObjectFlags |= RF_Transient;
		Params.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
		LakeWater = World->SpawnActor<APhysicsVolume>(Params);
		if (LakeWater)
		{
			LakeWater->bWaterVolume = true;
			LakeWater->FluidFriction = 0.6f;
		}
	}
}

void UWildernessMovementComponent::EndPlay(const EEndPlayReason::Type EndPlayReason)
{
	if (LakeWater)
	{
		LakeWater->Destroy();
		LakeWater = nullptr;
	}
	Super::EndPlay(EndPlayReason);
}

bool UWildernessMovementComponent::IsInWater() const
{
	const AWildernessLake* Lake = CurrentLake.Get();
	return Lake && LakeWater && UpdatedComponent &&
		UpdatedComponent->GetComponentLocation().Z < Lake->GetSurfaceZ();
}

APhysicsVolume* UWildernessMovementComponent::GetPhysicsVolume() const
{
	return IsInWater() ? LakeWater.Get() : Super::GetPhysicsVolume();
}

float UWildernessMovementComponent::ImmersionDepth() const
{
	const AWildernessLake* Lake = CurrentLake.Get();
	if (!Lake || !UpdatedComponent || !CharacterOwner)
	{
		return 0.f;
	}
	const float HalfHeight = CharacterOwner->GetSimpleCollisionHalfHeight();
	if (HalfHeight <= 0.f)
	{
		return IsInWater() ? 1.f : 0.f;
	}
	const double Bottom = UpdatedComponent->GetComponentLocation().Z - HalfHeight;
	return FMath::Clamp(float((Lake->GetSurfaceZ() - Bottom) / (2.0 * HalfHeight)), 0.f, 1.f);
}

bool UWildernessMovementComponent::IsEyeUnderwater(float EyeHeight) const
{
	const AWildernessLake* Lake = CurrentLake.Get();
	return Lake && UpdatedComponent && UpdatedComponent->GetComponentLocation().Z + EyeHeight < Lake->GetSurfaceZ();
}

void UWildernessMovementComponent::UpdateCharacterStateBeforeMovement(float DeltaSeconds)
{
	Super::UpdateCharacterStateBeforeMovement(DeltaSeconds);

	if (!UpdatedComponent)
	{
		return;
	}
	const FVector Location = UpdatedComponent->GetComponentLocation();
	CurrentLake = AWildernessLake::FindAt(GetWorld(), FVector2D(Location));

	// Wade in until the water is deep enough, then swim. Leaving the water is handled
	// by the swimming physics itself: out of the lake GetPhysicsVolume() is no longer
	// water, and it drops to falling.
	if ((MovementMode == MOVE_Walking || MovementMode == MOVE_NavWalking || MovementMode == MOVE_Falling) &&
		IsInWater() && ImmersionDepth() >= SwimImmersion)
	{
		SetMovementMode(MOVE_Swimming);
	}
}
