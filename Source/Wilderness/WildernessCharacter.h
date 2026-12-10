#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Character.h"
#include "InputActionValue.h"
#include "WildernessCharacter.generated.h"

class AWildernessLake;
class FWildernessMapInputGuard;
class SWildernessMap;
class UCameraComponent;
class UInputAction;
class UInputMappingContext;
class UWildernessMapData;

/**
 * First-person explorer: walk / sprint / jump / swim, plus a photo mode with
 * zoom, autofocus depth of field, aperture control and a PNG shutter, and a
 * full-screen map (M) that pauses the game and teleports to the point chosen on it.
 *
 * Input assets are built in code so the project needs no Content to start.
 */
UCLASS()
class WILDERNESS_API AWildernessCharacter : public ACharacter
{
	GENERATED_BODY()

public:
	explicit AWildernessCharacter(const FObjectInitializer& ObjectInitializer);

	virtual void Tick(float DeltaSeconds) override;

	/** Open the full-screen map and pause the game (no-op if it is open or its data is missing). */
	void OpenMap();

	/** Close the map and unpause. Why names the key or reason, for the log. */
	void CloseMap(const TCHAR* Why);

	bool IsMapOpen() const { return MapWidget.IsValid(); }

	/** The open map's widget, if any (scripted tests drive it). */
	TSharedPtr<SWildernessMap> GetMapWidget() const { return MapWidget; }

	/** A point chosen on the map: close it, then teleport there. Source names the input ("mouse", "gamepad", "script"). */
	void TeleportFromMap(const FVector2D& WorldXY, const TCHAR* Source);

	/**
	 * Move the player to world X / Y (cm), facing as before: just above the ground found by a downward
	 * sweep of the player's capsule, or floating at the surface, swimming, where the point is in a lake
	 * deep enough to swim. Where the ground there is too steep to stand on or a tree or rock is in the
	 * way, the nearest spot within LandingSearchRadius that is neither (FindLanding). If the sweep finds
	 * nothing (ground not loaded), hold without gravity above the highest ground of that map cell and
	 * let SettleOnGround put the player down once the ground is there.
	 */
	void TravelTo(const FVector2D& WorldXY, const TCHAR* Source);

	/** Jump, shutter, photo-mode and map presses the game acted on (the map input test checks that none
	 *  got through right after the map closed). */
	int32 GetGameplayPresses() const { return GameplayPresses; }

protected:
	virtual void BeginPlay() override;
	virtual void SetupPlayerInputComponent(UInputComponent* PlayerInputComponent) override;
	virtual void NotifyControllerChanged() override;
	virtual void EndPlay(const EEndPlayReason::Type EndPlayReason) override;
	virtual void UnPossessed() override;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category = "Camera")
	TObjectPtr<UCameraComponent> Camera;

	UPROPERTY(EditAnywhere, Category = "Movement")
	float WalkSpeed = 300.f;

	UPROPERTY(EditAnywhere, Category = "Movement")
	float SprintSpeed = 1000.f;

	UPROPERTY(EditAnywhere, Category = "Camera")
	float DefaultFOV = 90.f;

	UPROPERTY(EditAnywhere, Category = "Photo")
	float MinPhotoFOV = 8.f;

	UPROPERTY(EditAnywhere, Category = "Photo")
	float MaxPhotoFOV = 100.f;

private:
	void EnsureInputAssets();

	void Move(const FInputActionValue& Value);
	void Look(const FInputActionValue& Value);
	void StartSprint();
	void StopSprint();
	void TogglePhotoMode();
	void Zoom(const FInputActionValue& Value);
	void Shutter();
	void ApertureWider();
	void ApertureNarrower();
	void ToggleAutofocus();
	void ToggleMap();
	void JumpPressed();
	void ShutterPressed();

	/** Where the player would be put down at one X / Y (EvaluateLanding), or where FindLanding chose. */
	struct FLanding
	{
		/** The ground sweep hit something (false: no ground there yet). */
		bool bFound = false;
		/** Capsule centre. */
		FVector Location = FVector::ZeroVector;
		/** The capsule's bottom where it touches the ground (the swept contact, not the ground under its centre). */
		double ContactBottomZ = 0.0;
		/** Slope of the surface the capsule touches, degrees. */
		double SlopeDeg = 0.0;
		bool bSwimming = false;
		/** Swimming, or the ground's slope is walkable for the movement component. */
		bool bWalkable = false;
		/** The capsule there would overlap something that blocks it (a trunk or a rock). */
		bool bBlocked = false;
		/** Horizontal distance from the chosen point, cm (FindLanding). */
		double MovedCm = 0.0;
		const AWildernessLake* Lake = nullptr;
		/** What the sweep hit, and what blocks the capsule if bBlocked. */
		FString What;
		FString BlockedBy;

		bool IsGood() const { return bFound && bWalkable && !bBlocked; }
	};

	/**
	 * Sweep the player's capsule down the column at XY (ignoring the nature cells' trunk and rock
	 * colliders) and work out where the player would be: standing LandingClearance above the contact,
	 * or swimming if the water at that standing height covers SwimImmersion of the capsule (the movement
	 * component's own rule), floating where buoyancy holds them but never lower than standing.
	 */
	FLanding EvaluateLanding(const FVector2D& XY) const;

	/**
	 * EvaluateLanding at XY; if that spot is too steep or blocked, the nearest good spot on rings around
	 * it out to LandingSearchRadius (the gentlest on the first ring that has one); if none, the spot at
	 * XY anyway (swept, so not inside the ground). OutHow says which, for the log.
	 */
	FLanding FindLanding(const FVector2D& XY, FString& OutHow) const;

	/** Put the player at a landing and set the movement mode. Returns how, for the log. */
	FString ApplyLanding(const FLanding& Landing);

	/** XY clamped to a capsule's width inside the landscape (the map's square). */
	FVector2D ClampToLandscape(const FVector2D& XY) const;

	/** True if the capsule at Location would overlap something that blocks the player; OutWhat names it. */
	bool IsCapsuleBlockedAt(const FVector& Location, FString& OutWhat) const;

	/** Log where a teleport ended up, a moment after it (horizontal error, standing or swimming). */
	void LogTeleportResult();

	/** Hold the player in place until terrain with collision exists below, then set them on it. */
	void SettleOnGround();

	/**
	 * True once World Partition has loaded and activated every cell within SpawnStreamingRadius of
	 * Location (the terrain and the nature cells with their rock and tree colliders); always true
	 * without streaming. Gravity stays off until then, so the player never falls before the ground exists.
	 */
	bool IsWorldLoadedAround(const FVector& Location) const;

	/**
	 * IsWorldLoadedAround, until the player has waited SpawnStreamingTimeout: then log a warning and
	 * return true, so the caller falls back to the ground trace alone (a cell that never activates
	 * must not hold the player forever).
	 */
	bool IsReadyToMove(const FVector& Location);

	/** Ground (Z, cm) below Location by a line trace that ignores the trunk and rock colliders, or NAN
	 *  if nothing is there yet; OutWhat names what was hit. */
	double GroundBelow(const FVector& Location, FString& OutWhat) const;

	void UpdateFocus();
	void UpdateUnderwater();
	void ApplyDepthOfField();
	void DrawOverlay() const;
	/** Count down a pending shutter and capture on its frame. */
	void TickShutter();
	void CapturePhoto();
	FString PhotoDirectory() const;

	UPROPERTY(Transient)
	TObjectPtr<UInputMappingContext> Mapping;

	UPROPERTY(Transient) TObjectPtr<UInputAction> MoveAction;
	UPROPERTY(Transient) TObjectPtr<UInputAction> LookAction;
	UPROPERTY(Transient) TObjectPtr<UInputAction> JumpAction;
	UPROPERTY(Transient) TObjectPtr<UInputAction> SprintAction;
	UPROPERTY(Transient) TObjectPtr<UInputAction> PhotoModeAction;
	UPROPERTY(Transient) TObjectPtr<UInputAction> ZoomAction;
	UPROPERTY(Transient) TObjectPtr<UInputAction> ShutterAction;
	UPROPERTY(Transient) TObjectPtr<UInputAction> ApertureWiderAction;
	UPROPERTY(Transient) TObjectPtr<UInputAction> ApertureNarrowerAction;
	UPROPERTY(Transient) TObjectPtr<UInputAction> AutofocusAction;
	UPROPERTY(Transient) TObjectPtr<UInputAction> MapAction;

	/** /Game/Terrain/DA_TetonMap (Tools/import_map.py), loaded at BeginPlay; null if missing. */
	UPROPERTY(Transient)
	TObjectPtr<UWildernessMapData> MapData;

	TSharedPtr<SWildernessMap> MapWidget;

	/** While the map is open and until the keys that closed it are released (see FWildernessMapInputGuard). */
	TSharedPtr<FWildernessMapInputGuard> MapInputGuard;

	int32 GameplayPresses = 0;

	/** A teleport waiting for streaming: the point chosen (clamped), and where to ask whether the cells
	 *  around it are loaded (the expected landing, or the ground estimate after a trace miss). Unset at
	 *  spawn and after a fall out of the world, which use the actor's own location. */
	TOptional<FVector2D> SettleTargetXY;
	TOptional<FVector> SettleQueryLocation;

	/** Gap left between the capsule and the ground it is set down on, cm. */
	static constexpr double LandingClearance = 5.0;

	/** How far from the chosen point FindLanding looks for ground to stand on, cm. */
	static constexpr double LandingSearchRadius = 10000.0;

	/** The last teleport: the point chosen, and when, for LogTeleportResult. */
	FVector2D TeleportRequested = FVector2D::ZeroVector;
	double TeleportTime = 0.0;
	FTimerHandle TeleportResultTimer;

	/** -TeleportTraceMiss: treat every teleport's ground trace as a miss (tests the fallback). */
	bool bTeleportTraceMiss = false;

	bool bAwaitingGround = true;

	/** -ViewFrom: hold at the viewpoint until the world around it has streamed in, then fly (or drop). */
	bool bAwaitingView = false;
	TEnumAsByte<EMovementMode> ViewMovementMode = MOVE_Flying;

	/** -ViewWalk=Seconds: once on the ground, walk forward (backwards if negative) for that long,
	 *  for photos taken while or after the camera moves. ViewWalkUntil is the game time it stops;
	 *  < 0 until landed. */
	float ViewWalkSeconds = 0.f;
	double ViewWalkUntil = -1.0;

	/** When the player started waiting for the world to stream in (game seconds), for the spawn log. */
	double StreamingWaitStart = 0.0;

	/** While waiting, the streaming query and ground trace run only every StreamingCheckInterval s. */
	double NextStreamingCheck = 0.0;
	static constexpr double StreamingCheckInterval = 0.1;

	/** The wait ran past SpawnStreamingTimeout (warned once per wait). */
	bool bStreamingTimedOut = false;

	/** Seconds to wait for streaming before falling back to the ground trace alone (-SpawnWaitTimeout=s). */
	UPROPERTY(EditAnywhere, Category = "Movement")
	float SpawnStreamingTimeout = 30.f;

	/** Radius (cm) around the spawn point that must have streamed in before the player falls or flies (-SpawnStreamingRadius=cm). */
	UPROPERTY(EditAnywhere, Category = "Movement")
	float SpawnStreamingRadius = 5000.f;

	/** Below this Z (cm) the player has fallen out of the world and is put back on the ground. */
	UPROPERTY(EditAnywhere, Category = "Movement")
	float FellOutOfWorldZ = -50000.f;

	bool bEyeUnderwater = false;

	bool bPhotoMode = false;
	bool bAutofocus = true;
	float TargetFOV = 90.f;
	float FocusDistanceCm = 1000.f;
	int32 FStopIndex = 3;

	/** Frames to wait (with the overlay hidden) before the shutter fires. */
	int32 PendingShotFrames = -1;
	float PhotoSavedMessageUntil = 0.f;
	FString LastPhotoPath;

	/**
	 * -AutoPhoto: take one photo after a delay, then quit (smoke test). World times (unpaused seconds,
	 * GetUnpausedTimeSeconds), checked in Tick, so they also run while the map pauses the game; < 0 when done.
	 */
	double AutoPhotoAt = -1.0;
	double AutoQuitAt = -1.0;
	/** -AutoPhoto ignores move and look input, so a mouse over the window can't spoil the scripted view. */
	bool bAutoPhoto = false;

	/** -MeasureFps=Seconds (with -AutoPhoto): log the frame rate over that many seconds before the photo.
	 *  Starts at FpsMeasureAt (unpaused seconds, like AutoPhotoAt); with the map open it times the map's frames. */
	void StartFpsMeasure();
	void FinishFpsMeasure();
	double FpsMeasureAt = -1.0;
	float FpsMeasureSeconds = 0.f;
	double FpsMeasureStart = -1.0;
	TArray<float> FpsFrameTimes;
};
