#include "WildernessBuildLibrary.h"

#include "Editor.h"
#include "Engine/World.h"
#include "Landscape.h"
#include "LandscapeEdit.h"
#include "LandscapeEditLayer.h"
#include "LandscapeInfo.h"
#include "LandscapeProxy.h"
#include "LandscapeSubsystem.h"
#include "Misc/FileHelper.h"
#include "WaterBodyComponent.h"
#include "WaterBodyLakeActor.h"
#include "WaterSplineComponent.h"
#include "WaterZoneActor.h"
#include "WorldPartition/WorldPartition.h"

DEFINE_LOG_CATEGORY_STATIC(LogWildernessBuild, Log, All);

namespace
{
	UWorld* EditorWorld()
	{
		return GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
	}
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
		HeightData, *HeightmapPath, LayerData, ELandscapeImportAlphamapType::Additive,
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

AWaterZone* UWildernessBuildLibrary::CreateWaterZone(FVector Center, FVector2D Extent)
{
	UWorld* World = EditorWorld();
	if (!World)
	{
		return nullptr;
	}
	AWaterZone* Zone = World->SpawnActor<AWaterZone>(Center, FRotator::ZeroRotator);
	if (Zone)
	{
		Zone->SetZoneExtent(Extent);
		Zone->SetActorLabel(TEXT("WaterZone"));
	}
	return Zone;
}

AWaterBodyLake* UWildernessBuildLibrary::CreateLake(const FString& Label, const TArray<FVector2D>& OutlineXY,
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

	AWaterBodyLake* Lake = World->SpawnActor<AWaterBodyLake>(FVector(Centroid, SurfaceZ), FRotator::ZeroRotator);
	if (!Lake)
	{
		return nullptr;
	}
	Lake->SetActorLabel(Label);

	UWaterBodyComponent* Body = Lake->GetWaterBodyComponent();
	// The heightmap already carries a carved lake bed; don't let the water re-sculpt the terrain.
	Body->bAffectsLandscape = false;

	UWaterSplineComponent* Spline = Lake->GetWaterSpline();
	Spline->ClearSplinePoints(false);
	for (const FVector2D& P : OutlineXY)
	{
		Spline->AddSplinePoint(FVector(P, SurfaceZ), ESplineCoordinateSpace::World, false);
	}
	for (int32 i = 0; i < OutlineXY.Num(); ++i)
	{
		Spline->SetSplinePointType(i, ESplinePointType::Linear, false);
	}
	Spline->SetClosedLoop(true, false);
	Spline->UpdateSpline();

	FOnWaterBodyChangedParams Params;
	Params.bShapeOrPositionChanged = true;
	Body->UpdateAll(Params);
	return Lake;
}
