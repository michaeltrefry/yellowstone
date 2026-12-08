#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "WildernessBuildLibrary.generated.h"

class ALandscape;
class AWaterBodyLake;
class AWaterZone;
class UMaterialInterface;

/**
 * Editor-only world-building operations the Python build scripts call
 * (exposed as unreal.WildernessBuildLibrary).
 */
UCLASS()
class UWildernessBuildLibrary : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()

public:
	/**
	 * Create a landscape in the current editor world from a square
	 * little-endian uint16 .r16 heightmap (row 0 = -Y edge).
	 * In a World Partition world the landscape is split into streaming
	 * proxies of GridSizeInComponents x GridSizeInComponents components.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static ALandscape* ImportLandscapeR16(const FString& HeightmapPath, int32 Verts, int32 QuadsPerSection,
		int32 SectionsPerComponent, FVector Location, FVector Scale, UMaterialInterface* Material,
		int32 GridSizeInComponents);

	/** Turn World Partition streaming on or off for the current editor world. */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static bool SetWorldStreamingEnabled(bool bEnabled);

	/** Terrain height (world cm) at X,Y, or -1e9 if no landscape component covers it. */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static double SampleLandscapeHeight(ALandscape* Landscape, double X, double Y);

	/** Spawn the water zone that renders every water body inside Extent (cm, full width). */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static AWaterZone* CreateWaterZone(FVector Center, FVector2D Extent);

	/** Spawn a lake whose shoreline is the closed polygon OutlineXY (world cm) at SurfaceZ. */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static AWaterBodyLake* CreateLake(const FString& Label, const TArray<FVector2D>& OutlineXY, double SurfaceZ);
};
