#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Character.h"
#include "InputActionValue.h"
#include "WildernessCharacter.generated.h"

class UCameraComponent;
class UInputAction;
class UInputMappingContext;

/**
 * First-person explorer: walk / sprint / jump / swim, plus a photo mode with
 * zoom, autofocus depth of field, aperture control and a PNG shutter.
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

protected:
	virtual void BeginPlay() override;
	virtual void SetupPlayerInputComponent(UInputComponent* PlayerInputComponent) override;
	virtual void NotifyControllerChanged() override;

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

	/** Ground (Z, cm) below Location, or NAN if nothing is there yet; OutWhat names what was hit. */
	double GroundBelow(const FVector& Location, FString& OutWhat) const;

	void UpdateFocus();
	void UpdateUnderwater();
	void ApplyDepthOfField();
	void DrawOverlay() const;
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

	/** -AutoPhoto: take one photo after a delay, then quit (smoke test). */
	FTimerHandle AutoPhotoTimer;
	FTimerHandle AutoQuitTimer;
	/** -AutoPhoto ignores move and look input, so a mouse over the window can't spoil the scripted view. */
	bool bAutoPhoto = false;

	/** -MeasureFps=Seconds (with -AutoPhoto): log the frame rate over that many seconds before the photo. */
	void StartFpsMeasure();
	void FinishFpsMeasure();
	FTimerHandle FpsMeasureTimer;
	float FpsMeasureSeconds = 0.f;
	double FpsMeasureStart = -1.0;
	TArray<float> FpsFrameTimes;
};
