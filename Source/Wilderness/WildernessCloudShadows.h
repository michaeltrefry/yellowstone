#pragma once

#include "CoreMinimal.h"
#include "Subsystems/WorldSubsystem.h"
#include "WildernessCloudShadows.generated.h"

class UDirectionalLightComponent;
class UMaterialInstanceDynamic;
class UTextureRenderTarget2D;
class UVolumetricCloudComponent;

/**
 * Moving cloud shadows on the ground (WILD-16), in game worlds. The engine's own cloud shadow
 * map is off (r.VolumetricCloud.ShadowMap=0, about 3 ms a frame); this draws a cheaper one:
 *
 * - Every RedrawSeconds M_CloudShadowMap is drawn into a small render target: for each sun ray, the
 *   light that gets through the cloud layer, from the same density, textures and wind as the
 *   clouds' own material (its parameters are copied from that material at BeginPlay).
 * - M_CloudShadowLight, the sun's light function, dims the sun's direct light by it.
 *
 * Both materials are made by Tools/build_cloud_shadows.py. The render target covers
 * WindowKm x WindowKm of the plane Z = 0 around the camera's sun ray, so the shadows follow
 * the player anywhere. Console variable wild.CloudShadows (1 on, 0 off) turns it off and on
 * while running; off removes the light function, for A/B runs.
 *
 * If the sun or the clouds go away mid-game (a streamed-out actor), the shadows turn off and the
 * subsystem looks for them again about once a second.
 */
UCLASS()
class WILDERNESS_API UWildernessCloudShadows : public UTickableWorldSubsystem
{
	GENERATED_BODY()

public:
	virtual bool ShouldCreateSubsystem(UObject* Outer) const override;
	virtual void OnWorldBeginPlay(UWorld& InWorld) override;
	virtual void Tick(float DeltaTime) override;
	virtual TStatId GetStatId() const override;
	virtual bool IsTickable() const override;

	/** Render target size (texels) and the width of the ground it covers (km). */
	static constexpr int32 MapTexels = 512;
	static constexpr float WindowKm = 40.0f;

	/** Game seconds between redraws. The clouds move about 24 m/s, so the shadows step about
	 *  2.4 m (a thirtieth of a texel) per redraw; drawing every frame cost about 0.3 ms. */
	static constexpr double RedrawSeconds = 0.1;

	/** Game seconds between searches for a sun or clouds that went missing. */
	static constexpr double FindSeconds = 1.0;

private:
	/** Finds the sun (atmosphere sun light 0) and the clouds; true if both are there. */
	bool FindSunAndClouds(UWorld& World);
	void CopyCloudParameters();
	void SetEnabled(bool bOn);

	UPROPERTY(Transient)
	TObjectPtr<UDirectionalLightComponent> Sun;

	UPROPERTY(Transient)
	TObjectPtr<UVolumetricCloudComponent> Clouds;

	UPROPERTY(Transient)
	TObjectPtr<UTextureRenderTarget2D> ShadowMap;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> MapMaterial;

	UPROPERTY(Transient)
	TObjectPtr<UMaterialInstanceDynamic> LightMaterial;

	bool bEnabled = false;
	double LastDrawTime = -1.0e9;
	double LastFindTime = -1.0e9;

	/** The sun's own light-function settings, put back when the shadows turn off. */
	float SavedFadeDistance = 0.0f;
	float SavedDisabledBrightness = 0.0f;
};
