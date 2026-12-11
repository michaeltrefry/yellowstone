#pragma once

#include "CoreMinimal.h"
#include "Engine/DataAsset.h"
#include "WildernessMapData.generated.h"

class UTexture2D;

/** A name drawn on the map at a world point. */
USTRUCT(BlueprintType)
struct FWildernessMapLabel
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Map")
	FString Text;

	/** World X / Y, cm. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Map")
	FVector2D WorldXY = FVector2D::ZeroVector;
};

/**
 * The in-game map (WILD-19): the shaded-relief picture of the landscape, where it sits in the world,
 * its labels and a coarse grid of the highest ground. Made by Tools/import_map.py from
 * SourceData/generated/teton_map.png and teton_map.json (Tools/make_map_image.py), so it holds only
 * the project's own terrain data. The game loads it by path (/Game/Terrain/DA_TetonMap).
 *
 * The picture's top-left corner is WorldMin (north-west: Unreal +X is east, +Y south) and it covers
 * WorldSize x WorldSize cm.
 */
UCLASS(BlueprintType)
class WILDERNESS_API UWildernessMapData : public UDataAsset
{
	GENERATED_BODY()

public:
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Map")
	TObjectPtr<UTexture2D> Image;

	/** World X / Y (cm) of the picture's top-left corner. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Map")
	FVector2D WorldMin = FVector2D::ZeroVector;

	/** Side of the square the picture covers, cm. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Map")
	double WorldSize = 0.0;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Map")
	TArray<FWildernessMapLabel> Labels;

	/** Cells across the height grid (it covers the same square as the picture). */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Map")
	int32 HeightGridCells = 0;

	/** Highest ground (world Z, cm) in each grid cell, row-major, row 0 north (min Y). */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Map")
	TArray<float> HeightGridMaxZ;

	/** World X / Y (cm) to picture position, 0..1 across and down. */
	FVector2D WorldToUV(const FVector2D& WorldXY) const;

	FVector2D UVToWorld(const FVector2D& UV) const;

	/** Highest ground (world Z, cm) of the grid cell under WorldXY (clamped to the map), or NAN without a grid. */
	double HighestGroundNear(const FVector2D& WorldXY) const;
};
