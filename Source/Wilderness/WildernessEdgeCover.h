#pragma once

#include "CoreMinimal.h"
#include "Engine/DataAsset.h"
#include "Subsystems/WorldSubsystem.h"
#include "WildernessEdgeCover.generated.h"

class AActor;
class UHierarchicalInstancedStaticMeshComponent;
class ULandscapeGrassType;
struct FGrassVariety;

/** One strip of samples past one side of the playable map (see UWildernessEdgeCoverData). */
USTRUCT()
struct FWildernessEdgeCoverStrip
{
	GENERATED_BODY()

	/** World position (cm) of sample (0, 0); sample (i, j) is at Origin + (i, j) * Step. */
	UPROPERTY()
	FVector2f Origin = FVector2f::ZeroVector;

	UPROPERTY()
	int32 NX = 0;

	UPROPERTY()
	int32 NY = 0;

	/** Ground height (world cm) of the distant terrain mesh, row by row (NY rows of NX). */
	UPROPERTY()
	TArray<float> Heights;

	/** Per sample, 3 bytes: how much grass, wildflowers and sagebrush grow there (0-255). */
	UPROPERTY()
	TArray<uint8> Cover;
};

/**
 * The ground past the playable map's edge (WILD-24), for UWildernessEdgeCover: four strips of
 * samples (north and south with the corners, then west and east) of the distant terrain mesh's
 * height and of the terrain material's grass output (the same three kinds as the landscape's
 * grass types). Built by UWildernessBuildLibrary::BuildEdgeCoverData from Tools/distant_mesh.py's
 * Saved/Distant/edge_cover.bin.
 */
UCLASS()
class WILDERNESS_API UWildernessEdgeCoverData : public UDataAsset
{
	GENERATED_BODY()

public:
	/** Half the playable map's width, the band's width past the edge and the sample step (cm). */
	UPROPERTY()
	float HalfWidth = 0.f;

	UPROPERTY()
	float Width = 0.f;

	UPROPERTY()
	float Step = 0.f;

	UPROPERTY()
	TArray<FWildernessEdgeCoverStrip> Strips;

	/** Height (cm), normal and the three cover weights (0..1) at world X, Y; false if no strip
	 *  covers the point (inside the map or past the band). */
	bool Sample(float X, float Y, float& OutZ, FVector3f& OutNormal, float OutCover[3]) const;
};

/**
 * Grass, wildflowers and sagebrush past the playable map's edge (WILD-24), in game worlds. The
 * landscape's grass types grow only on the landscape; past its edge the ground is the distant
 * terrain mesh. Near the edge this subsystem grows the same varieties (meshes, densities, scales,
 * cull distances, shadows, scaled by grass.DensityScale and grass.CullDistanceScale like the
 * landscape's) on that mesh from UWildernessEdgeCoverData, in TileCm square tiles
 * made when the camera comes within reach of them (the largest end cull distance) and dropped
 * when it leaves; far from the edge it does nothing. Placement is a jittered grid fixed in the
 * world, so a tile made again grows the same plants.
 *
 * Console variable wild.EdgeCover (1 on, 0 off) turns it off and on while running, for A/B runs.
 */
UCLASS()
class WILDERNESS_API UWildernessEdgeCover : public UTickableWorldSubsystem
{
	GENERATED_BODY()

public:
	virtual bool ShouldCreateSubsystem(UObject* Outer) const override;
	virtual void OnWorldBeginPlay(UWorld& InWorld) override;
	virtual void Tick(float DeltaTime) override;
	virtual TStatId GetStatId() const override;
	virtual bool IsTickable() const override;

	/** Tile width (cm): 50 m. */
	static constexpr float TileCm = 5000.f;

	/** A tile is dropped once the camera is this much (cm) further than its reach. */
	static constexpr float DropMarginCm = 2000.f;

	/** Most tiles made per frame (a tile takes well under a millisecond). */
	static constexpr int32 TilesPerFrame = 2;

	/** One grass variety of a landscape grass type, and which cover weight it follows. */
	struct FVariety
	{
		int32 Kind = 0;
		int32 Index = 0;
		/** Its index in GrassTypes[Kind]->GrassVarieties (looked up each time: editing the type in PIE
		 *  reallocates that array). */
		int32 TypeVariety = 0;
	};

private:
	/** Placement of one variety over one tile: world transforms of the plants. */
	static void PlaceVariety(const UWildernessEdgeCoverData& Data, const FGrassVariety& Settings, int32 Kind,
		int32 VarietyIndex, const FBox2f& Tile, float DensityScale, TArray<FTransform>& Out);

	/** Reads grass.DensityScale and grass.CullDistanceScale; true if either changed. */
	bool UpdateScales();
	void SetEnabled(bool bOn);
	void MakeTile(const FIntPoint& Key);
	void DropTile(const FIntPoint& Key);

	UPROPERTY(Transient)
	TObjectPtr<UWildernessEdgeCoverData> Data;

	UPROPERTY(Transient)
	TArray<TObjectPtr<ULandscapeGrassType>> GrassTypes;

	UPROPERTY(Transient)
	TObjectPtr<AActor> Owner;

	TArray<FVariety> Varieties;
	TMap<FIntPoint, TArray<TObjectPtr<UHierarchicalInstancedStaticMeshComponent>>> Tiles;

	/** The largest end cull distance of any variety (cm), and that times grass.CullDistanceScale:
	 *  tiles within it of the camera exist. */
	float BaseReachCm = 0.f;
	float ReachCm = 0.f;

	/** The grass.DensityScale and grass.CullDistanceScale the tiles were made with. */
	float DensityScale = 1.f;
	float CullScale = 1.f;
	bool bEnabled = false;
};
