#include "WildernessGroundCoverCheck.h"

#include "CollisionQueryParams.h"
#include "Components/HierarchicalInstancedStaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "HAL/FileManager.h"
#include "LandscapeProxy.h"
#include "Math/RandomStream.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "UObject/UObjectIterator.h"

namespace
{
	// The player's capsule (AWildernessCharacter's defaults), as in Tools/check_nature.py.
	constexpr float CapsuleRadius = 40.f;
	constexpr float CapsuleHalfHeight = 92.f;

	struct FCluster
	{
		FBox Box;
		int32 Count;
	};
}

bool WildernessRunGroundCoverCheck(UWorld* World, const AActor* Player, int32 SamplesPerMesh)
{
	if (!World)
	{
		return false;
	}
	// Landscape grass: the instanced components the landscape proxies grow at run time.
	TMap<FString, TArray<FCluster>> Groups;
	int32 Components = 0;
	int32 Colliding = 0;
	for (TObjectIterator<UHierarchicalInstancedStaticMeshComponent> It; It; ++It)
	{
		UHierarchicalInstancedStaticMeshComponent* Comp = *It;
		if (Comp->GetWorld() != World || !Comp->GetOwner() || !Comp->GetOwner()->IsA<ALandscapeProxy>()
			|| !Comp->GetStaticMesh() || !Comp->ClusterTreePtr.IsValid())
		{
			continue;
		}
		++Components;
		if (Comp->GetCollisionEnabled() != ECollisionEnabled::NoCollision)
		{
			++Colliding;
		}
		TArray<FCluster>& Clusters = Groups.FindOrAdd(Comp->GetStaticMesh()->GetPackage()->GetName());
		const FTransform& ToWorld = Comp->GetComponentTransform();
		for (const FClusterNode& Node : *Comp->ClusterTreePtr)
		{
			if (Node.FirstChild < 0 && Node.FirstInstance >= 0 && Node.LastInstance >= Node.FirstInstance)
			{
				const FBox Local(FVector(Node.BoundMin), FVector(Node.BoundMax));
				Clusters.Add({ Local.TransformBy(ToWorld), Node.LastInstance - Node.FirstInstance + 1 });
			}
		}
	}

	FCollisionQueryParams Params(SCENE_QUERY_STAT(WildernessGroundCoverCheck), false, Player);
	const FCollisionShape Capsule = FCollisionShape::MakeCapsule(CapsuleRadius, CapsuleHalfHeight);
	FRandomStream Rng(5);
	bool bOk = Colliding == 0;
	int64 Instances = 0;
	int32 NumClusters = 0;
	TArray<float> Bin;
	FString Index = TEXT("[");
	Groups.KeySort(TLess<FString>());
	for (const TPair<FString, TArray<FCluster>>& Pair : Groups)
	{
		const TArray<FCluster>& Clusters = Pair.Value;
		const int32 Samples = FMath::Min(Clusters.Num(), SamplesPerMesh);
		int32 Blocked = 0;
		int64 Count = 0;
		for (int32 s = 0; s < Samples; ++s)
		{
			const FBox& Box = Clusters[Rng.RandHelper(Clusters.Num())].Box;
			const FVector Mid = Box.GetCenter();
			const FVector Centre(Mid.X, Mid.Y, Box.Min.Z + CapsuleHalfHeight + 10.f);
			const float Reach = CapsuleRadius + 0.5f * FMath::Max(Box.GetSize().X, Box.GetSize().Y) + 100.f;
			const float Yaw = Rng.FRandRange(0.f, 2.f * PI);
			for (int32 Turn = 0; Turn < 4; ++Turn)
			{
				const FVector Dir(FMath::Cos(Yaw + Turn * HALF_PI), FMath::Sin(Yaw + Turn * HALF_PI), 0.f);
				FHitResult Hit;
				if (World->SweepSingleByProfile(Hit, Centre + Dir * Reach, Centre - Dir * Reach, FQuat::Identity,
					TEXT("Pawn"), Capsule, Params)
					&& Hit.GetComponent() && Hit.GetComponent()->IsA<UHierarchicalInstancedStaticMeshComponent>()
					&& Hit.GetActor() && Hit.GetActor()->IsA<ALandscapeProxy>())
				{
					++Blocked;
					break;
				}
			}
		}
		for (const FCluster& C : Clusters)
		{
			Bin.Append({ float(C.Box.Min.X), float(C.Box.Min.Y), float(C.Box.Max.X), float(C.Box.Max.Y), float(C.Count) });
			Count += C.Count;
		}
		bOk &= Blocked == 0;
		UE_LOG(LogTemp, Display, TEXT("Wilderness ground check: %s: %lld instances in %d clusters, %d of %d sweeps blocked by grass, expected 0"),
			*Pair.Key, Count, Clusters.Num(), Blocked, Samples);
		Instances += Count;
		NumClusters += Clusters.Num();
		Index += FString::Printf(TEXT("%s{\"mesh\": \"%s\", \"clusters\": %d}"), Index.Len() > 1 ? TEXT(", ") : TEXT(""), *Pair.Key, Clusters.Num());
	}
	Index += TEXT("]");

	const FString Dir = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Ground"));
	IFileManager::Get().MakeDirectory(*Dir, true);
	const FString BinPath = FPaths::ConvertRelativePathToFull(FPaths::Combine(Dir, TEXT("cover_clusters.bin")));
	FFileHelper::SaveArrayToFile(TArrayView<const uint8>(reinterpret_cast<const uint8*>(Bin.GetData()), Bin.Num() * sizeof(float)), *BinPath);
	FFileHelper::SaveStringToFile(Index, *FPaths::Combine(Dir, TEXT("cover_clusters.json")));
	UE_LOG(LogTemp, Display, TEXT("Wilderness ground check: %d grass components (%d with collision on, expected 0), %lld instances in %d clusters of %d meshes written to %s: %s"),
		Components, Colliding, Instances, NumClusters, Groups.Num(), *BinPath, bOk ? TEXT("PASS") : TEXT("FAIL"));
	return bOk;
}
