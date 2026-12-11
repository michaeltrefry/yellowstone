#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Character.h"
#include "InputActionValue.h"
#include "WildernessCharacter.generated.h"

class AWildernessLake;
class APlayerCameraManager;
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

	/**
	 * Close the map and unpause. Why names the key or reason, for the log. Closed without choosing a point while a
	 * teleport fade is still fading out (the map reopened during the fade-out), it cancels that teleport: the screen
	 * fades back in where the player is.
	 */
	void CloseMap(const TCHAR* Why);

	bool IsMapOpen() const { return MapWidget.IsValid(); }

	/** The open map's widget, if any (scripted tests drive it). */
	TSharedPtr<SWildernessMap> GetMapWidget() const { return MapWidget; }

	/**
	 * A point chosen on the map: close it, fade the screen to black, teleport there (TravelTo), keep the screen black
	 * while the player is held for streaming, and fade back in once they are set down (see the teleport fade below).
	 * Source names the input ("mouse", "gamepad", "script").
	 */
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

	/** A teleport fade is running (fading out, black or fading in); the player's input does nothing meanwhile. */
	bool IsTeleportFading() const { return TeleportFade != ETeleportFade::None; }

#if !UE_BUILD_SHIPPING
	/** For the scripted input tests: the fade's state and amount, whether the player is held for streaming, photo mode. */
	const TCHAR* GetTeleportFadeName() const;
	float GetTeleportFadeAlpha() const { return TeleportFadeAlpha; }
	bool IsAwaitingGround() const { return bAwaitingGround; }
	bool IsPhotoMode() const { return bPhotoMode; }
#endif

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

	/** True (and counted, and logged for a press) while a teleport fade runs: the input handlers then do nothing. */
	bool IgnoreInputWhileFading(const TCHAR* Press);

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

	/** Log where a teleport ended up, a moment after it and once the fade is over (horizontal error, standing or swimming). */
	void LogTeleportResult();

	/**
	 * The teleport fade (WILD-20). Out: the screen fades to black where the player is; then TravelTo. Black: it stays
	 * black while the player is held (SettleOnGround) and, once they are set down, until the nature cells within
	 * TeleportFadeStreamingRadius have streamed in too (at most TeleportFadeExtraWait). In: it fades back. Driven from
	 * Tick through the camera manager's manual fade, on real (undilated) frame time; it stops while the map pauses the
	 * game. A teleport during Out redirects it, during Black travels at once (the screen is already black), during In
	 * fades out again from where it is. It is cleared at once at end play and when unpossessed, and fades in after
	 * TeleportFadeMaxBlack whatever the hold is doing, so it never stays black. Closing the map without choosing a point
	 * during Out cancels the teleport (CloseMap). From the confirm until In ends, the player's input does nothing
	 * (IgnoreInputWhileFading): the handlers check the fade's state, so every way the fade ends gives the input back.
	 */
	enum class ETeleportFade : uint8 { None, Out, Black, In };

	/** Start or redirect a faded teleport to WorldXY (see ETeleportFade). */
	void StartTeleportFade(const FVector2D& WorldXY, const TCHAR* Source);

	/** Advance the fade by this frame's time (bAdvance; Tick passes false while the map pauses the game) and apply it. */
	void TickTeleportFade(bool bAdvance);

	/** From Black: start fading in. Why says what ended the wait, for the log. */
	void BeginTeleportFadeIn(const FString& Why);

	/** Turn the fade off at once (end play, unpossessed). */
	void ClearTeleportFade(const TCHAR* Why);

	/** Remove the map widget, give the input back to the game and unpause (CloseMap without the cancel). */
	void CloseMapWidget(const TCHAR* Why);

	ETeleportFade TeleportFade = ETeleportFade::None;
	/** 0 clear, 1 black: the share of the brightness taken off the screen. */
	float TeleportFadeAlpha = 0.f;
	/** During Out: where to travel once the screen is black. */
	TOptional<FVector2D> FadeTravelXY;
	FString FadeTravelSource;
	/** The camera manager the fade was applied to, so it can be cleared after the controller is gone. */
	TWeakObjectPtr<APlayerCameraManager> FadeCameraManager;
	/** Real time (FPlatformTime::Seconds) of the confirm, of the screen turning black (the travel), of the player being
	 *  set down (< 0 until then) and of the fade-in starting, for the log. */
	double FadeConfirmedAt = 0.0;
	double FadeBlackAt = 0.0;
	double FadeSettledAt = -1.0;
	double FadeInStartAt = 0.0;
	/** Real seconds black since the last travel, and since the player was set down (TeleportFadeMaxBlack,
	 *  TeleportFadeExtraWait): unclamped frame time, not counted while the map pauses the game. */
	double FadeBlackSeconds = 0.0;
	double FadeSettledSeconds = 0.0;
	/** FadeBlackSeconds at which to ask again whether the cells within TeleportFadeStreamingRadius are activated. */
	double FadeNextStreamingCheck = 0.0;
	/** The fade-out was cancelled (the map closed without a choice): it fades back in where the player is. */
	bool bFadeCancelled = false;
	/** Input ignored during this fade: move and look frames, and presses (jump, sprint, photo mode, shutter, ...). */
	int32 FadeIgnoredFrames = 0;
	int32 FadeIgnoredPresses = 0;
	/** Fades started from a clear screen (a redirect or a second teleport during a fade is not a new one); the photo hooks
	 *  photograph the first mid-fade. */
	int32 FadedTeleports = 0;

	static constexpr float TeleportFadeOutSeconds = 0.3f;
	static constexpr float TeleportFadeInSeconds = 0.5f;
	/** Real seconds black (not paused) after which the fade comes back in even if the player is still held. A backstop:
	 *  usually the hold's own timeout (SpawnStreamingTimeout, 30 s by default) ends it first, but that timeout counts game
	 *  seconds, which run slower than real ones with slomo or frames longer than the world's frame-time limit, and
	 *  -SpawnWaitTimeout can set it longer. */
	static constexpr double TeleportFadeMaxBlack = 40.0;
	/** The visible ramp advances by at most this many seconds a frame, so a hitch (streaming, a photo) does not skip
	 *  it. The black-time limits count unclamped real time. */
	static constexpr float TeleportFadeMaxStep = 0.1f;

	/** After the player is set down, the screen stays black until the cells within this radius (cm) have streamed in
	 *  too, so trees just past the hold's 50 m do not pop in (-TeleportFadeRadius=cm; 0 turns the wait off). */
	float TeleportFadeStreamingRadius = 30000.f;
	/** ... but no longer than this many real seconds after the player was set down. */
	static constexpr double TeleportFadeExtraWait = 2.0;
	/** The nature cells' grid (the World Partition runtime hash set's main partition; Tools/streaming.py). The fade's
	 *  streaming query asks about it only, so another grid (a future one with a loading range under its radius) cannot
	 *  hold the screen black. */
	static const FName NatureGridName;
	/** Whether any streaming cell is in NatureGridName (checked once, at the first fade); if none, the query asks about
	 *  every grid. */
	mutable TOptional<bool> NatureGridFound;

	/** Hold the player in place until terrain with collision exists below, then set them on it. */
	void SettleOnGround();

	/**
	 * True once World Partition has loaded and activated every cell within SpawnStreamingRadius of
	 * Location (the terrain and the nature cells with their rock and tree colliders); always true
	 * without streaming. Gravity stays off until then, so the player never falls before the ground exists.
	 */
	bool IsWorldLoadedAround(const FVector& Location) const;

	/** True once every cell within Radius (cm) of Location is loaded and activated; always true without streaming.
	 *  bNatureOnly: only the nature cells' grid (NatureGridName), not the HLOD grid. */
	bool AreCellsActivatedWithin(const FVector& Location, double Radius, bool bNatureOnly = false) const;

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

	/** -TeleportNotLoaded: during a teleport fade the streaming queries report "not loaded" (tests the timeouts). */
	bool bTeleportNotLoaded = false;

	/** -TeleportPhotos: a photo when each teleport's fade-in ends, and on the first teleport mid-fade too. */
	bool bTeleportPhotos = false;

	/** -MapTeleport=X,Y[;X,Y...]: the scripted teleports, the next one to run, and -MapTeleportGap (seconds after the
	 *  previous confirm; < 0: one second after the previous teleport's result). */
	TArray<FVector2D> ScriptedTeleports;
	int32 NextScriptedTeleport = 0;
	float ScriptedTeleportGap = -1.f;
	void RunNextScriptedTeleport();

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
