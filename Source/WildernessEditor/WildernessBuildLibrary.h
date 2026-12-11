#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "WildernessNatureCollision.h"
#include "WildernessBuildLibrary.generated.h"

class ALandscape;
class AWaterBody;
class AWaterBodyLake;
class UGerstnerWaterWaveGeneratorBase;
class UGerstnerWaterWaves;
class AWildernessLake;
class UHLODLayer;
class UMaterialExpression;
class UMaterialInterface;
class UStaticMesh;
class UWildernessEdgeCoverData;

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

	/**
	 * Turn Nanite on or off for Landscape and all its streaming proxies. LODIndex is the landscape
	 * LOD the Nanite meshes are made from (0 = every vertex, 1 = every second one). Turning it on
	 * builds the Nanite meshes now. SkirtDepth > 0 gives each proxy's Nanite mesh a skirt that deep
	 * (ALandscape::EnableNaniteSkirts' units) hanging from its edges, so the cracks where two
	 * proxies' simplified meshes part do not show the sky; 0 turns the skirts off. Returns the
	 * number of proxies whose Nanite mesh is built and up to date (0 when turning it off), or -1
	 * on an error, including any proxy left without an up-to-date Nanite mesh.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static int32 SetLandscapeNanite(ALandscape* Landscape, bool bEnable, int32 LODIndex, float SkirtDepth);

	/**
	 * Store Landscape's re-import heightmap path relative to the project, as ImportLandscapeR16
	 * does: an absolute one holds this machine's home folder, and the map is committed (the repo
	 * is public). Marks the landscape modified if it changed. Returns false without a landscape.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static bool MakeLandscapeReimportPathRelative(ALandscape* Landscape);

	/**
	 * Connect output FromOutputName ("" for the first) of FromExpression to its material's
	 * Displacement input (Nanite tessellation), which Python's MaterialProperty enum leaves out.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static bool ConnectMaterialDisplacement(UMaterialExpression* FromExpression, const FString& FromOutputName);

	/** Turn World Partition streaming on or off for the current editor world. */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static bool SetWorldStreamingEnabled(bool bEnabled);

	/**
	 * Set the streaming grid of the editor world (a runtime hash set with one main partition, the
	 * World Partition default): its cells are CellSize cm wide and load within LoadingRange cm of the
	 * player. Past that, actors in HLODLayers[i] show as HLODs, streamed on a grid of HLODCellSizes[i]
	 * cm cells loaded within HLODLoadingRanges[i] cm (finest level first). Replaces any earlier HLOD
	 * setups. False if the world has no such grid or the arrays differ in length.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static bool SetStreamingGrid(int32 CellSize, int32 LoadingRange, const TArray<UHLODLayer*>& HLODLayers,
		const TArray<int32>& HLODCellSizes, const TArray<int32>& HLODLoadingRanges);

	/**
	 * Set whether Actor streams with the World Partition grid (true) or is always loaded (false).
	 * False if Actor is null or its flag can't change.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static bool SetActorSpatiallyLoaded(AActor* Actor, bool bSpatiallyLoaded);

	/** Terrain height (world cm) at X,Y, or -1e9 if no landscape component covers it. */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static double SampleLandscapeHeight(ALandscape* Landscape, double X, double Y);

	/**
	 * Create a lake: a flat water surface mesh filling the closed shoreline polygon
	 * OutlineXY (world cm) at height SurfaceZ, saved as a static mesh asset in
	 * PackageDir, and an AWildernessLake actor that shows it.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static AWildernessLake* CreateLakeSurface(const FString& Label, const TArray<FVector2D>& OutlineXY,
		double SurfaceZ, UMaterialInterface* Material, const FString& PackageDir);

	/**
	 * Create a Water-plugin lake whose spline follows the closed shoreline OutlineXY
	 * (world cm) at height SurfaceZ. The lake never sculpts the landscape. Also spawns an
	 * AWildernessLake without a surface mesh over the same shoreline, so the lake is swimmable.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static AWaterBodyLake* CreateWaterBodyLake(const FString& Label, const TArray<FVector2D>& OutlineXY,
		double SurfaceZ);

	/**
	 * Give WaterBody its own Gerstner waves built from Generator (copied), and return them with the
	 * wave set already computed. Python can't reach a wave asset's waves, so the lakes carry their own.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static UGerstnerWaterWaves* SetGerstnerWaves(AWaterBody* WaterBody, UGerstnerWaterWaveGeneratorBase* Generator);

	/** Spawn an actor whose only component is a static scene root at Location (a nature cell). */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static AActor* SpawnEmptyActor(const FString& Label, FVector Location);

	/**
	 * Add one instanced component showing Mesh to Actor, with static mobility: a hierarchical instanced
	 * static mesh for a UStaticMesh (it, unlike a plain instanced static mesh drawn without Nanite,
	 * applies the per-instance cull distances) or an instanced skinned mesh
	 * for a skinned asset (Nanite skeletal meshes). Transforms are world space; with Ground set, each
	 * transform's Z is added to the terrain height at its XY, or at GroundAt[i] if GroundAt is not
	 * empty (one point per transform: a collider snaps to the ground under the mesh it belongs to,
	 * not under its own centre). Set the component's properties
	 * (collision, culling, shadows) before calling RegisterInstances. Null if Mesh is neither kind.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static UPrimitiveComponent* AddMeshInstances(AActor* Actor, UObject* Mesh, const TArray<FTransform>& Transforms,
		ALandscape* Ground, const TArray<FVector2D>& GroundAt);

	/** Register a component made by AddMeshInstances, after its properties are set. */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static void RegisterInstances(UPrimitiveComponent* Component);

	/**
	 * Add a UWildernessNatureCollision to a nature cell Actor holding Pairs: at BeginPlay it turns off
	 * each collider whose visual mesh is missing (a checkout without the Fab packs).
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static UWildernessNatureCollision* AddNatureCollision(AActor* Actor, const TArray<FWildernessColliderPair>& Pairs);

	/**
	 * World-space locations of every instance of an instanced static or skinned mesh component. Logs an
	 * error and returns nothing if the skinned instance data can't be read.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static TArray<FVector> GetInstanceLocations(UPrimitiveComponent* Component);

	/**
	 * Build the static mesh PackageName (e.g. /Game/Terrain/SM_DistantTerrain) from MeshFile, a WDM2 file
	 * written by Tools/distant_mesh.py: positions (world cm), normals, the material's layer weights, the forest
	 * share and the lake share (UV channels 1-3, see the code) and triangles. Nanite on, no collision, no distance field, one material
	 * slot with Material.
	 * An existing mesh of that name is rebuilt in place, so actors that show it keep it. Null on an error.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static UStaticMesh* BuildDistantTerrainMesh(const FString& MeshFile, const FString& PackageName,
		UMaterialInterface* Material);

	/**
	 * Build the data asset PackageName (e.g. /Game/Terrain/DA_EdgeCover) that UWildernessEdgeCover grows the
	 * grass past the map's edge from, from File, a WEC1 file written by Tools/distant_mesh.py (see
	 * write_edge_cover there). An existing asset of that name is refilled in place. Null on an error.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static UWildernessEdgeCoverData* BuildEdgeCoverData(const FString& File, const FString& PackageName);

	/**
	 * Spawn a blocking volume (an invisible wall: blocks pawns, not the camera's visibility traces) whose box
	 * runs from Min to Max (world cm).
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static AActor* SpawnBlockingBox(const FString& Label, FVector Min, FVector Max);

	/**
	 * End a scripted editor run now, with exit code 0: flush the log, then exit without the
	 * engine's shutdown. On the Mac that shutdown crashes in the Slate / ICU teardown, which
	 * pops a crash dialog and uploads a crash report after every build. Call after saving.
	 */
	UFUNCTION(BlueprintCallable, Category = "Wilderness|Build")
	static void QuitEditorNow();
};
