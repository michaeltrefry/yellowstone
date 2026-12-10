#include "WildernessCharacter.h"

#include "Camera/CameraComponent.h"
#include "Components/CapsuleComponent.h"
#include "EnhancedInputComponent.h"
#include "EnhancedInputSubsystems.h"
#include "Engine/Engine.h"
#include "Engine/LocalPlayer.h"
#include "GameFramework/CharacterMovementComponent.h"
#include "GameFramework/Volume.h"
#include "GameFramework/PlayerController.h"
#include "HAL/FileManager.h"
#include "HAL/PlatformMisc.h"
#include "InputAction.h"
#include "InputMappingContext.h"
#include "InputModifiers.h"
#include "Misc/App.h"
#include "Misc/CommandLine.h"
#include "Misc/DateTime.h"
#include "Misc/Paths.h"
#include "TimerManager.h"
#include "UnrealClient.h"
#include "WildernessGroundCoverCheck.h"
#include "WildernessLake.h"
#include "WildernessMovementComponent.h"
#include "WorldPartition/WorldPartition.h"
#include "WorldPartition/WorldPartitionRuntimeCell.h"
#include "WorldPartition/WorldPartitionSubsystem.h"

namespace
{
	const float FStops[] = { 1.4f, 2.0f, 2.8f, 4.0f, 5.6f, 8.0f, 11.0f, 16.0f, 22.0f };
	constexpr int32 NumFStops = UE_ARRAY_COUNT(FStops);

	// Stable keys so the overlay lines replace themselves instead of stacking.
	constexpr int32 OverlayKeyPhoto = 0x5711;
	constexpr int32 OverlayKeyHelp = 0x5712;
	constexpr int32 OverlayKeySaved = 0x5713;

	UInputAction* MakeAction(UObject* Outer, const TCHAR* Name, EInputActionValueType Type)
	{
		UInputAction* Action = NewObject<UInputAction>(Outer, Name);
		Action->ValueType = Type;
		return Action;
	}

	void AddNegate(UObject* Outer, FEnhancedActionKeyMapping& Mapping, bool bX, bool bY)
	{
		UInputModifierNegate* Negate = NewObject<UInputModifierNegate>(Outer);
		Negate->bX = bX;
		Negate->bY = bY;
		Negate->bZ = false;
		Mapping.Modifiers.Add(Negate);
	}

	void AddSwizzle(UObject* Outer, FEnhancedActionKeyMapping& Mapping)
	{
		UInputModifierSwizzleAxis* Swizzle = NewObject<UInputModifierSwizzleAxis>(Outer);
		Swizzle->Order = EInputAxisSwizzle::YXZ;
		Mapping.Modifiers.Add(Swizzle);
	}
}

AWildernessCharacter::AWildernessCharacter(const FObjectInitializer& ObjectInitializer)
	: Super(ObjectInitializer.SetDefaultSubobjectClass<UWildernessMovementComponent>(ACharacter::CharacterMovementComponentName))
{
	PrimaryActorTick.bCanEverTick = true;

	GetCapsuleComponent()->InitCapsuleSize(40.f, 92.f);

	Camera = CreateDefaultSubobject<UCameraComponent>(TEXT("Camera"));
	Camera->SetupAttachment(GetCapsuleComponent());
	Camera->SetRelativeLocation(FVector(0.f, 0.f, 70.f));
	Camera->bUsePawnControlRotation = true;
	Camera->SetFieldOfView(DefaultFOV);

	bUseControllerRotationYaw = true;
	bUseControllerRotationPitch = false;
	bUseControllerRotationRoll = false;

	UCharacterMovementComponent* Movement = GetCharacterMovement();
	Movement->MaxWalkSpeed = WalkSpeed;
	Movement->MaxSwimSpeed = 350.f;
	Movement->JumpZVelocity = 480.f;
	Movement->AirControl = 0.35f;
	Movement->MaxStepHeight = 55.f;
	Movement->SetWalkableFloorAngle(50.f);
	Movement->BrakingDecelerationWalking = 1600.f;
}

void AWildernessCharacter::BeginPlay()
{
	Super::BeginPlay();

	TargetFOV = DefaultFOV;
	GetCharacterMovement()->MaxWalkSpeed = WalkSpeed;

	// -ViewFrom=X,Y,Z,Pitch,Yaw: hover at a fixed viewpoint (for automated photo checks).
	FString ViewFrom;
	TArray<FString> Parts;
	if (FParse::Value(FCommandLine::Get(), TEXT("ViewFrom="), ViewFrom, false) &&
		ViewFrom.ParseIntoArray(Parts, TEXT(","), true) == 5)
	{
		const FRotator View(FCString::Atof(*Parts[3]), FCString::Atof(*Parts[4]), 0.f);
		// Possession copies the pawn's rotation into the control rotation, so this
		// works whether or not the controller is attached yet.
		SetActorLocationAndRotation(
			FVector(FCString::Atod(*Parts[0]), FCString::Atod(*Parts[1]), FCString::Atod(*Parts[2])), View);
		if (AController* C = GetController())
		{
			C->SetControlRotation(View);
		}
		bAwaitingGround = false;
		bAwaitingView = true;
		// -ViewDrop: fall from there instead (e.g. into a lake, to check swimming).
		ViewMovementMode = FParse::Param(FCommandLine::Get(), TEXT("ViewDrop")) ? MOVE_Falling : MOVE_Flying;
		// -ViewWalk=Seconds (with -ViewDrop): once landed, walk forward for that long (backwards if negative).
		FParse::Value(FCommandLine::Get(), TEXT("ViewWalk="), ViewWalkSeconds);
	}
	else
	{
		bAwaitingGround = true;
	}
	// Don't fall (or fly) until the world around the spawn point has streamed in (Tick).
	// Overrides, e.g. to test the timeout: a radius past the loading range never completes.
	FParse::Value(FCommandLine::Get(), TEXT("SpawnWaitTimeout="), SpawnStreamingTimeout);
	FParse::Value(FCommandLine::Get(), TEXT("SpawnStreamingRadius="), SpawnStreamingRadius);
	GetCharacterMovement()->SetMovementMode(MOVE_None);
	StreamingWaitStart = GetWorld()->GetTimeSeconds();
	UE_LOG(LogTemp, Display, TEXT("Wilderness: spawn at %s (Z=%.0f); streaming query for the cells within %.0f m at BeginPlay: %s; holding until it completes (timeout %.1f s)"),
		*GetActorLocation().ToString(), GetActorLocation().Z, SpawnStreamingRadius / 100.f,
		IsWorldLoadedAround(GetActorLocation()) ? TEXT("complete") : TEXT("incomplete"), SpawnStreamingTimeout);

	if (GEngine && IsLocallyControlled())
	{
		GEngine->AddOnScreenDebugMessage(OverlayKeyHelp, 10.f, FColor::White,
			TEXT("WASD move   Mouse look   Shift sprint   Space jump   P photo mode   Left click take photo"));
	}

	if (FParse::Param(FCommandLine::Get(), TEXT("AutoPhoto")))
	{
		float Delay = 12.f;
		FParse::Value(FCommandLine::Get(), TEXT("AutoPhotoDelay="), Delay);
		bAutoPhoto = true;
		// -MeasureFps=Seconds: after the delay, measure the frame rate for that long, then take the photo.
		FParse::Value(FCommandLine::Get(), TEXT("MeasureFps="), FpsMeasureSeconds);
		FpsMeasureSeconds = FMath::Max(FpsMeasureSeconds, 0.f);
		if (FpsMeasureSeconds > 0.f)
		{
			GetWorldTimerManager().SetTimer(FpsMeasureTimer, this, &AWildernessCharacter::StartFpsMeasure, Delay, false);
		}
		const float ShotAt = Delay + FpsMeasureSeconds;
		GetWorldTimerManager().SetTimer(AutoPhotoTimer, this, &AWildernessCharacter::Shutter, ShotAt, false);
		GetWorldTimerManager().SetTimer(AutoQuitTimer, FTimerDelegate::CreateLambda([]()
		{
			FPlatformMisc::RequestExit(false, TEXT("AutoPhoto"));
		}), ShotAt + 4.f, false);
	}
}

void AWildernessCharacter::EnsureInputAssets()
{
	if (Mapping)
	{
		return;
	}

	MoveAction = MakeAction(this, TEXT("IA_Move"), EInputActionValueType::Axis2D);
	LookAction = MakeAction(this, TEXT("IA_Look"), EInputActionValueType::Axis2D);
	JumpAction = MakeAction(this, TEXT("IA_Jump"), EInputActionValueType::Boolean);
	SprintAction = MakeAction(this, TEXT("IA_Sprint"), EInputActionValueType::Boolean);
	PhotoModeAction = MakeAction(this, TEXT("IA_PhotoMode"), EInputActionValueType::Boolean);
	ZoomAction = MakeAction(this, TEXT("IA_Zoom"), EInputActionValueType::Axis1D);
	ShutterAction = MakeAction(this, TEXT("IA_Shutter"), EInputActionValueType::Boolean);
	ApertureWiderAction = MakeAction(this, TEXT("IA_ApertureWider"), EInputActionValueType::Boolean);
	ApertureNarrowerAction = MakeAction(this, TEXT("IA_ApertureNarrower"), EInputActionValueType::Boolean);
	AutofocusAction = MakeAction(this, TEXT("IA_Autofocus"), EInputActionValueType::Boolean);

	Mapping = NewObject<UInputMappingContext>(this, TEXT("IMC_Explorer"));

	// WASD -> 2D move vector (X = right, Y = forward).
	AddSwizzle(this, Mapping->MapKey(MoveAction, EKeys::W));
	{
		FEnhancedActionKeyMapping& S = Mapping->MapKey(MoveAction, EKeys::S);
		AddSwizzle(this, S);
		AddNegate(this, S, true, true);
	}
	AddNegate(this, Mapping->MapKey(MoveAction, EKeys::A), true, false);
	Mapping->MapKey(MoveAction, EKeys::D);

	AddNegate(this, Mapping->MapKey(LookAction, EKeys::Mouse2D), false, true);

	// Gamepad.
	Mapping->MapKey(MoveAction, EKeys::Gamepad_Left2D);
	AddNegate(this, Mapping->MapKey(LookAction, EKeys::Gamepad_Right2D), false, true);
	Mapping->MapKey(JumpAction, EKeys::Gamepad_FaceButton_Bottom);
	Mapping->MapKey(SprintAction, EKeys::Gamepad_LeftThumbstick);
	Mapping->MapKey(ShutterAction, EKeys::Gamepad_RightTrigger);
	Mapping->MapKey(PhotoModeAction, EKeys::Gamepad_Special_Right);

	Mapping->MapKey(JumpAction, EKeys::SpaceBar);
	Mapping->MapKey(SprintAction, EKeys::LeftShift);
	Mapping->MapKey(PhotoModeAction, EKeys::P);
	Mapping->MapKey(ZoomAction, EKeys::MouseWheelAxis);
	Mapping->MapKey(ShutterAction, EKeys::LeftMouseButton);
	Mapping->MapKey(ShutterAction, EKeys::Enter);
	Mapping->MapKey(ApertureWiderAction, EKeys::LeftBracket);
	Mapping->MapKey(ApertureNarrowerAction, EKeys::RightBracket);
	Mapping->MapKey(AutofocusAction, EKeys::F);
}

void AWildernessCharacter::NotifyControllerChanged()
{
	Super::NotifyControllerChanged();

	EnsureInputAssets();
	if (const APlayerController* PC = Cast<APlayerController>(Controller))
	{
		if (UEnhancedInputLocalPlayerSubsystem* Subsystem =
				ULocalPlayer::GetSubsystem<UEnhancedInputLocalPlayerSubsystem>(PC->GetLocalPlayer()))
		{
			Subsystem->AddMappingContext(Mapping, 0);
		}
	}
}

void AWildernessCharacter::SetupPlayerInputComponent(UInputComponent* PlayerInputComponent)
{
	Super::SetupPlayerInputComponent(PlayerInputComponent);

	EnsureInputAssets();
	UEnhancedInputComponent* Input = CastChecked<UEnhancedInputComponent>(PlayerInputComponent);

	Input->BindAction(MoveAction, ETriggerEvent::Triggered, this, &AWildernessCharacter::Move);
	Input->BindAction(LookAction, ETriggerEvent::Triggered, this, &AWildernessCharacter::Look);
	Input->BindAction(JumpAction, ETriggerEvent::Started, this, &ACharacter::Jump);
	Input->BindAction(JumpAction, ETriggerEvent::Completed, this, &ACharacter::StopJumping);
	Input->BindAction(SprintAction, ETriggerEvent::Started, this, &AWildernessCharacter::StartSprint);
	Input->BindAction(SprintAction, ETriggerEvent::Completed, this, &AWildernessCharacter::StopSprint);
	Input->BindAction(PhotoModeAction, ETriggerEvent::Started, this, &AWildernessCharacter::TogglePhotoMode);
	Input->BindAction(ZoomAction, ETriggerEvent::Triggered, this, &AWildernessCharacter::Zoom);
	Input->BindAction(ShutterAction, ETriggerEvent::Started, this, &AWildernessCharacter::Shutter);
	Input->BindAction(ApertureWiderAction, ETriggerEvent::Started, this, &AWildernessCharacter::ApertureWider);
	Input->BindAction(ApertureNarrowerAction, ETriggerEvent::Started, this, &AWildernessCharacter::ApertureNarrower);
	Input->BindAction(AutofocusAction, ETriggerEvent::Started, this, &AWildernessCharacter::ToggleAutofocus);
}

void AWildernessCharacter::Move(const FInputActionValue& Value)
{
	if (bPhotoMode || bAutoPhoto)
	{
		return; // Tripod: the camera stays put while composing.
	}
	const FVector2D Axis = Value.Get<FVector2D>();
	AddMovementInput(GetActorForwardVector(), Axis.Y);
	AddMovementInput(GetActorRightVector(), Axis.X);
}

void AWildernessCharacter::Look(const FInputActionValue& Value)
{
	if (bAutoPhoto)
	{
		return;
	}
	FVector2D Axis = Value.Get<FVector2D>();
	// Slow the look down as the lens zooms in so framing stays controllable.
	Axis *= Camera->FieldOfView / DefaultFOV;
	AddControllerYawInput(Axis.X);
	AddControllerPitchInput(Axis.Y);
}

void AWildernessCharacter::StartSprint()
{
	GetCharacterMovement()->MaxWalkSpeed = SprintSpeed;
}

void AWildernessCharacter::StopSprint()
{
	GetCharacterMovement()->MaxWalkSpeed = WalkSpeed;
}

void AWildernessCharacter::TogglePhotoMode()
{
	bPhotoMode = !bPhotoMode;
	TargetFOV = bPhotoMode ? FMath::Min(Camera->FieldOfView, 60.f) : DefaultFOV;
	if (bPhotoMode)
	{
		GetCharacterMovement()->StopMovementImmediately();
	}
	else if (GEngine)
	{
		GEngine->RemoveOnScreenDebugMessage(OverlayKeyPhoto);
	}
	ApplyDepthOfField();
}

void AWildernessCharacter::Zoom(const FInputActionValue& Value)
{
	if (!bPhotoMode)
	{
		return;
	}
	// Multiplicative so each wheel notch feels like the same "stop" of zoom.
	const float Notch = Value.Get<float>();
	TargetFOV = FMath::Clamp(TargetFOV * FMath::Pow(0.9f, Notch), MinPhotoFOV, MaxPhotoFOV);
}

void AWildernessCharacter::ApertureWider()
{
	if (bPhotoMode)
	{
		FStopIndex = FMath::Max(FStopIndex - 1, 0);
		ApplyDepthOfField();
	}
}

void AWildernessCharacter::ApertureNarrower()
{
	if (bPhotoMode)
	{
		FStopIndex = FMath::Min(FStopIndex + 1, NumFStops - 1);
		ApplyDepthOfField();
	}
}

void AWildernessCharacter::ToggleAutofocus()
{
	if (bPhotoMode)
	{
		bAutofocus = !bAutofocus;
	}
}

void AWildernessCharacter::Shutter()
{
	if (PendingShotFrames >= 0)
	{
		return;
	}
	if (GEngine)
	{
		GEngine->RemoveOnScreenDebugMessage(OverlayKeyPhoto);
		GEngine->RemoveOnScreenDebugMessage(OverlayKeyHelp);
		GEngine->RemoveOnScreenDebugMessage(OverlayKeySaved);
	}
	// -GroundCoverCheck (WILD-5): check the landscape grass grown around the camera by now.
	if (bAutoPhoto && FParse::Param(FCommandLine::Get(), TEXT("GroundCoverCheck")))
	{
		WildernessRunGroundCoverCheck(GetWorld(), this);
	}
	// Give the overlay two frames to disappear before the capture frame.
	PendingShotFrames = 2;
}

FString AWildernessCharacter::PhotoDirectory() const
{
	// Windows: %USERPROFILE%\Pictures; Mac and Linux: ~/Pictures.
	FString Profile = FPlatformMisc::GetEnvironmentVariable(TEXT("USERPROFILE"));
	if (Profile.IsEmpty())
	{
		Profile = FPlatformMisc::GetEnvironmentVariable(TEXT("HOME"));
	}
	if (!Profile.IsEmpty())
	{
		return FPaths::Combine(Profile, TEXT("Pictures"), TEXT("Wilderness"));
	}
	return FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("Photos"));
}

void AWildernessCharacter::CapturePhoto()
{
	const FString Dir = PhotoDirectory();
	IFileManager::Get().MakeDirectory(*Dir, true);
	LastPhotoPath = FPaths::Combine(Dir, FString::Printf(TEXT("Wilderness_%s.png"),
		*FDateTime::Now().ToString(TEXT("%Y%m%d_%H%M%S_%s"))));
	FScreenshotRequest::RequestScreenshot(LastPhotoPath, false, false);
	UE_LOG(LogTemp, Display, TEXT("Wilderness photo: %s at %s facing %s, FOV %.1f, %s"), *LastPhotoPath,
		*Camera->GetComponentLocation().ToString(), *Camera->GetComponentRotation().ToString(), Camera->FieldOfView,
		*GetCharacterMovement()->GetMovementName());
	PhotoSavedMessageUntil = GetWorld()->GetTimeSeconds() + 2.5f;
}

bool AWildernessCharacter::IsWorldLoadedAround(const FVector& Location) const
{
	const UWorld* World = GetWorld();
	const UWorldPartition* WorldPartition = World->GetWorldPartition();
	const UWorldPartitionSubsystem* Streaming = World->GetSubsystem<UWorldPartitionSubsystem>();
	if (!WorldPartition || !WorldPartition->IsStreamingEnabled() || !Streaming)
	{
		return true;
	}
	FWorldPartitionStreamingQuerySource Query(Location);
	Query.bUseGridLoadingRange = false;
	Query.Radius = SpawnStreamingRadius;
	return Streaming->IsStreamingCompleted(EWorldPartitionRuntimeCellState::Activated, {Query}, false);
}

bool AWildernessCharacter::IsReadyToMove(const FVector& Location)
{
	if (bStreamingTimedOut || IsWorldLoadedAround(Location))
	{
		return true;
	}
	const double Waited = GetWorld()->GetTimeSeconds() - StreamingWaitStart;
	if (Waited < SpawnStreamingTimeout)
	{
		return false;
	}
	bStreamingTimedOut = true;
	UE_LOG(LogTemp, Warning, TEXT("Wilderness: the cells within %.0f m of %s were not all activated after %.1f s; falling back to the ground trace alone"),
		SpawnStreamingRadius / 100.f, *Location.ToString(), Waited);
	return true;
}

double AWildernessCharacter::GroundBelow(const FVector& Location, FString& OutWhat) const
{
	// Search the whole column so a player who fell below the terrain lands back on top.
	const FVector Top(Location.X, Location.Y, 1000000.0);
	const FVector Bottom(Location.X, Location.Y, -1000000.0);
	FCollisionQueryParams Params(SCENE_QUERY_STAT(SettleOnGround), false, this);
	FHitResult Hit;
	// Look through blocking volumes (the map-edge walls, WILD-18): they are not ground.
	for (int32 Tries = 0;; ++Tries)
	{
		if (!GetWorld()->LineTraceSingleByObjectType(Hit, Top, Bottom, FCollisionObjectQueryParams(ECC_WorldStatic), Params))
		{
			return NAN;
		}
		if (Tries >= 8 || !Cast<AVolume>(Hit.GetActor()))
		{
			break;
		}
		Params.AddIgnoredActor(Hit.GetActor());
	}
	OutWhat = Hit.GetActor() ? Hit.GetActor()->GetActorNameOrLabel() : FString(TEXT("?"));
	return Hit.ImpactPoint.Z;
}

void AWildernessCharacter::SettleOnGround()
{
	const FVector Loc = GetActorLocation();
	FString What;
	const double GroundZ = IsReadyToMove(Loc) ? GroundBelow(Loc, What) : NAN;
	if (FMath::IsNaN(GroundZ))
	{
		if (GEngine)
		{
			// Shown until the next check (StreamingCheckInterval).
			GEngine->AddOnScreenDebugMessage(OverlayKeySaved, 0.2f, FColor::White, TEXT("Loading terrain..."));
		}
		return;
	}
	const float HalfHeight = GetCapsuleComponent()->GetScaledCapsuleHalfHeight();
	SetActorLocation(FVector(Loc.X, Loc.Y, GroundZ + HalfHeight + 5.0), false, nullptr, ETeleportType::TeleportPhysics);
	GetCharacterMovement()->SetMovementMode(MOVE_Walking);
	bAwaitingGround = false;
	UE_LOG(LogTemp, Display, TEXT("Wilderness: spawn Z=%.0f, ground hit Z=%.0f (%s) after %.1f s of streaming; settled at %s"),
		Loc.Z, GroundZ, *What, GetWorld()->GetTimeSeconds() - StreamingWaitStart, *GetActorLocation().ToString());
}

void AWildernessCharacter::UpdateFocus()
{
	if (!bPhotoMode || !bAutofocus)
	{
		return;
	}
	const FVector Start = Camera->GetComponentLocation();
	const FVector End = Start + Camera->GetForwardVector() * 2000000.f; // 20 km
	FCollisionQueryParams Params(SCENE_QUERY_STAT(PhotoAutofocus), true, this);
	FHitResult Hit;
	const float Target = GetWorld()->LineTraceSingleByChannel(Hit, Start, End, ECC_Visibility, Params)
		? Hit.Distance
		: 2000000.f;
	// Ease focus like a real lens instead of snapping.
	FocusDistanceCm = FMath::FInterpTo(FocusDistanceCm, Target, GetWorld()->GetDeltaSeconds(), 8.f);
	ApplyDepthOfField();
}

void AWildernessCharacter::UpdateUnderwater()
{
	const UWildernessMovementComponent* Movement = Cast<UWildernessMovementComponent>(GetCharacterMovement());
	const bool bUnder = Movement && Movement->IsEyeUnderwater(Camera->GetRelativeLocation().Z);
	if (bUnder == bEyeUnderwater)
	{
		return;
	}
	bEyeUnderwater = bUnder;
	// A lake with its own surface mesh doesn't draw that surface from below, so hide it
	// with a murky green-blue tint and a tight vignette. Water-plugin lakes (whose swim
	// area has no mesh) draw it and add their own underwater post process.
	const AWildernessLake* Lake = Movement ? Movement->GetCurrentLake() : nullptr;
	const bool bTint = bUnder && Lake && Lake->GetSurface()->GetStaticMesh();
	FPostProcessSettings& PP = Camera->PostProcessSettings;
	PP.bOverride_SceneColorTint = bTint;
	PP.SceneColorTint = FLinearColor(0.25f, 0.55f, 0.6f);
	PP.bOverride_VignetteIntensity = bTint;
	PP.VignetteIntensity = 1.2f;
}

void AWildernessCharacter::ApplyDepthOfField()
{
	FPostProcessSettings& PP = Camera->PostProcessSettings;
	PP.bOverride_DepthOfFieldFocalDistance = bPhotoMode;
	PP.bOverride_DepthOfFieldFstop = bPhotoMode;
	PP.DepthOfFieldFocalDistance = FocusDistanceCm;
	PP.DepthOfFieldFstop = FStops[FStopIndex];
}

void AWildernessCharacter::DrawOverlay() const
{
	if (!GEngine || PendingShotFrames >= 0)
	{
		return;
	}
	if (bPhotoMode)
	{
		// Equivalent full-frame focal length, which photographers read more easily than FOV.
		const float FocalMm = 18.f / FMath::Tan(FMath::DegreesToRadians(Camera->FieldOfView * 0.5f));
		GEngine->AddOnScreenDebugMessage(OverlayKeyPhoto, 0.f, FColor(255, 220, 120),
			FString::Printf(TEXT("PHOTO MODE   %.0f mm   f/%.1f   focus %.1f m %s   |   wheel zoom   [ ] aperture   F autofocus   click shutter   P exit"),
				FocalMm, FStops[FStopIndex], FocusDistanceCm / 100.f, bAutofocus ? TEXT("(auto)") : TEXT("(locked)")));
	}
	if (GetWorld()->GetTimeSeconds() < PhotoSavedMessageUntil)
	{
		GEngine->AddOnScreenDebugMessage(OverlayKeySaved, 0.f, FColor::Green,
			FString::Printf(TEXT("Saved %s"), *LastPhotoPath));
	}
}

void AWildernessCharacter::StartFpsMeasure()
{
	FpsFrameTimes.Reset();
	FpsMeasureStart = FPlatformTime::Seconds();
}

void AWildernessCharacter::FinishFpsMeasure()
{
	const double Elapsed = FPlatformTime::Seconds() - FpsMeasureStart;
	FpsMeasureStart = -1.0;
	if (FpsFrameTimes.Num() == 0 || Elapsed <= 0.0)
	{
		UE_LOG(LogTemp, Warning, TEXT("Wilderness fps: no frames measured"));
		return;
	}
	// Real (undilated) frame times. "1% low" is the frame rate of the 99th-percentile frame time.
	TArray<float> Sorted = FpsFrameTimes;
	Sorted.Sort();
	const float P99 = Sorted[FMath::Min(Sorted.Num() - 1, FMath::FloorToInt32(Sorted.Num() * 0.99f))];
	UE_LOG(LogTemp, Display, TEXT("Wilderness fps: average %.1f, 1%% low %.1f, worst frame %.1f ms, %d frames in %.1f s"),
		FpsFrameTimes.Num() / Elapsed, 1.f / P99, Sorted.Last() * 1000.f, FpsFrameTimes.Num(), Elapsed);
}

void AWildernessCharacter::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);

	if (FpsMeasureStart >= 0.0)
	{
		FpsFrameTimes.Add(FApp::GetDeltaTime());
		if (FPlatformTime::Seconds() - FpsMeasureStart >= FpsMeasureSeconds)
		{
			FinishFpsMeasure();
		}
	}

	if (!bAwaitingGround && GetActorLocation().Z < FellOutOfWorldZ)
	{
		UE_LOG(LogTemp, Warning, TEXT("Wilderness: fell out of the world at %s"), *GetActorLocation().ToString());
		bAwaitingGround = true;
		GetCharacterMovement()->SetMovementMode(MOVE_None);
		StreamingWaitStart = GetWorld()->GetTimeSeconds();
		NextStreamingCheck = 0.0;
		bStreamingTimedOut = false;
	}
	const double Now = GetWorld()->GetTimeSeconds();
	if ((bAwaitingGround || bAwaitingView) && Now >= NextStreamingCheck)
	{
		NextStreamingCheck = Now + StreamingCheckInterval;
		if (bAwaitingGround)
		{
			SettleOnGround();
		}
		else if (IsReadyToMove(GetActorLocation()))
		{
			bAwaitingView = false;
			GetCharacterMovement()->SetMovementMode(ViewMovementMode);
			FString What;
			const double GroundZ = GroundBelow(GetActorLocation(), What);
			UE_LOG(LogTemp, Display, TEXT("Wilderness: view Z=%.0f, ground hit Z=%.0f (%s) after %.1f s of streaming"),
				GetActorLocation().Z, GroundZ, *What, Now - StreamingWaitStart);
		}
	}

	if (ViewWalkSeconds != 0.f && GetCharacterMovement()->IsMovingOnGround())
	{
		if (ViewWalkUntil < 0.0)
		{
			ViewWalkUntil = Now + FMath::Abs(ViewWalkSeconds);
		}
		if (Now < ViewWalkUntil)
		{
			AddMovementInput(FRotator(0.f, GetControlRotation().Yaw, 0.f).Vector() * FMath::Sign(ViewWalkSeconds));
		}
	}

	if (!FMath::IsNearlyEqual(Camera->FieldOfView, TargetFOV, 0.01f))
	{
		Camera->SetFieldOfView(FMath::FInterpTo(Camera->FieldOfView, TargetFOV, DeltaSeconds, 10.f));
	}

	UpdateFocus();
	UpdateUnderwater();

	if (PendingShotFrames > 0)
	{
		--PendingShotFrames;
	}
	else if (PendingShotFrames == 0)
	{
		PendingShotFrames = -1;
		CapturePhoto();
	}

	DrawOverlay();
}
