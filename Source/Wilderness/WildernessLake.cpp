#include "WildernessLake.h"

#include "Components/StaticMeshComponent.h"
#include "Engine/World.h"

namespace
{
	/** Lakes in play, per world. A handful per map, so a flat list is plenty. */
	TArray<TWeakObjectPtr<AWildernessLake>> GLakes;
}

AWildernessLake::AWildernessLake()
{
	PrimaryActorTick.bCanEverTick = false;

	Surface = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("Surface"));
	RootComponent = Surface;
	// You wade and swim through the surface; the lake bed is the terrain.
	Surface->SetCollisionEnabled(ECollisionEnabled::NoCollision);
	Surface->SetCanEverAffectNavigation(false);
	// A flat mirror: its shadow would only darken the lake bed it already hides.
	Surface->SetCastShadow(false);
	Surface->SetMobility(EComponentMobility::Static);
}

void AWildernessLake::SetShape(const TArray<FVector2D>& InOutline, double InSurfaceZ)
{
	Outline = InOutline;
	SurfaceZ = InSurfaceZ;
	OutlineBounds = FBox2D(Outline);
}

bool AWildernessLake::ContainsXY(const FVector2D& P) const
{
	if (Outline.Num() < 3 || !OutlineBounds.IsInside(P))
	{
		return false;
	}
	// Even-odd ray cast along +X.
	bool bInside = false;
	for (int32 i = 0, j = Outline.Num() - 1; i < Outline.Num(); j = i++)
	{
		const FVector2D& A = Outline[i];
		const FVector2D& B = Outline[j];
		if ((A.Y > P.Y) != (B.Y > P.Y))
		{
			const double X = A.X + (P.Y - A.Y) * (B.X - A.X) / (B.Y - A.Y);
			if (P.X < X)
			{
				bInside = !bInside;
			}
		}
	}
	return bInside;
}

AWildernessLake* AWildernessLake::FindAt(const UWorld* World, const FVector2D& XY)
{
	for (const TWeakObjectPtr<AWildernessLake>& Weak : GLakes)
	{
		AWildernessLake* Lake = Weak.Get();
		if (Lake && Lake->GetWorld() == World && Lake->ContainsXY(XY))
		{
			return Lake;
		}
	}
	return nullptr;
}

void AWildernessLake::BeginPlay()
{
	Super::BeginPlay();
	GLakes.RemoveAll([](const TWeakObjectPtr<AWildernessLake>& W) { return !W.IsValid(); });
	GLakes.AddUnique(this);
}

void AWildernessLake::EndPlay(const EEndPlayReason::Type EndPlayReason)
{
	GLakes.Remove(this);
	Super::EndPlay(EndPlayReason);
}
