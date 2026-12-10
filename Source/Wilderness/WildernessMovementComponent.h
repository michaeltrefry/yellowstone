#pragma once

#include "CoreMinimal.h"
#include "GameFramework/CharacterMovementComponent.h"
#include "WildernessMovementComponent.generated.h"

class AWildernessLake;

/**
 * Character movement that swims in the lakes.
 *
 * Lakes are irregular shoreline polygons, not brush volumes, so this component
 * decides "in the water" itself: inside a lake's outline with the capsule centre
 * below its surface. While there it reports a water physics volume, which is all
 * the engine's swimming physics needs.
 */
UCLASS()
class WILDERNESS_API UWildernessMovementComponent : public UCharacterMovementComponent
{
	GENERATED_BODY()

public:
	UWildernessMovementComponent();

	virtual APhysicsVolume* GetPhysicsVolume() const override;
	virtual bool IsInWater() const override;
	virtual float ImmersionDepth() const override;

	/** True when the camera height is below the lake surface. */
	bool IsEyeUnderwater(float EyeHeight) const;

	/** The lake whose shoreline contains the character, if any. */
	const AWildernessLake* GetCurrentLake() const { return CurrentLake.Get(); }

	/** The fraction of the capsule under water at which wading turns into swimming. */
	float GetSwimImmersion() const { return SwimImmersion; }

protected:
	virtual void BeginPlay() override;
	virtual void EndPlay(const EEndPlayReason::Type EndPlayReason) override;
	virtual void UpdateCharacterStateBeforeMovement(float DeltaSeconds) override;

	/** Start swimming once this fraction of the capsule is under water; shallower is wading. */
	UPROPERTY(EditAnywhere, Category = "Swimming")
	float SwimImmersion = 0.55f;

private:
	/** Lake under the character this frame, if any. */
	TWeakObjectPtr<AWildernessLake> CurrentLake;

	/** Brushless water volume handed to the swimming physics while in a lake. */
	UPROPERTY(Transient)
	TObjectPtr<APhysicsVolume> LakeWater;
};
