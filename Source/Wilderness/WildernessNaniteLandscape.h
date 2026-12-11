#pragma once

#include "CoreMinimal.h"
#include "Subsystems/WorldSubsystem.h"
#include "WildernessNaniteLandscape.generated.h"

class ULevel;

/**
 * One material for the whole Nanite landscape (WILD-17), in game worlds.
 *
 * The landscape gives each of its 4,096 components its own material instance (it carries
 * that component's heightmap and weightmaps), and the Nanite landscape mesh keeps one
 * material slot per component. Nanite rasterises and shades one bin per distinct material
 * and dispatches every bin each frame, with pixels or without: about 34,000 GPU dispatches a
 * frame (main, shadow and base passes) against about 600 with the old landscape. Encoding
 * them kept the render workers busy for about 13 ms a frame, which the render thread waited
 * out. M_TetonTerrain reads no paint layers and no heightmap, so every component's instance
 * renders the same as the landscape material itself; each slot is drawn with that one
 * material instead (one bin). An instance that sets any parameter besides its heightmap
 * (paint layers) keeps its own.
 *
 * Console variable wild.SharedLandscapeMaterial (1 on, 0 off) switches it while running,
 * for A/B runs.
 */
UCLASS()
class WILDERNESS_API UWildernessNaniteLandscape : public UTickableWorldSubsystem
{
	GENERATED_BODY()

public:
	virtual bool ShouldCreateSubsystem(UObject* Outer) const override;
	virtual void OnWorldBeginPlay(UWorld& InWorld) override;
	virtual void Deinitialize() override;
	virtual void Tick(float DeltaTime) override;
	virtual TStatId GetStatId() const override;

private:
	/** Shares (or, if bSharedMaterial is false, restores) the materials of every Nanite
	 *  landscape component in Level, or in the whole world if Level is null. */
	void Apply(ULevel* Level);
	void OnLevelAdded(ULevel* Level, UWorld* World);

	bool bSharedMaterial = false;
	FDelegateHandle LevelAddedHandle;
};
