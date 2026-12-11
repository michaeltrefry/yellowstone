#pragma once

#include "CoreMinimal.h"
#include "Components/ActorComponent.h"
#include "WildernessNatureCollision.generated.h"

class UPrimitiveComponent;

/** A nature cell's hidden collider component and the visual instanced mesh it stands for. */
USTRUCT(BlueprintType)
struct WILDERNESS_API FWildernessColliderPair
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Wilderness")
	TObjectPtr<UPrimitiveComponent> Collider = nullptr;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Wilderness")
	TObjectPtr<UPrimitiveComponent> Visual = nullptr;
};

/**
 * On a nature cell actor (WILD-6, Tools/build_nature.py): turns off each hidden collider
 * whose visual mesh did not load. The visual meshes are Fab assets that are not in git, so
 * in a checkout without the packs the trees and rocks are missing; their colliders (an
 * engine cylinder) would otherwise still load and block the player as invisible walls.
 * Runs at BeginPlay, so it also covers cells that stream in later.
 */
UCLASS(ClassGroup = (Wilderness), meta = (BlueprintSpawnableComponent))
class WILDERNESS_API UWildernessNatureCollision : public UActorComponent
{
	GENERATED_BODY()

public:
	UWildernessNatureCollision();

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Wilderness")
	TArray<FWildernessColliderPair> Pairs;

	/** True if Visual has a mesh to show (a static mesh, or a skinned asset). */
	static bool HasMesh(const UPrimitiveComponent* Visual);

	/** Turn off the colliders whose visual mesh is missing; returns how many. BeginPlay calls it. */
	UFUNCTION(BlueprintCallable, Category = "Wilderness")
	int32 DisableOrphanColliders();

protected:
	virtual void BeginPlay() override;
};
