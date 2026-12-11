#include "WildernessBuildLibrary.h"

#include "ActorFactories/ActorFactory.h"
#include "Builders/CubeBuilder.h"
#include "Engine/BlockingVolume.h"
#include "PhysicsEngine/BodySetup.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "CompGeom/PolygonTriangulation.h"
#include "Components/HierarchicalInstancedStaticMeshComponent.h"
#include "Components/InstancedSkinnedMeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Editor.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "GerstnerWaterWaves.h"
#include "IndexTypes.h"
#include "Landscape.h"
#include "LandscapeEdit.h"
#include "LandscapeEditLayer.h"
#include "LandscapeEditTypes.h"
#include "LandscapeInfo.h"
#include "LandscapeProxy.h"
#include "LandscapeSubsystem.h"
#include "MaterialEditingLibrary.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "StaticMeshAttributes.h"
#include "WaterBodyComponent.h"
#include "WaterBodyLakeActor.h"
#include "WaterSplineComponent.h"
#include "WildernessEdgeCover.h"
#include "WildernessLake.h"
#include "WorldPartition/WorldPartition.h"
#include "WorldPartition/HLOD/HLODLayer.h"
#include "WorldPartition/RuntimeHashSet/RuntimePartition.h"
#include "WorldPartition/RuntimeHashSet/WorldPartitionRuntimeHashSet.h"

DEFINE_LOG_CATEGORY_STATIC(LogWildernessBuild, Log, All);

namespace
{
	UWorld* EditorWorld()
	{
		return GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
	}

	/** Path relative to the project folder (unchanged if it is relative already or elsewhere). */
	FString ProjectRelative(const FString& Path)
	{
		if (FPaths::IsRelative(Path))
		{
			return Path;
		}
		FString Relative = Path;
		const FString Project = FPaths::ConvertRelativePathToFull(FPaths::ProjectDir());
		return FPaths::MakePathRelativeTo(Relative, *Project) ? Relative : Path;
	}
}

bool UWildernessBuildLibrary::MakeLandscapeReimportPathRelative(ALandscape* Landscape)
{
	if (!Landscape)
	{
		return false;
	}
	const FString Relative = ProjectRelative(Landscape->ReimportHeightmapFilePath);
	if (Relative != Landscape->ReimportHeightmapFilePath)
	{
		Landscape->Modify();
		Landscape->ReimportHeightmapFilePath = Relative;
		UE_LOG(LogWildernessBuild, Display, TEXT("Landscape re-import path: %s"), *Relative);
	}
	return true;
}

ALandscape* UWildernessBuildLibrary::ImportLandscapeR16(const FString& HeightmapPath, int32 Verts,
	int32 QuadsPerSection, int32 SectionsPerComponent, FVector Location, FVector Scale,
	UMaterialInterface* Material, int32 GridSizeInComponents)
{
	UWorld* World = EditorWorld();
	if (!World)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("No editor world"));
		return nullptr;
	}

	const int32 QuadsPerComponent = QuadsPerSection * SectionsPerComponent;
	if (Verts < 2 || (Verts - 1) % QuadsPerComponent != 0)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("Verts %d is not a whole number of %d-quad components plus one"),
			Verts, QuadsPerComponent);
		return nullptr;
	}

	TArray<uint8> Bytes;
	if (!FFileHelper::LoadFileToArray(Bytes, *HeightmapPath))
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("Cannot read %s"), *HeightmapPath);
		return nullptr;
	}
	const int64 Expected = int64(Verts) * Verts * sizeof(uint16);
	if (Bytes.Num() != Expected)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("%s is %d bytes, expected %lld"), *HeightmapPath, Bytes.Num(), Expected);
		return nullptr;
	}

	TArray<uint16> Heights;
	Heights.SetNumUninitialized(Verts * Verts);
	FMemory::Memcpy(Heights.GetData(), Bytes.GetData(), Bytes.Num());

	// The empty GUID keys the base edit layer, as the editor's New Landscape tool does.
	TMap<FGuid, TArray<uint16>> HeightData;
	HeightData.Add(FGuid(), Heights);
	TMap<FGuid, TArray<FLandscapeImportLayerInfo>> LayerData;
	LayerData.Add(FGuid(), TArray<FLandscapeImportLayerInfo>());

	ALandscape* Landscape = World->SpawnActor<ALandscape>(Location, FRotator::ZeroRotator);
	if (!Landscape)
	{
		return nullptr;
	}
	Landscape->SetActorRelativeScale3D(Scale);
	if (Material)
	{
		Landscape->LandscapeMaterial = Material;
	}

	Landscape->Import(FGuid::NewGuid(), 0, 0, Verts - 1, Verts - 1, SectionsPerComponent, QuadsPerSection,
		HeightData, *ProjectRelative(HeightmapPath), LayerData, ELandscapeImportAlphamapType::Additive,
		TArrayView<const FLandscapeLayer>());

	ULandscapeInfo* Info = Landscape->GetLandscapeInfo();
	if (!Info)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("Import produced no landscape info"));
		return Landscape;
	}
	Info->UpdateLayerInfoMap(Landscape);

	// Write the heights into the base edit layer explicitly: the final heightmap is a
	// GPU merge of the edit layers, so whatever the layer holds is what survives.
	if (const ULandscapeEditLayerBase* BaseLayer = Landscape->GetEditLayerConst(0))
	{
		FLandscapeEditDataInterface Edit(Info, BaseLayer->GetGuid());
		Edit.SetHeightData(0, 0, Verts - 1, Verts - 1, Heights.GetData(), 0, true);
		Edit.Flush();
	}
	else
	{
		UE_LOG(LogWildernessBuild, Warning, TEXT("Landscape has no edit layer; relying on Import's data"));
	}
	Landscape->ForceUpdateLayersContent();

	if (World->GetWorldPartition() && GridSizeInComponents > 0)
	{
		if (ULandscapeSubsystem* Subsystem = World->GetSubsystem<ULandscapeSubsystem>())
		{
			Subsystem->ChangeGridSize(Info, GridSizeInComponents);
		}
		Landscape->ForceUpdateLayersContent();
	}

	UE_LOG(LogWildernessBuild, Display, TEXT("Imported %dx%d landscape from %s"), Verts, Verts, *HeightmapPath);
	return Landscape;
}

int32 UWildernessBuildLibrary::SetLandscapeNanite(ALandscape* Landscape, bool bEnable, int32 LODIndex, float SkirtDepth)
{
	UWorld* World = Landscape ? Landscape->GetWorld() : nullptr;
	ULandscapeInfo* Info = Landscape ? Landscape->GetLandscapeInfo() : nullptr;
	ULandscapeSubsystem* Subsystem = World ? World->GetSubsystem<ULandscapeSubsystem>() : nullptr;
	// Both are protected: set them by reflection, as the details panel does.
	FBoolProperty* EnableProperty = FindFProperty<FBoolProperty>(ALandscapeProxy::StaticClass(), TEXT("bEnableNanite"));
	FIntProperty* LODProperty = FindFProperty<FIntProperty>(ALandscapeProxy::StaticClass(), TEXT("NaniteLODIndex"));
	if (!Info || !Subsystem || !EnableProperty || !LODProperty)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("SetLandscapeNanite: no landscape info or subsystem, or the Nanite properties are missing"));
		return -1;
	}

	// The proxies inherit these from the landscape; set them on each too, so every proxy
	// package is dirtied and saved with the new value.
	int32 NumProxies = 0;
	Info->ForEachLandscapeProxy([&](ALandscapeProxy* Proxy)
	{
		Proxy->Modify();
		EnableProperty->SetPropertyValue_InContainer(Proxy, bEnable);
		LODProperty->SetPropertyValue_InContainer(Proxy, LODIndex);
		FPropertyChangedEvent EnableEvent(EnableProperty);
		Proxy->PostEditChangeProperty(EnableEvent);
		FPropertyChangedEvent LODEvent(LODProperty);
		Proxy->PostEditChangeProperty(LODEvent);
		++NumProxies;
		return true;
	});

	if (!bEnable)
	{
		UE_LOG(LogWildernessBuild, Display, TEXT("Nanite off on %d landscape proxies"), NumProxies);
		return 0;
	}

	Landscape->EnableNaniteSkirts(SkirtDepth > 0.f, FMath::Max(SkirtDepth, 0.f), /*bInShouldDirtyPackage=*/true);

	TArray<ALandscapeProxy*> Roots = {Landscape};
	// Builds only the proxies whose Nanite mesh is missing or out of date.
	Subsystem->BuildNanite(UE::Landscape::EBuildFlags::WriteFinalLog, Roots);

	int32 NumUpToDate = 0;
	Info->ForEachLandscapeProxy([&](ALandscapeProxy* Proxy)
	{
		// A proxy with no landscape components (the parent ALandscape of a streamed map) has
		// nothing to build.
		const bool bUpToDate = Proxy->LandscapeComponents.Num() == 0
			|| (Proxy->HasNaniteComponents() && Proxy->IsNaniteMeshUpToDate());
		NumUpToDate += bUpToDate ? 1 : 0;
		if (!bUpToDate)
		{
			UE_LOG(LogWildernessBuild, Warning, TEXT("SetLandscapeNanite: %s (%s) has %s"), *Proxy->GetActorNameOrLabel(),
				*Proxy->GetClass()->GetName(), Proxy->HasNaniteComponents() ? TEXT("an out-of-date Nanite mesh") : TEXT("no Nanite mesh"));
		}
		return true;
	});
	UE_LOG(LogWildernessBuild, Display, TEXT("Nanite on (LOD %d, skirt depth %.2f): %d of %d landscape proxies have an up-to-date Nanite mesh"),
		LODIndex, SkirtDepth, NumUpToDate, NumProxies);
	if (NumUpToDate < NumProxies)
	{
		// A proxy without a Nanite mesh renders as the old landscape: no relief, different LOD.
		UE_LOG(LogWildernessBuild, Error, TEXT("SetLandscapeNanite: %d landscape proxies have no up-to-date Nanite mesh"),
			NumProxies - NumUpToDate);
		return -1;
	}
	return NumUpToDate;
}

bool UWildernessBuildLibrary::ConnectMaterialDisplacement(UMaterialExpression* FromExpression, const FString& FromOutputName)
{
	return FromExpression && UMaterialEditingLibrary::ConnectMaterialProperty(FromExpression, FromOutputName, MP_Displacement);
}

bool UWildernessBuildLibrary::SetWorldStreamingEnabled(bool bEnabled)
{
	UWorld* World = EditorWorld();
	UWorldPartition* WorldPartition = World ? World->GetWorldPartition() : nullptr;
	if (!WorldPartition)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("Current world has no World Partition"));
		return false;
	}
	WorldPartition->Modify();
	WorldPartition->SetEnableStreaming(bEnabled);
	World->GetWorldSettings()->MarkPackageDirty();
	UE_LOG(LogWildernessBuild, Display, TEXT("World Partition streaming %s"), bEnabled ? TEXT("enabled") : TEXT("disabled"));
	return true;
}

namespace
{
	/** Set a reflected uint32 property (one C++ code here cannot reach directly). */
	bool SetUInt32Property(UObject* Object, FName Name, uint32 Value)
	{
		FUInt32Property* Property = FindFProperty<FUInt32Property>(Object->GetClass(), Name);
		if (!Property)
		{
			UE_LOG(LogWildernessBuild, Error, TEXT("%s has no uint32 property %s"), *Object->GetClass()->GetName(), *Name.ToString());
			return false;
		}
		Property->SetPropertyValue_InContainer(Object, Value);
		return true;
	}
}

bool UWildernessBuildLibrary::SetStreamingGrid(int32 CellSize, int32 LoadingRange, const TArray<UHLODLayer*>& HLODLayers,
	const TArray<int32>& HLODCellSizes, const TArray<int32>& HLODLoadingRanges)
{
	UWorld* World = EditorWorld();
	UWorldPartition* WorldPartition = World ? World->GetWorldPartition() : nullptr;
	UWorldPartitionRuntimeHashSet* Hash = WorldPartition ? Cast<UWorldPartitionRuntimeHashSet>(WorldPartition->RuntimeHash) : nullptr;
	if (!Hash || HLODLayers.Num() != HLODCellSizes.Num() || HLODLayers.Num() != HLODLoadingRanges.Num())
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("SetStreamingGrid: no runtime hash set, or the HLOD arrays differ in length"));
		return false;
	}
	// RuntimePartitions is private to the hash; the editor's details panel edits it by reflection too.
	FArrayProperty* PartitionsProperty = FindFProperty<FArrayProperty>(Hash->GetClass(), TEXT("RuntimePartitions"));
	TArray<FRuntimePartitionDesc>* Partitions = PartitionsProperty ? PartitionsProperty->ContainerPtrToValuePtr<TArray<FRuntimePartitionDesc>>(Hash) : nullptr;
	if (!Partitions || Partitions->Num() != 1 || !(*Partitions)[0].MainLayer)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("SetStreamingGrid: expected one runtime partition with a main layer"));
		return false;
	}
	Hash->Modify();
	FRuntimePartitionDesc& Main = (*Partitions)[0];
	Main.MainLayer->Modify();
	if (!SetUInt32Property(Main.MainLayer, TEXT("CellSize"), CellSize))
	{
		return false;
	}
	Main.MainLayer->LoadingRange = LoadingRange;
	Main.HLODSetups.Reset();
	for (int32 Index = 0; Index < HLODLayers.Num(); ++Index)
	{
		FRuntimePartitionHLODSetup& Setup = Main.HLODSetups.AddDefaulted_GetRef();
		Setup.Name = *FString::Printf(TEXT("HLOD%d"), Index);
		Setup.HLODLayers = {HLODLayers[Index]};
		Setup.bIsSpatiallyLoaded = true;
		Setup.PartitionLayer = Main.MainLayer->CreateHLODRuntimePartition(Index);
		if (!Setup.PartitionLayer || !SetUInt32Property(Setup.PartitionLayer, TEXT("CellSize"), HLODCellSizes[Index]))
		{
			return false;
		}
		// HLOD actors are given the grid "<main partition>:<HLOD partition name>", and the grid is
		// valid only if that name is the setup's (the copy starts with the main partition's name).
		Setup.PartitionLayer->Name = Setup.Name;
		Setup.PartitionLayer->LoadingRange = HLODLoadingRanges[Index];
	}
	Hash->MarkPackageDirty();
	UE_LOG(LogWildernessBuild, Display, TEXT("Streaming grid: %d cm cells loaded within %d cm, %d HLOD level(s)"), CellSize, LoadingRange, HLODLayers.Num());
	return true;
}

bool UWildernessBuildLibrary::SetActorSpatiallyLoaded(AActor* Actor, bool bSpatiallyLoaded)
{
	if (!Actor)
	{
		return false;
	}
	if (Actor->GetIsSpatiallyLoaded() != bSpatiallyLoaded)
	{
		if (!Actor->CanChangeIsSpatiallyLoadedFlag())
		{
			UE_LOG(LogWildernessBuild, Error, TEXT("%s can't change whether it is spatially loaded"), *Actor->GetActorLabel());
			return false;
		}
		Actor->Modify();
		Actor->SetIsSpatiallyLoaded(bSpatiallyLoaded);
	}
	return true;
}

double UWildernessBuildLibrary::SampleLandscapeHeight(ALandscape* Landscape, double X, double Y)
{
	ULandscapeInfo* Info = Landscape ? Landscape->GetLandscapeInfo() : nullptr;
	double Result = -1.0e9;
	if (!Info)
	{
		return Result;
	}
	const FVector Probe(X, Y, 0.0);
	Info->ForEachLandscapeProxy([&](ALandscapeProxy* Proxy)
	{
		if (const TOptional<float> H = Proxy->GetHeightAtLocation(Probe))
		{
			Result = H.GetValue();
			return false;
		}
		return true;
	});
	return Result;
}

AWildernessLake* UWildernessBuildLibrary::CreateLakeSurface(const FString& Label, const TArray<FVector2D>& OutlineXY,
	double SurfaceZ, UMaterialInterface* Material, const FString& PackageDir)
{
	UWorld* World = EditorWorld();
	if (!World)
	{
		return nullptr;
	}

	// Drop repeated points, including a closing point equal to the first: a zero-length
	// edge breaks ear clipping.
	TArray<FVector2D> Outline;
	for (const FVector2D& P : OutlineXY)
	{
		if (Outline.Num() == 0 || !P.Equals(Outline.Last(), 1.0))
		{
			Outline.Add(P);
		}
	}
	while (Outline.Num() > 1 && Outline.Last().Equals(Outline[0], 1.0))
	{
		Outline.Pop();
	}
	if (Outline.Num() < 3)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("%s: outline has fewer than 3 distinct points"), *Label);
		return nullptr;
	}

	// Mesh vertices are relative to the actor, which sits at the outline's bounds centre
	// on the water surface.
	const FBox2D Bounds(Outline);
	const FVector2D Origin = Bounds.GetCenter();
	TArray<FVector2d> Local;
	Local.Reserve(Outline.Num());
	for (const FVector2D& P : Outline)
	{
		Local.Add(FVector2d(P - Origin));
	}

	TArray<UE::Geometry::FIndex3i> Triangles;
	PolygonTriangulation::TriangulateSimplePolygon<double>(Local, Triangles, false);
	if (Triangles.Num() == 0)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("%s: could not triangulate its %d-point outline"), *Label, Outline.Num());
		return nullptr;
	}
	if (Triangles.Num() != Outline.Num() - 2)
	{
		UE_LOG(LogWildernessBuild, Warning, TEXT("%s: %d triangles for %d points (expected %d)"),
			*Label, Triangles.Num(), Outline.Num(), Outline.Num() - 2);
	}

	FMeshDescription Mesh;
	FStaticMeshAttributes Attributes(Mesh);
	Attributes.Register();
	TVertexAttributesRef<FVector3f> Positions = Attributes.GetVertexPositions();
	TVertexInstanceAttributesRef<FVector3f> Normals = Attributes.GetVertexInstanceNormals();
	TVertexInstanceAttributesRef<FVector3f> Tangents = Attributes.GetVertexInstanceTangents();
	TVertexInstanceAttributesRef<float> BinormalSigns = Attributes.GetVertexInstanceBinormalSigns();
	TVertexInstanceAttributesRef<FVector2f> UVs = Attributes.GetVertexInstanceUVs();

	const FPolygonGroupID Group = Mesh.CreatePolygonGroup();
	Attributes.GetPolygonGroupMaterialSlotNames()[Group] = TEXT("Water");

	TArray<FVertexID> Vertices;
	Vertices.Reserve(Local.Num());
	for (const FVector2d& P : Local)
	{
		const FVertexID V = Mesh.CreateVertex();
		Positions[V] = FVector3f(float(P.X), float(P.Y), 0.f);
		Vertices.Add(V);
	}
	for (const UE::Geometry::FIndex3i& T : Triangles)
	{
		int32 Index[3] = { T.A, T.B, T.C };
		// Face up: Unreal's face normal is (P2 - P0) x (P1 - P0).
		const FVector2d E1 = Local[Index[1]] - Local[Index[0]];
		const FVector2d E2 = Local[Index[2]] - Local[Index[0]];
		if (E1.X * E2.Y - E1.Y * E2.X > 0.0)
		{
			Swap(Index[1], Index[2]);
		}
		TArray<FVertexInstanceID, TFixedAllocator<3>> Corners;
		for (const int32 I : Index)
		{
			const FVertexInstanceID VI = Mesh.CreateVertexInstance(Vertices[I]);
			Normals[VI] = FVector3f::UnitZ();
			Tangents[VI] = FVector3f::UnitX();
			BinormalSigns[VI] = 1.f;
			// 1 UV unit per 10 m of world, for any material that wants a texture.
			UVs[VI] = FVector2f(float(Local[I].X / 1000.0), float(Local[I].Y / 1000.0));
			Corners.Add(VI);
		}
		Mesh.CreateTriangle(Group, Corners);
	}

	const FString AssetName = FString::Printf(TEXT("SM_%s"), *Label);
	const FString PackageName = FString::Printf(TEXT("%s/%s"), *PackageDir, *AssetName);
	UPackage* Package = CreatePackage(*PackageName);
	Package->FullyLoad();
	if (FindObject<UStaticMesh>(Package, *AssetName))
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("%s already exists; delete it before rebuilding the lake"), *PackageName);
		return nullptr;
	}
	UStaticMesh* StaticMesh = NewObject<UStaticMesh>(Package, *AssetName, RF_Public | RF_Standalone);
	StaticMesh->GetStaticMaterials().Add(FStaticMaterial(Material, TEXT("Water"), TEXT("Water")));
	FStaticMeshSourceModel& Source = StaticMesh->AddSourceModel();
	Source.BuildSettings.bRecomputeNormals = false;
	Source.BuildSettings.bRecomputeTangents = false;
	Source.BuildSettings.bGenerateLightmapUVs = false;
	Source.BuildSettings.bBuildReversedIndexBuffer = false;
	// A distance field of a 10 km sheet is useless and expensive; water shouldn't occlude.
	Source.BuildSettings.DistanceFieldResolutionScale = 0.f;
	StaticMesh->bGenerateMeshDistanceField = false;
	StaticMesh->CreateMeshDescription(0, MoveTemp(Mesh));
	StaticMesh->CommitMeshDescription(0);
	StaticMesh->Build(true);
	StaticMesh->PostEditChange();
	StaticMesh->MarkPackageDirty();
	FAssetRegistryModule::AssetCreated(StaticMesh);

	AWildernessLake* Lake = World->SpawnActor<AWildernessLake>(FVector(Origin, SurfaceZ), FRotator::ZeroRotator);
	if (!Lake)
	{
		return nullptr;
	}
	Lake->SetActorLabel(Label);
	Lake->GetSurface()->SetStaticMesh(StaticMesh);
	Lake->GetSurface()->bAffectDistanceFieldLighting = false;
	Lake->SetShape(Outline, SurfaceZ);
	Lake->MarkPackageDirty();

	UE_LOG(LogWildernessBuild, Display, TEXT("Lake %s: %d shoreline points, %d triangles, %.2f km wide, surface %.1f m"),
		*Label, Outline.Num(), Triangles.Num(), Bounds.GetSize().GetMax() / 100000.0, SurfaceZ / 100.0);
	return Lake;
}

AWaterBodyLake* UWildernessBuildLibrary::CreateWaterBodyLake(const FString& Label, const TArray<FVector2D>& OutlineXY,
	double SurfaceZ)
{
	UWorld* World = EditorWorld();
	if (!World || OutlineXY.Num() < 3)
	{
		return nullptr;
	}

	FVector2D Centroid = FVector2D::ZeroVector;
	for (const FVector2D& P : OutlineXY)
	{
		Centroid += P;
	}
	Centroid /= OutlineXY.Num();
	const FTransform Transform(FVector(Centroid, SurfaceZ));

	// Spawn through the plugin's actor factory, as dragging a lake into the editor does: the
	// factory applies the lake defaults (water, static mesh and HLOD materials, underwater
	// post process). A plain SpawnActor leaves them empty and the lake renders WorldGridMaterial.
	UActorFactory* Factory = GEditor->FindActorFactoryForActorClass(AWaterBodyLake::StaticClass());
	AWaterBodyLake* Lake = Factory ? Cast<AWaterBodyLake>(Factory->CreateActor(nullptr, World->GetCurrentLevel(), Transform)) : nullptr;
	if (!Lake)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("%s: the water body lake factory could not spawn it"), *Label);
		return nullptr;
	}
	UWaterBodyComponent* Body = Lake->GetWaterBodyComponent();
	// The lake beds are already carved into the heightmap. The water brush that sculpts
	// landscape clamped the whole Teton terrain into a ~120 m band at save; the build
	// scripts also delete the WaterBrushManager the editor adds.
	Body->bAffectsLandscape = false;
	// Render the lake as a static mesh outside the water zone's dynamic tessellation window.
	Body->SetWaterBodyStaticMeshEnabled(true);
	Lake->SetActorLabel(Label);

	TArray<FVector> Points;
	Points.Reserve(OutlineXY.Num());
	for (const FVector2D& P : OutlineXY)
	{
		Points.Add(FVector(P, SurfaceZ));
	}
	UWaterSplineComponent* Spline = Lake->GetWaterSpline();
	Spline->SetSplinePoints(Points, ESplineCoordinateSpace::World, false);
	for (int32 i = 0; i < Points.Num(); ++i)
	{
		Spline->SetSplinePointType(i, ESplinePointType::Linear, false);
	}
	Spline->SetClosedLoop(true, false);
	Spline->UpdateSpline();
	// Resize the per-point water metadata (depth, width, velocity) to the new point count,
	// then rebuild the body's shape, collision and meshes from the spline.
	Spline->SynchronizeWaterProperties();
	// Setting points from code leaves the component's cached bounds at the default spline's
	// 70 x 95 m. The lake sizes its surface and water info meshes from those bounds, so
	// without this it renders as a small patch at the actor.
	Spline->UpdateBounds();
	Spline->K2_SynchronizeAndBroadcastDataChange();
	// The broadcast rebuilds the water info meshes but not the water body static mesh (the
	// lake's surface outside the zone's tessellation window), which would stay at the
	// default spline's size.
	Body->UpdateWaterBodyRenderData();
	Lake->MarkPackageDirty();

	// Swimming finds lakes through AWildernessLake's shoreline, so pair the plugin lake with
	// one that has no surface mesh: it draws nothing and only marks the water.
	AWildernessLake* SwimArea = World->SpawnActor<AWildernessLake>(FVector(Centroid, SurfaceZ), FRotator::ZeroRotator);
	if (!SwimArea)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("%s: could not spawn its swimming area"), *Label);
		return nullptr;
	}
	SwimArea->SetActorLabel(Label + TEXT("_SwimArea"));
	SwimArea->SetShape(OutlineXY, SurfaceZ);
	SwimArea->MarkPackageDirty();

	UE_LOG(LogWildernessBuild, Display, TEXT("Water body lake %s: %d spline points, bounds %s"),
		*Label, Spline->GetNumberOfSplinePoints(), *Lake->GetComponentsBoundingBox().ToString());
	return Lake;
}

UGerstnerWaterWaves* UWildernessBuildLibrary::SetGerstnerWaves(AWaterBody* WaterBody, UGerstnerWaterWaveGeneratorBase* Generator)
{
	if (!WaterBody || !Generator)
	{
		return nullptr;
	}
	UGerstnerWaterWaves* Waves = NewObject<UGerstnerWaterWaves>(WaterBody, NAME_None, RF_Transactional);
	Waves->GerstnerWaveGenerator = DuplicateObject(Generator, Waves);
	Waves->RecomputeWaves(/*bAllowBPScript=*/false);
	WaterBody->SetWaterWaves(Waves);
	WaterBody->MarkPackageDirty();
	UE_LOG(LogWildernessBuild, Display, TEXT("Gerstner waves on %s: %d waves, max height %.1f cm"),
		*WaterBody->GetActorLabel(), Waves->GetGerstnerWaves().Num(), Waves->GetMaxWaveHeight());
	return Waves;
}

AActor* UWildernessBuildLibrary::SpawnEmptyActor(const FString& Label, FVector Location)
{
	UWorld* World = EditorWorld();
	if (!World)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("No editor world"));
		return nullptr;
	}
	AActor* Actor = World->SpawnActor<AActor>(Location, FRotator::ZeroRotator);
	if (!Actor)
	{
		return nullptr;
	}
	USceneComponent* Root = NewObject<USceneComponent>(Actor, TEXT("Root"), RF_Transactional);
	Root->SetMobility(EComponentMobility::Static);
	Actor->SetRootComponent(Root);
	Actor->AddInstanceComponent(Root);
	Root->SetWorldLocation(Location);
	Root->RegisterComponent();
	Actor->SetActorLabel(Label);
	return Actor;
}

UPrimitiveComponent* UWildernessBuildLibrary::AddMeshInstances(AActor* Actor, UObject* Mesh,
	const TArray<FTransform>& Transforms, ALandscape* Ground, const TArray<FVector2D>& GroundAt)
{
	if (GroundAt.Num() > 0 && GroundAt.Num() != Transforms.Num())
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("AddMeshInstances: %d ground points for %d transforms"), GroundAt.Num(),
			Transforms.Num());
		return nullptr;
	}
	if (!Actor || !Mesh || !Actor->GetRootComponent())
	{
		return nullptr;
	}

	TArray<FTransform> Placed = Transforms;
	if (ULandscapeInfo* Info = Ground ? Ground->GetLandscapeInfo() : nullptr)
	{
		// One bounds test per proxy instead of a height query against every proxy.
		TArray<TPair<FBox, ALandscapeProxy*>> Proxies;
		Info->ForEachLandscapeProxy([&Proxies](ALandscapeProxy* Proxy)
		{
			Proxies.Emplace(Proxy->GetComponentsBoundingBox(), Proxy);
			return true;
		});
		int32 Missed = 0;
		for (int32 Index = 0; Index < Placed.Num(); ++Index)
		{
			FTransform& T = Placed[Index];
			FVector P = T.GetLocation();
			const FVector2D At = GroundAt.Num() > 0 ? GroundAt[Index] : FVector2D(P.X, P.Y);
			TOptional<float> H;
			for (const TPair<FBox, ALandscapeProxy*>& Proxy : Proxies)
			{
				if (At.X >= Proxy.Key.Min.X && At.X <= Proxy.Key.Max.X && At.Y >= Proxy.Key.Min.Y && At.Y <= Proxy.Key.Max.Y)
				{
					H = Proxy.Value->GetHeightAtLocation(FVector(At.X, At.Y, 0.0));
					if (H.IsSet())
					{
						break;
					}
				}
			}
			Missed += H.IsSet() ? 0 : 1;
			P.Z += H.Get(0.0f);
			T.SetLocation(P);
		}
		if (Missed > 0)
		{
			UE_LOG(LogWildernessBuild, Warning, TEXT("%d of %d instances of %s found no terrain"), Missed, Placed.Num(),
				*Mesh->GetName());
		}
	}

	// The component sits at the actor's origin, so world transforms become relative ones.
	const FTransform ToLocal = Actor->GetActorTransform().Inverse();
	for (FTransform& T : Placed)
	{
		T = T * ToLocal;
	}

	const FName Name = MakeUniqueObjectName(Actor, UPrimitiveComponent::StaticClass(), Mesh->GetFName());
	UPrimitiveComponent* Result = nullptr;
	if (UStaticMesh* StaticMesh = Cast<UStaticMesh>(Mesh))
	{
		// Always hierarchical: drawn without Nanite (a Nanite mesh with bDisallowNanite set), a plain
		// instanced static mesh ignores the per-instance min draw and end cull distances (only the HISM
		// and Nanite scene proxies apply them), and non-Nanite meshes need the hierarchy for LOD.
		UHierarchicalInstancedStaticMeshComponent* Component =
			NewObject<UHierarchicalInstancedStaticMeshComponent>(Actor, Name, RF_Transactional);
		Component->SetMobility(EComponentMobility::Static);
		Component->SetStaticMesh(StaticMesh);
		Component->AddInstances(Placed, /*bShouldReturnIndices=*/false, /*bWorldSpace=*/false, /*bUpdateNavigation=*/false);
		Result = Component;
	}
	else if (USkinnedAsset* Skinned = Cast<USkinnedAsset>(Mesh))
	{
		UInstancedSkinnedMeshComponent* Component = NewObject<UInstancedSkinnedMeshComponent>(Actor, Name, RF_Transactional);
		Component->SetMobility(EComponentMobility::Static);
		Component->SetSkinnedAssetAndUpdate(Skinned);
		// No animation is played: without a tick the game thread never updates them.
		Component->PrimaryComponentTick.bStartWithTickEnabled = false;
		TArray<int32> AnimationIndices;
		AnimationIndices.Init(0, Placed.Num());
		Component->AddInstances(Placed, AnimationIndices, /*bShouldReturnIds=*/false, /*bWorldSpace=*/false);
		Result = Component;
	}
	else
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("%s is neither a static mesh nor a skinned asset"), *Mesh->GetPathName());
		return nullptr;
	}
	Result->SetupAttachment(Actor->GetRootComponent());
	Actor->AddInstanceComponent(Result);
	return Result;
}

void UWildernessBuildLibrary::RegisterInstances(UPrimitiveComponent* Component)
{
	if (!Component)
	{
		return;
	}
	Component->RegisterComponent();
	if (UHierarchicalInstancedStaticMeshComponent* Hism = Cast<UHierarchicalInstancedStaticMeshComponent>(Component))
	{
		Hism->BuildTreeIfOutdated(/*Async=*/false, /*ForceUpdate=*/true);
	}
}

TArray<FVector> UWildernessBuildLibrary::GetInstanceLocations(UPrimitiveComponent* Component)
{
	TArray<FVector> Locations;
	if (const UInstancedStaticMeshComponent* Ism = Cast<UInstancedStaticMeshComponent>(Component))
	{
		Locations.Reserve(Ism->GetInstanceCount());
		for (int32 i = 0; i < Ism->GetInstanceCount(); ++i)
		{
			FTransform T;
			Ism->GetInstanceTransform(i, T, /*bWorldSpace=*/true);
			Locations.Add(T.GetLocation());
		}
	}
	else if (const UInstancedSkinnedMeshComponent* Iskm = Cast<UInstancedSkinnedMeshComponent>(Component))
	{
		// The instance array is protected; read it through reflection.
		const FArrayProperty* Prop = FindFProperty<FArrayProperty>(UInstancedSkinnedMeshComponent::StaticClass(), TEXT("InstanceData"));
		if (!Prop)
		{
			UE_LOG(LogWildernessBuild, Error, TEXT("GetInstanceLocations: no InstanceData on %s; can't read %s"),
				*UInstancedSkinnedMeshComponent::StaticClass()->GetName(), *Iskm->GetPathName());
		}
		else
		{
			FScriptArrayHelper Array(Prop, Prop->ContainerPtrToValuePtr<void>(Iskm));
			const FTransform ToWorld = Iskm->GetComponentTransform();
			for (int32 i = 0; i < Array.Num(); ++i)
			{
				const FSkinnedMeshInstanceData* Data = reinterpret_cast<const FSkinnedMeshInstanceData*>(Array.GetRawPtr(i));
				Locations.Add(ToWorld.TransformPosition(FVector(Data->Transform.GetLocation())));
			}
		}
	}
	return Locations;
}

UWildernessNatureCollision* UWildernessBuildLibrary::AddNatureCollision(AActor* Actor, const TArray<FWildernessColliderPair>& Pairs)
{
	if (!Actor)
	{
		return nullptr;
	}
	UWildernessNatureCollision* Component =
		NewObject<UWildernessNatureCollision>(Actor, TEXT("NatureCollision"), RF_Transactional);
	Component->Pairs = Pairs;
	Actor->AddInstanceComponent(Component);
	Component->RegisterComponent();
	return Component;
}

UStaticMesh* UWildernessBuildLibrary::BuildDistantTerrainMesh(const FString& MeshFile, const FString& PackageName,
	UMaterialInterface* Material)
{
	TArray64<uint8> Data;
	if (!FFileHelper::LoadFileToArray(Data, *MeshFile))
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("Could not read %s"), *MeshFile);
		return nullptr;
	}
	// WDM2: magic, vertex count, triangle count; per vertex position (3 floats, cm), normal (3 floats),
	// 8 bytes (grass, dirt, rock, snow weights, forest share, lake share, grass cover, sage cover; 0-255); then
	// triangles (3 uint32). See Tools/distant_mesh.py.
	constexpr int64 HeaderSize = 12;
	constexpr int64 VertexSize = 12 + 12 + 8;
	if (Data.Num() < HeaderSize || FMemory::Memcmp(Data.GetData(), "WDM2", 4) != 0)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("%s is not a distant mesh file (WDM2)"), *MeshFile);
		return nullptr;
	}
	uint32 NumVerts = 0, NumTris = 0;
	FMemory::Memcpy(&NumVerts, Data.GetData() + 4, 4);
	FMemory::Memcpy(&NumTris, Data.GetData() + 8, 4);
	if (Data.Num() != HeaderSize + int64(NumVerts) * VertexSize + int64(NumTris) * 12 || NumVerts < 3 || NumTris < 1)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("%s: %u vertices and %u triangles do not match its %lld bytes"),
			*MeshFile, NumVerts, NumTris, Data.Num());
		return nullptr;
	}
	const uint8* VertexData = Data.GetData() + HeaderSize;
	const uint8* TriData = VertexData + int64(NumVerts) * VertexSize;

	FMeshDescription Mesh;
	FStaticMeshAttributes Attributes(Mesh);
	Attributes.Register();
	TVertexAttributesRef<FVector3f> Positions = Attributes.GetVertexPositions();
	TVertexInstanceAttributesRef<FVector3f> Normals = Attributes.GetVertexInstanceNormals();
	TVertexInstanceAttributesRef<FVector3f> Tangents = Attributes.GetVertexInstanceTangents();
	TVertexInstanceAttributesRef<float> BinormalSigns = Attributes.GetVertexInstanceBinormalSigns();
	TVertexInstanceAttributesRef<FVector2f> UVs = Attributes.GetVertexInstanceUVs();
	UVs.SetNumChannels(4);
	Mesh.ReserveNewVertices(NumVerts);
	Mesh.ReserveNewVertexInstances(NumVerts);
	Mesh.ReserveNewTriangles(NumTris);
	Mesh.ReserveNewEdges(int32(NumTris) * 3 / 2 + NumVerts);
	const FPolygonGroupID Group = Mesh.CreatePolygonGroup();
	Attributes.GetPolygonGroupMaterialSlotNames()[Group] = TEXT("Terrain");

	// One vertex instance per vertex: every triangle at a vertex shares its normal and UVs.
	TArray<FVertexInstanceID> Instances;
	Instances.SetNumUninitialized(NumVerts);
	for (uint32 i = 0; i < NumVerts; ++i)
	{
		const uint8* V = VertexData + int64(i) * VertexSize;
		float P[3], N[3];
		FMemory::Memcpy(P, V, 12);
		FMemory::Memcpy(N, V + 12, 12);
		const uint8* G = V + 24;
		const FVertexID Vertex = Mesh.CreateVertex();
		Positions[Vertex] = FVector3f(P[0], P[1], P[2]);
		const FVertexInstanceID Instance = Mesh.CreateVertexInstance(Vertex);
		const FVector3f Normal = FVector3f(N[0], N[1], N[2]).GetSafeNormal(UE_SMALL_NUMBER, FVector3f::UnitZ());
		Normals[Instance] = Normal;
		// Any tangent across the normal; the material uses no normal map.
		Tangents[Instance] = (FVector3f::UnitX() - Normal * Normal.X).GetSafeNormal(UE_SMALL_NUMBER, FVector3f::UnitY());
		BinormalSigns[Instance] = 1.f;
		// What the ground is made of goes in UV channels, not vertex colours: those are stored as sRGB
		// bytes, which the material would read back unconverted. Nanite keeps only 4 UV channels.
		// UV 0: grass and sagebrush cover (WILD-24); UV 1: lake share, forest share; UV 2: grass, dirt;
		// UV 3: rock, snow.
		UVs.Set(Instance, 0, FVector2f(G[6] / 255.f, G[7] / 255.f));
		UVs.Set(Instance, 1, FVector2f(G[5] / 255.f, G[4] / 255.f));
		UVs.Set(Instance, 2, FVector2f(G[0] / 255.f, G[1] / 255.f));
		UVs.Set(Instance, 3, FVector2f(G[2] / 255.f, G[3] / 255.f));
		Instances[i] = Instance;
	}
	for (uint32 t = 0; t < NumTris; ++t)
	{
		uint32 Idx[3];
		FMemory::Memcpy(Idx, TriData + int64(t) * 12, 12);
		if (Idx[0] >= NumVerts || Idx[1] >= NumVerts || Idx[2] >= NumVerts)
		{
			UE_LOG(LogWildernessBuild, Error, TEXT("%s: triangle %u uses a vertex past %u"), *MeshFile, t, NumVerts);
			return nullptr;
		}
		Mesh.CreateTriangle(Group, { Instances[Idx[0]], Instances[Idx[1]], Instances[Idx[2]] });
	}

	const FString AssetName = FPackageName::GetLongPackageAssetName(PackageName);
	UPackage* Package = CreatePackage(*PackageName);
	Package->FullyLoad();
	UStaticMesh* StaticMesh = FindObject<UStaticMesh>(Package, *AssetName);
	const bool bNew = StaticMesh == nullptr;
	if (bNew)
	{
		StaticMesh = NewObject<UStaticMesh>(Package, *AssetName, RF_Public | RF_Standalone | RF_Transactional);
	}
	StaticMesh->Modify();
	StaticMesh->GetStaticMaterials().Reset();
	StaticMesh->GetStaticMaterials().Add(FStaticMaterial(Material, TEXT("Terrain"), TEXT("Terrain")));
	StaticMesh->SetNumSourceModels(1);
	FStaticMeshSourceModel& Source = StaticMesh->GetSourceModel(0);
	Source.BuildSettings.bRecomputeNormals = false;
	Source.BuildSettings.bRecomputeTangents = false;
	Source.BuildSettings.bGenerateLightmapUVs = false;
	Source.BuildSettings.bBuildReversedIndexBuffer = false;
	Source.BuildSettings.bRemoveDegenerates = false;
	// Distances up to 100 km: keep the UVs (lake share) and positions exact enough.
	Source.BuildSettings.bUseFullPrecisionUVs = true;
	Source.BuildSettings.DistanceFieldResolutionScale = 0.f;
	StaticMesh->bGenerateMeshDistanceField = false;
	FMeshNaniteSettings Nanite = StaticMesh->GetNaniteSettings();
	Nanite.bEnabled = true;
	// 1 cm position steps (2^-0 cm): the rim must meet the landscape's edge to the centimetre.
	Nanite.PositionPrecision = 0;
	StaticMesh->SetNaniteSettings(Nanite);
	StaticMesh->CreateMeshDescription(0, MoveTemp(Mesh));
	StaticMesh->CommitMeshDescription(0);
	// No collision at all: simple-as-complex with no simple shapes cooks no triangle mesh.
	StaticMesh->CreateBodySetup();
	if (UBodySetup* Body = StaticMesh->GetBodySetup())
	{
		Body->RemoveSimpleCollision();
		Body->CollisionTraceFlag = CTF_UseSimpleAsComplex;
	}
	StaticMesh->Build(false);
	StaticMesh->PostEditChange();
	StaticMesh->MarkPackageDirty();
	if (bNew)
	{
		FAssetRegistryModule::AssetCreated(StaticMesh);
	}
	const FBox Bounds = StaticMesh->GetBoundingBox();
	UE_LOG(LogWildernessBuild, Display, TEXT("Distant terrain %s: %u vertices, %u triangles, bounds %s (%s)"),
		*PackageName, NumVerts, NumTris, *Bounds.ToString(), bNew ? TEXT("new") : TEXT("rebuilt"));
	return StaticMesh;
}

UWildernessEdgeCoverData* UWildernessBuildLibrary::BuildEdgeCoverData(const FString& File, const FString& PackageName)
{
	TArray64<uint8> Bytes;
	if (!FFileHelper::LoadFileToArray(Bytes, *File))
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("Could not read %s"), *File);
		return nullptr;
	}
	// WEC1: magic, half width, band width, step (cm, float32), strip count (uint32); per strip origin x, y
	// (cm, float32), nx, ny (uint32), heights (ny * nx float32, cm), cover (ny * nx * 3 bytes).
	int64 Off = 0;
	auto Read = [&Bytes, &Off](void* Out, int64 Size)
	{
		if (Off + Size > Bytes.Num())
		{
			return false;
		}
		FMemory::Memcpy(Out, Bytes.GetData() + Off, Size);
		Off += Size;
		return true;
	};
	char Magic[4];
	float Half = 0.f, Width = 0.f, Step = 0.f;
	uint32 Count = 0;
	if (!Read(Magic, 4) || FMemory::Memcmp(Magic, "WEC1", 4) != 0 || !Read(&Half, 4) || !Read(&Width, 4)
		|| !Read(&Step, 4) || !Read(&Count, 4) || Count != 4)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("%s is not an edge cover file (WEC1, 4 strips)"), *File);
		return nullptr;
	}
	TArray<FWildernessEdgeCoverStrip> Strips;
	for (uint32 S = 0; S < Count; ++S)
	{
		FWildernessEdgeCoverStrip& Strip = Strips.AddDefaulted_GetRef();
		uint32 NX = 0, NY = 0;
		if (!Read(&Strip.Origin.X, 4) || !Read(&Strip.Origin.Y, 4) || !Read(&NX, 4) || !Read(&NY, 4)
			|| NX < 2 || NY < 2 || int64(NX) * NY > (int64(1) << 26))
		{
			UE_LOG(LogWildernessBuild, Error, TEXT("%s: bad strip %u"), *File, S);
			return nullptr;
		}
		Strip.NX = int32(NX);
		Strip.NY = int32(NY);
		Strip.Heights.SetNumUninitialized(int32(NX * NY));
		Strip.Cover.SetNumUninitialized(int32(NX * NY * 3));
		if (!Read(Strip.Heights.GetData(), int64(NX) * NY * 4) || !Read(Strip.Cover.GetData(), int64(NX) * NY * 3))
		{
			UE_LOG(LogWildernessBuild, Error, TEXT("%s: strip %u is cut short"), *File, S);
			return nullptr;
		}
	}
	if (Off != Bytes.Num())
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("%s: %lld bytes left over"), *File, Bytes.Num() - Off);
		return nullptr;
	}

	const FString AssetName = FPackageName::GetLongPackageAssetName(PackageName);
	UPackage* Package = CreatePackage(*PackageName);
	Package->FullyLoad();
	UWildernessEdgeCoverData* Asset = FindObject<UWildernessEdgeCoverData>(Package, *AssetName);
	const bool bNew = Asset == nullptr;
	if (bNew)
	{
		Asset = NewObject<UWildernessEdgeCoverData>(Package, *AssetName, RF_Public | RF_Standalone | RF_Transactional);
	}
	Asset->Modify();
	Asset->HalfWidth = Half;
	Asset->Width = Width;
	Asset->Step = Step;
	Asset->Strips = MoveTemp(Strips);
	Asset->MarkPackageDirty();
	if (bNew)
	{
		FAssetRegistryModule::AssetCreated(Asset);
	}
	UE_LOG(LogWildernessBuild, Display, TEXT("Edge cover %s: half width %.0f m, band %.0f m, step %.1f m (%s)"),
		*PackageName, Half / 100.f, Width / 100.f, Step / 100.f, bNew ? TEXT("new") : TEXT("rebuilt"));
	return Asset;
}

AActor* UWildernessBuildLibrary::SpawnBlockingBox(const FString& Label, FVector Min, FVector Max)
{
	UWorld* World = EditorWorld();
	if (!World)
	{
		UE_LOG(LogWildernessBuild, Error, TEXT("No editor world"));
		return nullptr;
	}
	const FBox Box(Min.ComponentMin(Max), Min.ComponentMax(Max));
	ABlockingVolume* Volume = World->SpawnActor<ABlockingVolume>(Box.GetCenter(), FRotator::ZeroRotator);
	if (!Volume)
	{
		return nullptr;
	}
	UCubeBuilder* Builder = NewObject<UCubeBuilder>();
	const FVector Size = Box.GetSize();
	Builder->X = Size.X;
	Builder->Y = Size.Y;
	Builder->Z = Size.Z;
	UActorFactory::CreateBrushForVolumeActor(Volume, Builder);
	Volume->SetActorLabel(Label);
	Volume->MarkPackageDirty();
	return Volume;
}

void UWildernessBuildLibrary::QuitEditorNow()
{
	UE_LOG(LogWildernessBuild, Display, TEXT("Quitting the editor without engine shutdown"));
	GLog->Flush();
	fflush(nullptr);
	FPlatformMisc::RequestExitWithStatus(/*Force=*/true, 0, TEXT("UWildernessBuildLibrary::QuitEditorNow"));
}
