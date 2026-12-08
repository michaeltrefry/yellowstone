#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "WildernessLake.generated.h"

class UStaticMeshComponent;

/**
 * A lake: a flat water surface mesh at the lake's elevation, plus its shoreline
 * polygon so the explorer can tell when they are in the water.
 *
 * The lake bed is carved into the terrain heightmap; this actor only adds the
 * surface. Built by the editor tools (UWildernessBuildLibrary::CreateLakeSurface).
 */
UCLASS()
class WILDERNESS_API AWildernessLake : public AActor
{
	GENERATED_BODY()

public:
	AWildernessLake();

	/** The lake whose water column contains this world XY, if any. */
	static AWildernessLake* FindAt(const UWorld* World, const FVector2D& XY);

	bool ContainsXY(const FVector2D& XY) const;

	double GetSurfaceZ() const { return SurfaceZ; }

	UStaticMeshComponent* GetSurface() const { return Surface; }

	/** Editor build: set the shoreline (world XY) and surface height (world Z, cm). */
	void SetShape(const TArray<FVector2D>& InOutline, double InSurfaceZ);

protected:
	virtual void BeginPlay() override;
	virtual void EndPlay(const EEndPlayReason::Type EndPlayReason) override;

	UPROPERTY(VisibleAnywhere, Category = "Lake")
	TObjectPtr<UStaticMeshComponent> Surface;

	UPROPERTY(VisibleAnywhere, Category = "Lake")
	double SurfaceZ = 0.0;

	/** Shoreline, world XY in cm, without a repeated closing point. */
	UPROPERTY(VisibleAnywhere, Category = "Lake")
	TArray<FVector2D> Outline;

	UPROPERTY(VisibleAnywhere, Category = "Lake")
	FBox2D OutlineBounds = FBox2D(ForceInit);
};
