#include "WildernessCloudShadows.h"

#include "Camera/PlayerCameraManager.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/VolumetricCloudComponent.h"
#include "Engine/Texture.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "HAL/IConsoleManager.h"
#include "Kismet/GameplayStatics.h"
#include "Kismet/KismetRenderingLibrary.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Materials/MaterialInterface.h"

DEFINE_LOG_CATEGORY_STATIC(LogWildernessCloudShadows, Log, All);

static TAutoConsoleVariable<int32> CVarCloudShadows(
	TEXT("wild.CloudShadows"), 1,
	TEXT("Moving cloud shadows on the ground (WILD-16): 1 on, 0 off (no light function on the sun)."),
	ECVF_Default);

namespace
{
const TCHAR* MapMaterialPath = TEXT("/Game/Terrain/M_CloudShadowMap.M_CloudShadowMap");
const TCHAR* LightMaterialPath = TEXT("/Game/Terrain/M_CloudShadowLight.M_CloudShadowLight");

// m_SimpleVolumetricCloud's parameters that M_CloudShadowMap uses under the same names.
const TCHAR* CloudScalars[] = {TEXT("Layout_CloudGlobalScale"), TEXT("Cloud_GlobalCoverage"), TEXT("Cloud_GlobalDensity")};
const TCHAR* CloudVectors[] = {
	TEXT("Layout_WindControls"), TEXT("Noise1_Coordinates"), TEXT("Noise2_Coordinates"), TEXT("Noise_Bias"),
	TEXT("Noise_Strength"), TEXT("Layout_CloudType"), TEXT("Layout_CloudPerTypeScale"),
	TEXT("Layout_GlobalTexturePlacement")};
const TCHAR* CloudTextures[] = {TEXT("Layout_CloudGlobalPattern"), TEXT("Layout_CloudHeightProfile"), TEXT("Noise_Texture3D")};
}

bool UWildernessCloudShadows::ShouldCreateSubsystem(UObject* Outer) const
{
	const UWorld* World = Cast<UWorld>(Outer);
	return World && (World->WorldType == EWorldType::Game || World->WorldType == EWorldType::PIE)
		&& Super::ShouldCreateSubsystem(Outer);
}

bool UWildernessCloudShadows::FindSunAndClouds(UWorld& World)
{
	Sun = nullptr;
	Clouds = nullptr;
	for (TActorIterator<AActor> It(&World); It && (!Sun || !Clouds); ++It)
	{
		if (!Sun)
		{
			TInlineComponentArray<UDirectionalLightComponent*> Lights(*It);
			for (UDirectionalLightComponent* Light : Lights)
			{
				if (Light->IsUsedAsAtmosphereSunLight() && Light->GetAtmosphereSunLightIndex() == 0)
				{
					Sun = Light;
					break;
				}
			}
		}
		if (!Clouds)
		{
			Clouds = It->FindComponentByClass<UVolumetricCloudComponent>();
		}
	}
	return Sun && Clouds && Clouds->GetMaterial();
}

void UWildernessCloudShadows::OnWorldBeginPlay(UWorld& InWorld)
{
	Super::OnWorldBeginPlay(InWorld);

	UMaterialInterface* MapBase = LoadObject<UMaterialInterface>(nullptr, MapMaterialPath);
	UMaterialInterface* LightBase = LoadObject<UMaterialInterface>(nullptr, LightMaterialPath);
	if (!MapBase || !LightBase)
	{
		UE_LOG(LogWildernessCloudShadows, Display,
			TEXT("Wilderness cloud shadows: off (materials missing; run Tools/build_cloud_shadows.sh)"));
		return;
	}

	// RGBA16f: an R16f target read back as all white (its clear colour) after the draws.
	ShadowMap = UKismetRenderingLibrary::CreateRenderTarget2D(&InWorld, MapTexels, MapTexels, RTF_RGBA16f, FLinearColor::White);
	MapMaterial = UMaterialInstanceDynamic::Create(MapBase, this);
	LightMaterial = UMaterialInstanceDynamic::Create(LightBase, this);
	LightMaterial->SetTextureParameterValue(TEXT("ShadowMap"), ShadowMap);
	if (!FindSunAndClouds(InWorld))
	{
		// Tick keeps looking, in case they stream in later.
		UE_LOG(LogWildernessCloudShadows, Display, TEXT("Wilderness cloud shadows: waiting (sun %s, clouds %s)"),
			Sun ? TEXT("found") : TEXT("missing"), Clouds && Clouds->GetMaterial() ? TEXT("found") : TEXT("missing"));
		return;
	}
	CopyCloudParameters();
	UE_LOG(LogWildernessCloudShadows, Display,
		TEXT("Wilderness cloud shadows: ready, %d x %d texels over %.0f km, clouds' material %s, layer %.1f-%.1f km"),
		MapTexels, MapTexels, WindowKm, *GetNameSafe(Clouds->GetMaterial()), Clouds->LayerBottomAltitude,
		Clouds->LayerBottomAltitude + Clouds->LayerHeight);
}

void UWildernessCloudShadows::CopyCloudParameters()
{
	const UMaterialInterface* Cloud = Clouds->GetMaterial();
	for (const TCHAR* Name : CloudScalars)
	{
		float Value;
		if (Cloud->GetScalarParameterValue(FHashedMaterialParameterInfo(Name), Value))
		{
			MapMaterial->SetScalarParameterValue(Name, Value);
		}
	}
	FLinearColor Placement = FLinearColor::Black;
	for (const TCHAR* Name : CloudVectors)
	{
		FLinearColor Value;
		if (Cloud->GetVectorParameterValue(FHashedMaterialParameterInfo(Name), Value))
		{
			MapMaterial->SetVectorParameterValue(Name, Value);
			if (FCString::Strcmp(Name, TEXT("Layout_GlobalTexturePlacement")) == 0)
			{
				Placement = Value;
			}
		}
	}
	for (const TCHAR* Name : CloudTextures)
	{
		UTexture* Value = nullptr;
		if (Cloud->GetTextureParameterValue(FHashedMaterialParameterInfo(Name), Value) && Value)
		{
			MapMaterial->SetTextureParameterValue(Name, Value);
			if (FCString::Strcmp(Name, TEXT("Layout_CloudGlobalPattern")) == 0)
			{
				// The clouds' wind is scaled by the layout texture's width.
				MapMaterial->SetScalarParameterValue(TEXT("PatternSize"), Value->GetSurfaceWidth());
			}
		}
	}
	MapMaterial->SetScalarParameterValue(TEXT("LayerBottomKm"), Clouds->LayerBottomAltitude);
	MapMaterial->SetScalarParameterValue(TEXT("LayerHeightKm"), Clouds->LayerHeight);

	float Storm = 0.0f;
	Cloud->GetScalarParameterValue(FHashedMaterialParameterInfo(TEXT("StormClouds")), Storm);
	if (Placement.A != 0.0f || Storm != 0.0f)
	{
		UE_LOG(LogWildernessCloudShadows, Warning,
			TEXT("Wilderness cloud shadows: the clouds' layout is rotated (%.2f) or stormy (%.2f); the shadows ignore both and will not match the clouds"),
			Placement.A, Storm);
	}
}

void UWildernessCloudShadows::SetEnabled(bool bOn)
{
	bEnabled = bOn;
	if (bOn)
	{
		SavedFadeDistance = Sun->LightFunctionFadeDistance;
		SavedDisabledBrightness = Sun->DisabledBrightness;
		Sun->SetLightFunctionMaterial(LightMaterial);
		// Defaults fade the light function out past 1 km and halve the sun where light
		// functions are turned off; the shadows reach across the map, and off means off.
		Sun->SetLightFunctionFadeDistance(WindowKm * 100000.0f);
		Sun->SetLightFunctionDisabledBrightness(1.0f);
		LastDrawTime = -1.0e9;  // draw at once
	}
	else
	{
		Sun->SetLightFunctionMaterial(nullptr);
		Sun->SetLightFunctionFadeDistance(SavedFadeDistance);
		Sun->SetLightFunctionDisabledBrightness(SavedDisabledBrightness);
	}
	UE_LOG(LogWildernessCloudShadows, Display, TEXT("Wilderness cloud shadows: %s"), bOn ? TEXT("on") : TEXT("off"));
}

void UWildernessCloudShadows::Tick(float DeltaTime)
{
	Super::Tick(DeltaTime);
	UWorld* World = GetWorld();
	const double Now = World->GetTimeSeconds();
	if (!IsValid(Sun) || !IsValid(Clouds) || !Clouds->GetMaterial())
	{
		// Something went away. Take the shadows off a sun that is still there (only the clouds
		// went); a sun that is gone took its light function with it.
		if (bEnabled && IsValid(Sun))
		{
			SetEnabled(false);
		}
		bEnabled = false;
		if (Now - LastFindTime < FindSeconds)
		{
			return;
		}
		LastFindTime = Now;
		if (!FindSunAndClouds(*World))
		{
			return;
		}
		CopyCloudParameters();
		UE_LOG(LogWildernessCloudShadows, Display, TEXT("Wilderness cloud shadows: found the sun and clouds"));
	}
	const bool bWant = CVarCloudShadows.GetValueOnGameThread() != 0;
	if (bWant != bEnabled)
	{
		SetEnabled(bWant);
	}
	if (!bEnabled)
	{
		return;
	}
	if (Now - LastDrawTime < RedrawSeconds)
	{
		return;
	}
	LastDrawTime = Now;
	const FVector L = -Sun->GetDirection();  // towards the sun
	FVector Camera = FVector::ZeroVector;
	if (const APlayerCameraManager* Cam = UGameplayStatics::GetPlayerCameraManager(World, 0))
	{
		Camera = Cam->GetCameraLocation();
	}
	// The window is centred where the camera's sun ray crosses Z = 0, snapped to whole texels
	// so the texels keep their ground as the camera moves (no shimmer).
	const double Size = WindowKm * 100000.0;
	const double Texel = Size / MapTexels;
	FVector2D Q(Camera.X, Camera.Y);
	if (L.Z > 0.01)
	{
		Q -= FVector2D(L.X, L.Y) * (Camera.Z / L.Z);
	}
	const FLinearColor Origin(FMath::FloorToDouble(Q.X / Texel) * Texel - Size * 0.5,
		FMath::FloorToDouble(Q.Y / Texel) * Texel - Size * 0.5, 0.0f, 0.0f);
	const FLinearColor SunDirection(L.X, L.Y, L.Z, 0.0f);
	for (UMaterialInstanceDynamic* Mid : {MapMaterial.Get(), LightMaterial.Get()})
	{
		Mid->SetVectorParameterValue(TEXT("WindowOrigin"), Origin);
		Mid->SetScalarParameterValue(TEXT("WindowSize"), Size);
		Mid->SetVectorParameterValue(TEXT("SunDirection"), SunDirection);
	}
	// The clouds' material animates with the world's time (View.GameTime).
	MapMaterial->SetScalarParameterValue(TEXT("CloudTime"), Now);
	UKismetRenderingLibrary::DrawMaterialToRenderTarget(World, ShadowMap, MapMaterial);
}

TStatId UWildernessCloudShadows::GetStatId() const
{
	RETURN_QUICK_DECLARE_CYCLE_STAT(UWildernessCloudShadows, STATGROUP_Tickables);
}

bool UWildernessCloudShadows::IsTickable() const
{
	// Set up at BeginPlay; Tick looks for a sun or clouds that went away.
	return MapMaterial != nullptr;
}
