#include "WildernessEdgeCover.h"

#include "Camera/PlayerCameraManager.h"
#include "Components/HierarchicalInstancedStaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/Actor.h"
#include "HAL/IConsoleManager.h"
#include "Kismet/GameplayStatics.h"
#include "LandscapeGrassType.h"

DEFINE_LOG_CATEGORY_STATIC(LogWildernessEdgeCover, Log, All);

static TAutoConsoleVariable<int32> CVarEdgeCover(
	TEXT("wild.EdgeCover"), 1,
	TEXT("Grass, wildflowers and sagebrush past the playable map's edge (WILD-24): 1 on, 0 off."),
	ECVF_Default);

namespace
{
const TCHAR* DataPath = TEXT("/Game/Terrain/DA_EdgeCover.DA_EdgeCover");
// The landscape's grass types (Tools/build_ground.py), in the order of the cover bytes.
const TCHAR* GrassTypePaths[] = {
	TEXT("/Game/Terrain/Grass/LGT_Grass.LGT_Grass"),
	TEXT("/Game/Terrain/Grass/LGT_Wildflowers.LGT_Wildflowers"),
	TEXT("/Game/Terrain/Grass/LGT_Sagebrush.LGT_Sagebrush")};

/** 0..1 from a grid cell, a variety and a channel: the placement's fixed randomness. */
float Hash01(int64 I, int64 J, uint32 Variety, uint32 Channel)
{
	uint32 H = HashCombineFast(GetTypeHash(I), GetTypeHash(J));
	H = HashCombineFast(H, Variety * 0x9E3779B9u + Channel * 0x85EBCA6Bu + 0x2C1B3C6Du);
	H ^= H >> 16;
	H *= 0x7FEB352Du;
	H ^= H >> 15;
	H *= 0x846CA68Bu;
	H ^= H >> 16;
	return float(H >> 8) / float(1 << 24);
}

/** A float console variable's value, or 1 if it does not exist. */
float ConsoleScale(const TCHAR* Name)
{
	const IConsoleVariable* Var = IConsoleManager::Get().FindConsoleVariable(Name);
	return Var ? Var->GetFloat() : 1.f;
}
}

bool UWildernessEdgeCoverData::Sample(float X, float Y, float& OutZ, FVector3f& OutNormal, float OutCover[3]) const
{
	// Strips: 0 north (Y < -half, with the corners), 1 south, 2 west, 3 east.
	int32 S = INDEX_NONE;
	if (Y < -HalfWidth)
	{
		S = 0;
	}
	else if (Y > HalfWidth)
	{
		S = 1;
	}
	else if (X < -HalfWidth)
	{
		S = 2;
	}
	else if (X > HalfWidth)
	{
		S = 3;
	}
	if (S == INDEX_NONE || !Strips.IsValidIndex(S) || Step <= 0.f)
	{
		return false;
	}
	const FWildernessEdgeCoverStrip& Strip = Strips[S];
	const float U = (X - Strip.Origin.X) / Step;
	const float V = (Y - Strip.Origin.Y) / Step;
	if (U < 0.f || V < 0.f || U > float(Strip.NX - 1) || V > float(Strip.NY - 1))
	{
		return false;
	}
	const int32 I = FMath::Min(int32(U), Strip.NX - 2);
	const int32 J = FMath::Min(int32(V), Strip.NY - 2);
	const float FU = U - float(I), FV = V - float(J);
	const int32 A = J * Strip.NX + I, B = A + 1, C = A + Strip.NX, D = C + 1;
	const TArray<float>& H = Strip.Heights;
	OutZ = FMath::Lerp(FMath::Lerp(H[A], H[B], FU), FMath::Lerp(H[C], H[D], FU), FV);
	const float DX = FMath::Lerp(H[B] - H[A], H[D] - H[C], FV) / Step;
	const float DY = FMath::Lerp(H[C] - H[A], H[D] - H[B], FU) / Step;
	OutNormal = FVector3f(-DX, -DY, 1.f).GetSafeNormal();
	for (int32 K = 0; K < 3; ++K)
	{
		const TArray<uint8>& Cv = Strip.Cover;
		OutCover[K] = FMath::Lerp(FMath::Lerp(float(Cv[A * 3 + K]), float(Cv[B * 3 + K]), FU),
			FMath::Lerp(float(Cv[C * 3 + K]), float(Cv[D * 3 + K]), FU), FV) / 255.f;
	}
	return true;
}

bool UWildernessEdgeCover::ShouldCreateSubsystem(UObject* Outer) const
{
	const UWorld* World = Cast<UWorld>(Outer);
	return World && (World->WorldType == EWorldType::Game || World->WorldType == EWorldType::PIE)
		&& Super::ShouldCreateSubsystem(Outer);
}

void UWildernessEdgeCover::OnWorldBeginPlay(UWorld& InWorld)
{
	Super::OnWorldBeginPlay(InWorld);
	// The data holds the Tetons map's edge: stay off on maps without its distant terrain.
	bool bHasDistant = false;
	for (TActorIterator<AActor> It(&InWorld); It && !bHasDistant; ++It)
	{
		bHasDistant = It->ActorHasTag(TEXT("WildernessDistant"));
	}
	if (!bHasDistant)
	{
		UE_LOG(LogWildernessEdgeCover, Display, TEXT("Wilderness edge cover: off (no distant terrain in this map)"));
		return;
	}
	Data = LoadObject<UWildernessEdgeCoverData>(nullptr, DataPath, nullptr, LOAD_Quiet | LOAD_NoWarn);
	if (!Data || Data->Strips.Num() != 4)
	{
		UE_LOG(LogWildernessEdgeCover, Display,
			TEXT("Wilderness edge cover: off (no %s; run Tools/build_distant.sh)"), DataPath);
		Data = nullptr;
		return;
	}
	for (int32 Kind = 0; Kind < UE_ARRAY_COUNT(GrassTypePaths); ++Kind)
	{
		ULandscapeGrassType* Type = LoadObject<ULandscapeGrassType>(nullptr, GrassTypePaths[Kind]);
		GrassTypes.Add(Type);
		if (!Type)
		{
			continue;
		}
		for (int32 V = 0; V < Type->GrassVarieties.Num(); ++V)
		{
			const FGrassVariety& Variety = Type->GrassVarieties[V];
			if (Variety.GrassMesh && Variety.GetDensity() > 0.f)
			{
				Varieties.Add({Kind, Varieties.Num(), V});
				BaseReachCm = FMath::Max(BaseReachCm, float(Variety.GetEndCullDistance()));
			}
		}
	}
	if (Varieties.IsEmpty() || BaseReachCm <= 0.f)
	{
		UE_LOG(LogWildernessEdgeCover, Display, TEXT("Wilderness edge cover: off (no grass varieties)"));
		Data = nullptr;
		return;
	}
	FActorSpawnParameters Params;
	Params.ObjectFlags |= RF_Transient;
	Owner = InWorld.SpawnActor<AActor>(AActor::StaticClass(), FTransform::Identity, Params);
	// Static, like the grass components attached to it.
	USceneComponent* Root = NewObject<USceneComponent>(Owner, TEXT("Root"));
	Root->SetMobility(EComponentMobility::Static);
	Owner->SetRootComponent(Root);
	Root->RegisterComponent();
	bEnabled = CVarEdgeCover.GetValueOnGameThread() != 0;
	UpdateScales();
	UE_LOG(LogWildernessEdgeCover, Display, TEXT("Wilderness edge cover: %d varieties, reach %.0f m, %s"),
		Varieties.Num(), ReachCm / 100.f, bEnabled ? TEXT("on") : TEXT("off"));
}

bool UWildernessEdgeCover::UpdateScales()
{
	// The landscape's grass follows these two scalability settings; so does the grass past the edge.
	const float Density = FMath::Max(ConsoleScale(TEXT("grass.DensityScale")), 0.f);
	const float Cull = FMath::Max(ConsoleScale(TEXT("grass.CullDistanceScale")), 0.f);
	const bool bChanged = Density != DensityScale || Cull != CullScale;
	DensityScale = Density;
	CullScale = Cull;
	ReachCm = BaseReachCm * CullScale;
	return bChanged;
}

void UWildernessEdgeCover::PlaceVariety(const UWildernessEdgeCoverData& Data, const FGrassVariety& Settings,
	int32 Kind, int32 VarietyIndex, const FBox2f& Tile, float DensityScale, TArray<FTransform>& Out)
{
	// A jittered grid fixed in the world, one point per 1 / density (density: per 10 m x 10 m,
	// times DensityScale).
	const float Density = Settings.GetDensity() * DensityScale;
	if (Density <= 0.f)
	{
		return;
	}
	const float Spacing = 1000.f / FMath::Sqrt(FMath::Max(Density, 0.01f));
	const float Jitter = Settings.bUseGrid ? Settings.PlacementJitter : 1.f;
	const int64 I0 = FMath::FloorToInt64(Tile.Min.X / Spacing), I1 = FMath::CeilToInt64(Tile.Max.X / Spacing);
	const int64 J0 = FMath::FloorToInt64(Tile.Min.Y / Spacing), J1 = FMath::CeilToInt64(Tile.Max.Y / Spacing);
	const uint32 Seed = uint32(VarietyIndex) + 1u;
	for (int64 J = J0; J < J1; ++J)
	{
		for (int64 I = I0; I < I1; ++I)
		{
			const float X = (float(I) + 0.5f + (Hash01(I, J, Seed, 0) - 0.5f) * Jitter) * Spacing;
			const float Y = (float(J) + 0.5f + (Hash01(I, J, Seed, 1) - 0.5f) * Jitter) * Spacing;
			if (X < Tile.Min.X || X >= Tile.Max.X || Y < Tile.Min.Y || Y >= Tile.Max.Y)
			{
				continue;
			}
			float Z, Cover[3];
			FVector3f Normal;
			// Like the landscape's grass: a plant grows where its weight beats a random number.
			if (!Data.Sample(X, Y, Z, Normal, Cover) || Cover[Kind] <= Hash01(I, J, Seed, 2))
			{
				continue;
			}
			const float S = FMath::Lerp(Settings.ScaleX.Min, Settings.ScaleX.Max, Hash01(I, J, Seed, 3));
			FVector Scale(S);
			if (Settings.Scaling == EGrassScaling::Free || Settings.Scaling == EGrassScaling::LockXY)
			{
				Scale.Z = FMath::Lerp(Settings.ScaleZ.Min, Settings.ScaleZ.Max, Hash01(I, J, Seed, 4));
				if (Settings.Scaling == EGrassScaling::Free)
				{
					Scale.Y = FMath::Lerp(Settings.ScaleY.Min, Settings.ScaleY.Max, Hash01(I, J, Seed, 5));
				}
			}
			const FQuat Yaw(FVector::UpVector, Settings.RandomRotation ? Hash01(I, J, Seed, 6) * UE_TWO_PI : 0.f);
			const FQuat Align = Settings.AlignToSurface
				? FQuat::FindBetweenNormals(FVector::UpVector, FVector(Normal)) : FQuat::Identity;
			Out.Add(FTransform(Align * Yaw, FVector(X, Y, Z), Scale));
		}
	}
}

void UWildernessEdgeCover::MakeTile(const FIntPoint& Key)
{
	const FBox2f Tile(FVector2f(Key) * TileCm, (FVector2f(Key) + 1.f) * TileCm);
	TArray<TObjectPtr<UHierarchicalInstancedStaticMeshComponent>>& Made = Tiles.Add(Key);
	TArray<FTransform> Transforms;
	for (const FVariety& V : Varieties)
	{
		const ULandscapeGrassType* Type = GrassTypes.IsValidIndex(V.Kind) ? GrassTypes[V.Kind].Get() : nullptr;
		if (!Type || !Type->GrassVarieties.IsValidIndex(V.TypeVariety) || !Type->GrassVarieties[V.TypeVariety].GrassMesh)
		{
			continue;
		}
		const FGrassVariety& G = Type->GrassVarieties[V.TypeVariety];
		Transforms.Reset();
		// grass.DensityScale, where the grass type allows it, as on the landscape.
		const float Scale = Type->bEnableDensityScaling ? DensityScale : 1.f;
		PlaceVariety(*Data, G, V.Kind, V.Index, Tile, Scale, Transforms);
		if (Transforms.IsEmpty())
		{
			continue;
		}
		UHierarchicalInstancedStaticMeshComponent* C = NewObject<UHierarchicalInstancedStaticMeshComponent>(Owner);
		C->SetStaticMesh(G.GrassMesh);
		for (int32 M = 0; M < G.OverrideMaterials.Num(); ++M)
		{
			if (G.OverrideMaterials[M])
			{
				C->SetMaterial(M, G.OverrideMaterials[M]);
			}
		}
		C->SetMobility(EComponentMobility::Static);
		C->SetCollisionEnabled(ECollisionEnabled::NoCollision);
		C->SetCanEverAffectNavigation(false);
		C->SetCullDistances(int32(G.GetStartCullDistance() * CullScale), int32(G.GetEndCullDistance() * CullScale));
		C->SetCastShadow(G.bCastDynamicShadow || G.bCastContactShadow);
		C->bCastDynamicShadow = G.bCastDynamicShadow;
		C->bCastContactShadow = G.bCastContactShadow;
		C->bReceivesDecals = G.bReceivesDecals;
		C->bAffectDistanceFieldLighting = G.bAffectDistanceFieldLighting;
		C->LightingChannels = G.LightingChannels;
		C->WorldPositionOffsetDisableDistance = int32(G.InstanceWorldPositionOffsetDisableDistance);
		C->ShadowCacheInvalidationBehavior = G.ShadowCacheInvalidationBehavior;
		C->bVisibleInRayTracing = false;
		C->SetupAttachment(Owner->GetRootComponent());
		C->RegisterComponent();
		C->AddInstances(Transforms, false, true);
		Made.Add(C);
	}
}

void UWildernessEdgeCover::DropTile(const FIntPoint& Key)
{
	if (TArray<TObjectPtr<UHierarchicalInstancedStaticMeshComponent>>* Made = Tiles.Find(Key))
	{
		for (UHierarchicalInstancedStaticMeshComponent* C : *Made)
		{
			if (C)
			{
				C->DestroyComponent();
			}
		}
	}
	Tiles.Remove(Key);
}

void UWildernessEdgeCover::SetEnabled(bool bOn)
{
	bEnabled = bOn;
	if (!bOn)
	{
		TArray<FIntPoint> Keys;
		Tiles.GetKeys(Keys);
		for (const FIntPoint& Key : Keys)
		{
			DropTile(Key);
		}
	}
}

void UWildernessEdgeCover::Tick(float DeltaTime)
{
	const bool bWant = CVarEdgeCover.GetValueOnGameThread() != 0;
	if (bWant != bEnabled)
	{
		SetEnabled(bWant);
	}
	// A scalability change: drop every tile; they grow again at the new density and distances.
	if (UpdateScales() && bEnabled)
	{
		SetEnabled(false);
		SetEnabled(true);
	}
	UWorld* World = GetWorld();
	APlayerCameraManager* Camera = World ? UGameplayStatics::GetPlayerCameraManager(World, 0) : nullptr;
	if (!bEnabled || !Camera || !IsValid(Owner))
	{
		return;
	}
	const FVector Eye = Camera->GetCameraLocation();
	const FVector2f P(float(Eye.X), float(Eye.Y));
	auto Distance = [&P](const FIntPoint& Key)
	{
		const FBox2f Tile(FVector2f(Key) * TileCm, (FVector2f(Key) + 1.f) * TileCm);
		return FMath::Sqrt(Tile.ComputeSquaredDistanceToPoint(P));
	};

	// Drop tiles out of reach.
	TArray<FIntPoint> Far;
	for (const auto& It : Tiles)
	{
		if (Distance(It.Key) > ReachCm + DropMarginCm)
		{
			Far.Add(It.Key);
		}
	}
	for (const FIntPoint& Key : Far)
	{
		DropTile(Key);
	}

	// Nothing to make unless the reach crosses the edge.
	const float Half = Data->HalfWidth;
	if (FMath::Max(FMath::Abs(P.X), FMath::Abs(P.Y)) < Half - ReachCm)
	{
		return;
	}
	const float Outer = Half + Data->Width;
	const int32 K0X = FMath::FloorToInt32((P.X - ReachCm) / TileCm), K1X = FMath::FloorToInt32((P.X + ReachCm) / TileCm);
	const int32 K0Y = FMath::FloorToInt32((P.Y - ReachCm) / TileCm), K1Y = FMath::FloorToInt32((P.Y + ReachCm) / TileCm);
	TArray<TPair<float, FIntPoint>> Wanted;
	for (int32 KY = K0Y; KY <= K1Y; ++KY)
	{
		for (int32 KX = K0X; KX <= K1X; ++KX)
		{
			const FIntPoint Key(KX, KY);
			if (Tiles.Contains(Key))
			{
				continue;
			}
			const FBox2f Tile(FVector2f(Key) * TileCm, (FVector2f(Key) + 1.f) * TileCm);
			// Only tiles reaching past the edge and within the band.
			const bool bInside = Tile.Min.X >= -Half && Tile.Max.X <= Half && Tile.Min.Y >= -Half && Tile.Max.Y <= Half;
			const bool bBeyond = Tile.Min.X >= Outer || Tile.Max.X <= -Outer || Tile.Min.Y >= Outer || Tile.Max.Y <= -Outer;
			const float D = Distance(Key);
			if (!bInside && !bBeyond && D <= ReachCm)
			{
				Wanted.Add({D, Key});
			}
		}
	}
	Wanted.Sort([](const TPair<float, FIntPoint>& A, const TPair<float, FIntPoint>& B) { return A.Key < B.Key; });
	for (int32 N = 0; N < FMath::Min(Wanted.Num(), TilesPerFrame); ++N)
	{
		MakeTile(Wanted[N].Value);
	}
}

TStatId UWildernessEdgeCover::GetStatId() const
{
	RETURN_QUICK_DECLARE_CYCLE_STAT(UWildernessEdgeCover, STATGROUP_Tickables);
}

bool UWildernessEdgeCover::IsTickable() const
{
	return Data != nullptr;
}
