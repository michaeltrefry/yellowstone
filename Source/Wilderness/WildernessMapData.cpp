#include "WildernessMapData.h"

FVector2D UWildernessMapData::WorldToUV(const FVector2D& WorldXY) const
{
	return WorldSize > 0.0 ? (WorldXY - WorldMin) / WorldSize : FVector2D(0.5);
}

FVector2D UWildernessMapData::UVToWorld(const FVector2D& UV) const
{
	return WorldMin + UV * WorldSize;
}

double UWildernessMapData::HighestGroundNear(const FVector2D& WorldXY) const
{
	if (HeightGridCells <= 0 || HeightGridMaxZ.Num() != HeightGridCells * HeightGridCells)
	{
		return NAN;
	}
	const FVector2D UV = WorldToUV(WorldXY);
	const int32 Col = FMath::Clamp(FMath::FloorToInt32(UV.X * HeightGridCells), 0, HeightGridCells - 1);
	const int32 Row = FMath::Clamp(FMath::FloorToInt32(UV.Y * HeightGridCells), 0, HeightGridCells - 1);
	return HeightGridMaxZ[Row * HeightGridCells + Col];
}
