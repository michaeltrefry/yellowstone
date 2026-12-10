#include "WildernessCharacter.h"

#include "Camera/CameraComponent.h"
#include "Components/CapsuleComponent.h"
#include "EnhancedInputComponent.h"
#include "EnhancedInputSubsystems.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Engine/LocalPlayer.h"
#include "Engine/OverlapResult.h"
#include "Framework/Application/SlateApplication.h"
#include "Framework/Application/SlateUser.h"
#include "GameFramework/CharacterMovementComponent.h"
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
#include "SWildernessMap.h"
#include "UnrealClient.h"
#include "WildernessGroundCoverCheck.h"
#include "WildernessLake.h"
#include "WildernessMapData.h"
#include "WildernessMapInputTest.h"
#include "WildernessMovementComponent.h"
#include "WildernessNatureCollision.h"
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

	const TCHAR* MapDataPath = TEXT("/Game/Terrain/DA_TetonMap.DA_TetonMap");

	/** Seconds after a teleport to log where the player ended up. */
	constexpr float TeleportResultDelay = 3.f;

	/** FindLanding's rings: 1 m apart (and samples 1 m apart on each) out to 20 m, then 2.5 m. */
	constexpr double LandingRingStepNear = 100.0;
	constexpr double LandingRingStepFar = 250.0;
	constexpr double LandingNearRadius = 2000.0;

	/** A hit on a nature cell (WILD-6): its only collision is the hidden trunk and rock colliders. */
	bool IsNatureHit(const FHitResult& Hit)
	{
		const AActor* Actor = Hit.GetActor();
		return Actor && Actor->FindComponentByClass<UWildernessNatureCollision>() != nullptr;
	}

	/**
	 * Run a downward query, ignoring nature cells: a trunk collider is 4 m tall, so a query from above that
	 * stops on one would put the player in the canopy (and a rock's top is not ground to land on either;
	 * the caller checks for overlap with them instead). Each nature cell hit is ignored and the query repeated.
	 */
	bool QueryIgnoringNature(FCollisionQueryParams& Params, FHitResult& Hit,
		TFunctionRef<bool(const FCollisionQueryParams&, FHitResult&)> Query)
	{
		for (int32 Attempt = 0; Attempt < 8; ++Attempt)
		{
			if (!Query(Params, Hit))
			{
				return false;
			}
			if (!IsNatureHit(Hit))
			{
				return true;
			}
			Params.AddIgnoredActor(Hit.GetActor());
		}
		return false;
	}

	FString ActorName(const FHitResult& Hit)
	{
		return Hit.GetActor() ? Hit.GetActor()->GetActorNameOrLabel() : FString(TEXT("?"));
	}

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
	// Tick also while the map pauses the game: the -AutoPhoto timing and the shutter run in Tick.
	// Tick does nothing else while paused.
	PrimaryActorTick.bTickEvenWhenPaused = true;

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
			TEXT("WASD move   Mouse look   Shift sprint   Space jump   P photo mode   Left click take photo   M map"));
	}

	MapData = LoadObject<UWildernessMapData>(nullptr, MapDataPath);
	if (!MapData)
	{
		UE_LOG(LogTemp, Warning, TEXT("Wilderness: no map data at %s; the map (M) is off (run Tools/import_map.sh)"), MapDataPath);
	}

#if !UE_BUILD_SHIPPING
	// Test hooks (WILD-19), not in shipping builds.
	bTeleportTraceMiss = FParse::Param(FCommandLine::Get(), TEXT("TeleportTraceMiss"));

	// -MapOpen=Seconds: open the map then (with -AutoPhoto at a later delay, the photo shows it).
	float MapOpenAt = -1.f;
	if (FParse::Value(FCommandLine::Get(), TEXT("MapOpen="), MapOpenAt) && MapOpenAt >= 0.f)
	{
		FTimerHandle Timer;
		GetWorldTimerManager().SetTimer(Timer, this, &AWildernessCharacter::OpenMap, FMath::Max(MapOpenAt, 0.01f), false);
	}
	// -MapTeleport=X,Y (world cm): at -MapTeleportAt=Seconds (default 8) open the map, put its cursor on
	// that point and confirm, as a click or the gamepad's confirm button does. With -MapInputTest=mouse or
	// =gamepad the point is reached through simulated key, mouse and stick input instead.
	FString MapTeleport;
	TArray<FString> XY;
	const bool bMapTeleport = FParse::Value(FCommandLine::Get(), TEXT("MapTeleport="), MapTeleport, false);
	// Plain numbers only (IsNumeric: a sign, digits, one point), so "12x" is refused rather than read as 12.
	if (bMapTeleport && (MapTeleport.ParseIntoArray(XY, TEXT(","), true) != 2 || !XY[0].TrimStartAndEnd().IsNumeric() ||
		!XY[1].TrimStartAndEnd().IsNumeric()))
	{
		UE_LOG(LogTemp, Error, TEXT("Wilderness: -MapTeleport=%s is not two numbers X,Y (world cm); no teleport"), *MapTeleport);
	}
	else if (bMapTeleport)
	{
		const FVector2D Target(FCString::Atod(*XY[0].TrimStartAndEnd()), FCString::Atod(*XY[1].TrimStartAndEnd()));
		float At = 8.f;
		FParse::Value(FCommandLine::Get(), TEXT("MapTeleportAt="), At);
		FString InputTest;
		FParse::Value(FCommandLine::Get(), TEXT("MapInputTest="), InputTest);
		FTimerHandle Timer;
		GetWorldTimerManager().SetTimer(Timer, FTimerDelegate::CreateWeakLambda(this, [this, Target, InputTest]()
		{
			if (!InputTest.IsEmpty())
			{
				WildernessRunMapInputTest(this, InputTest, Target);
				return;
			}
			OpenMap();
			if (MapWidget)
			{
				MapWidget->SetCursorWorld(Target);
				MapWidget->Confirm(TEXT("script"));
			}
		}), FMath::Max(At, 0.01f), false);
	}
#endif

	if (FParse::Param(FCommandLine::Get(), TEXT("AutoPhoto")))
	{
		float Delay = 12.f;
		FParse::Value(FCommandLine::Get(), TEXT("AutoPhotoDelay="), Delay);
		bAutoPhoto = true;
		// -MeasureFps=Seconds: after the delay, measure the frame rate for that long, then take the photo.
		FParse::Value(FCommandLine::Get(), TEXT("MeasureFps="), FpsMeasureSeconds);
		FpsMeasureSeconds = FMath::Max(FpsMeasureSeconds, 0.f);
		const double Now = GetWorld()->GetUnpausedTimeSeconds();
		if (FpsMeasureSeconds > 0.f)
		{
			FpsMeasureAt = Now + Delay;
		}
		const double ShotAt = Now + Delay + FpsMeasureSeconds;
		AutoPhotoAt = ShotAt;
		AutoQuitAt = ShotAt + 4.0;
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
	MapAction = MakeAction(this, TEXT("IA_Map"), EInputActionValueType::Boolean);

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
	// The View / Back / Share button (left of the face buttons). While the map is open it has the focus
	// and handles its own keys (SWildernessMap::OnKeyDown), including this one to close it.
	Mapping->MapKey(MapAction, EKeys::Gamepad_Special_Left);
	Mapping->MapKey(MapAction, EKeys::M);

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
	Input->BindAction(JumpAction, ETriggerEvent::Started, this, &AWildernessCharacter::JumpPressed);
	Input->BindAction(JumpAction, ETriggerEvent::Completed, this, &ACharacter::StopJumping);
	Input->BindAction(SprintAction, ETriggerEvent::Started, this, &AWildernessCharacter::StartSprint);
	Input->BindAction(SprintAction, ETriggerEvent::Completed, this, &AWildernessCharacter::StopSprint);
	Input->BindAction(PhotoModeAction, ETriggerEvent::Started, this, &AWildernessCharacter::TogglePhotoMode);
	Input->BindAction(ZoomAction, ETriggerEvent::Triggered, this, &AWildernessCharacter::Zoom);
	Input->BindAction(ShutterAction, ETriggerEvent::Started, this, &AWildernessCharacter::ShutterPressed);
	Input->BindAction(ApertureWiderAction, ETriggerEvent::Started, this, &AWildernessCharacter::ApertureWider);
	Input->BindAction(ApertureNarrowerAction, ETriggerEvent::Started, this, &AWildernessCharacter::ApertureNarrower);
	Input->BindAction(AutofocusAction, ETriggerEvent::Started, this, &AWildernessCharacter::ToggleAutofocus);
	Input->BindAction(MapAction, ETriggerEvent::Started, this, &AWildernessCharacter::ToggleMap);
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

void AWildernessCharacter::JumpPressed()
{
	++GameplayPresses;
	Jump();
}

void AWildernessCharacter::ShutterPressed()
{
	++GameplayPresses;
	Shutter();
}

void AWildernessCharacter::TogglePhotoMode()
{
	++GameplayPresses;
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
	// With the map open the photo is of the map, so it keeps the UI.
	FScreenshotRequest::RequestScreenshot(LastPhotoPath, IsMapOpen(), false);
	UE_LOG(LogTemp, Display, TEXT("Wilderness photo: %s at %s facing %s, FOV %.1f, %s%s"), *LastPhotoPath,
		*Camera->GetComponentLocation().ToString(), *Camera->GetComponentRotation().ToString(), Camera->FieldOfView,
		*GetCharacterMovement()->GetMovementName(),
		IsMapOpen() ? *FString::Printf(TEXT(", map open, game %s, game time %.2f s"),
			GetWorld()->IsPaused() ? TEXT("paused") : TEXT("NOT paused"), GetWorld()->GetTimeSeconds()) : TEXT(""));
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
	FCollisionQueryParams Params(SCENE_QUERY_STAT(WildernessGroundBelow), false, this);
	FHitResult Hit;
	// What blocks the player's capsule (the Pawn channel): terrain, rocks and trunks, but not the
	// Water-plugin lakes' own collision, which a WorldStatic object query hits at the water surface.
	const UWorld* World = GetWorld();
	if (!QueryIgnoringNature(Params, Hit, [&](const FCollisionQueryParams& P, FHitResult& H)
		{ return World->LineTraceSingleByChannel(H, Top, Bottom, ECC_Pawn, P); }))
	{
		return NAN;
	}
	OutWhat = ActorName(Hit);
	return Hit.ImpactPoint.Z;
}

bool AWildernessCharacter::IsCapsuleBlockedAt(const FVector& Location, FString& OutWhat) const
{
	FCollisionQueryParams Params(SCENE_QUERY_STAT(WildernessLandingOverlap), false, this);
	TArray<FOverlapResult> Overlaps;
	if (!GetWorld()->OverlapMultiByChannel(Overlaps, Location, FQuat::Identity, ECC_Pawn,
		GetCapsuleComponent()->GetCollisionShape(), Params))
	{
		return false;
	}
	for (const FOverlapResult& Overlap : Overlaps)
	{
		if (Overlap.bBlockingHit)
		{
			OutWhat = Overlap.GetActor() ? Overlap.GetActor()->GetActorNameOrLabel() : FString(TEXT("?"));
			return true;
		}
	}
	return false;
}

FVector2D AWildernessCharacter::ClampToLandscape(const FVector2D& WorldXY) const
{
	FVector2D XY = WorldXY;
	if (MapData && MapData->WorldSize > 0.0)
	{
		// Stay on the landscape, a capsule's width in from its edge.
		constexpr double Inset = 100.0;
		XY.X = FMath::Clamp(XY.X, MapData->WorldMin.X + Inset, MapData->WorldMin.X + MapData->WorldSize - Inset);
		XY.Y = FMath::Clamp(XY.Y, MapData->WorldMin.Y + Inset, MapData->WorldMin.Y + MapData->WorldSize - Inset);
	}
	return XY;
}

AWildernessCharacter::FLanding AWildernessCharacter::EvaluateLanding(const FVector2D& XY) const
{
	FLanding Landing;
	const UCapsuleComponent* Capsule = GetCapsuleComponent();
	const double HalfHeight = Capsule->GetScaledCapsuleHalfHeight();
	const FCollisionShape Shape = Capsule->GetCollisionShape();
	FCollisionQueryParams Params(SCENE_QUERY_STAT(WildernessLandingSweep), false, this);
	FHitResult Hit;
	const UWorld* World = GetWorld();
	// The capsule's own shape, so on a slope its lower hemisphere stops where it touches, not where its centre line does.
	const FVector Top(XY, 1000000.0);
	const FVector Bottom(XY, -1000000.0);
	if (!QueryIgnoringNature(Params, Hit, [&](const FCollisionQueryParams& P, FHitResult& H)
		{ return World->SweepSingleByChannel(H, Top, Bottom, FQuat::Identity, ECC_Pawn, Shape, P); }) ||
		Hit.bStartPenetrating)
	{
		return Landing;
	}
	Landing.bFound = true;
	Landing.What = ActorName(Hit);
	Landing.ContactBottomZ = Hit.Location.Z - HalfHeight;
	Landing.SlopeDeg = FMath::RadiansToDegrees(FMath::Acos(FMath::Clamp(Hit.ImpactNormal.Z, -1.0, 1.0)));
	const double StandZ = Hit.Location.Z + LandingClearance;
	Landing.Location = FVector(XY, StandZ);

	const UWildernessMovementComponent* Movement = Cast<UWildernessMovementComponent>(GetCharacterMovement());
	Landing.Lake = AWildernessLake::FindAt(World, XY);
	if (Landing.Lake && Movement)
	{
		// The movement component's own rule (UpdateCharacterStateBeforeMovement): swim once SwimImmersion of the
		// capsule is under water. Judged standing on the bed, so a player put down wading stays wading.
		const double Surface = Landing.Lake->GetSurfaceZ();
		const double StandingImmersion = (Surface - (StandZ - HalfHeight)) / (2.0 * HalfHeight);
		if (StandingImmersion >= Movement->GetSwimImmersion())
		{
			// Float where the swimming physics comes to rest (1 / Buoyancy of the capsule under water, the eyes
			// just above it), but never lower than standing on the bed: in water shallower than that float
			// depth the player rests on the bed, swimming.
			const double FloatZ = Surface + HalfHeight - 2.0 * HalfHeight / FMath::Max(Movement->Buoyancy, 1.f);
			Landing.Location.Z = FMath::Max(FloatZ, StandZ);
			Landing.bSwimming = true;
		}
	}
	Landing.bWalkable = Landing.bSwimming || GetCharacterMovement()->IsWalkable(Hit);
	Landing.bBlocked = IsCapsuleBlockedAt(Landing.Location, Landing.BlockedBy);
	return Landing;
}

AWildernessCharacter::FLanding AWildernessCharacter::FindLanding(const FVector2D& XY, FString& OutHow) const
{
	const double Start = FPlatformTime::Seconds();
	const FLanding Here = EvaluateLanding(XY);
	if (!Here.bFound)
	{
		OutHow = TEXT("no ground");
		return Here;
	}
	if (Here.IsGood())
	{
		OutHow = FString::Printf(TEXT("at the chosen point (slope %.0f deg)"), Here.SlopeDeg);
		return Here;
	}
	const FString WhyNot = Here.bBlocked
		? FString::Printf(TEXT("blocked by %s"), *Here.BlockedBy)
		: FString::Printf(TEXT("slope %.0f deg, not walkable (limit %.0f)"), Here.SlopeDeg, GetCharacterMovement()->GetWalkableFloorAngle());

	// Rings around the point, nearest first; on the first ring with any good spot take the gentlest.
	int32 Checked = 1;
	int32 Ring = 0;
	for (double Radius = LandingRingStepNear; Radius <= LandingSearchRadius;
		Radius += Radius < LandingNearRadius ? LandingRingStepNear : LandingRingStepFar, ++Ring)
	{
		const double Spacing = Radius < LandingNearRadius ? LandingRingStepNear : LandingRingStepFar;
		const int32 Samples = FMath::Max(6, FMath::CeilToInt32(UE_DOUBLE_TWO_PI * Radius / Spacing));
		FLanding Best;
		for (int32 i = 0; i < Samples; ++i)
		{
			// Half a step's turn on every other ring, so the samples of neighbouring rings don't line up.
			const double Angle = (i + 0.5 * (Ring & 1)) * UE_DOUBLE_TWO_PI / Samples;
			const FVector2D P = XY + Radius * FVector2D(FMath::Cos(Angle), FMath::Sin(Angle));
			if (ClampToLandscape(P) != P)
			{
				continue;
			}
			const FLanding Candidate = EvaluateLanding(P);
			++Checked;
			if (Candidate.IsGood() && (!Best.IsGood() || Candidate.SlopeDeg < Best.SlopeDeg))
			{
				Best = Candidate;
			}
		}
		if (Best.IsGood())
		{
			Best.MovedCm = FVector2D::Distance(FVector2D(Best.Location), XY);
			OutHow = FString::Printf(TEXT("moved %.1f m from the chosen point (there: %s) to %s (slope %.0f deg); %d spots checked in %.0f ms"),
				Best.MovedCm / 100.0, *WhyNot, Best.bSwimming ? TEXT("water deep enough to swim") : TEXT("walkable ground"),
				Best.SlopeDeg, Checked, (FPlatformTime::Seconds() - Start) * 1000.0);
			return Best;
		}
	}
	OutHow = FString::Printf(TEXT("fallback: no walkable, unblocked spot within %.0f m (%d checked in %.0f ms); landed at the chosen point anyway, swept so not inside the ground (%s)"),
		LandingSearchRadius / 100.0, Checked, (FPlatformTime::Seconds() - Start) * 1000.0, *WhyNot);
	return Here;
}

FString AWildernessCharacter::ApplyLanding(const FLanding& Landing)
{
	SetActorLocation(Landing.Location, false, nullptr, ETeleportType::TeleportPhysics);
	const double HalfHeight = GetCapsuleComponent()->GetScaledCapsuleHalfHeight();
	const double AboveContact = Landing.Location.Z - HalfHeight - Landing.ContactBottomZ;
	if (Landing.bSwimming)
	{
		GetCharacterMovement()->SetMovementMode(MOVE_Swimming);
		const double Surface = Landing.Lake->GetSurfaceZ();
		return FString::Printf(TEXT("swimming in %s (surface Z=%.0f; bed %.2f m below it where the capsule touches; capsule bottom %.0f cm above that, eyes %.0f cm above the surface)"),
			*Landing.Lake->GetActorNameOrLabel(), Surface, (Surface - Landing.ContactBottomZ) / 100.0, AboveContact,
			Landing.Location.Z + Camera->GetRelativeLocation().Z - Surface);
	}
	// Not walkable only in the fallback: let the movement component start from falling.
	GetCharacterMovement()->SetMovementMode(Landing.bWalkable ? MOVE_Walking : MOVE_Falling);
	return FString::Printf(TEXT("%s, capsule bottom %.0f cm above where it touches the ground (Z=%.0f)"),
		Landing.Lake ? *FString::Printf(TEXT("wading in %s"), *Landing.Lake->GetActorNameOrLabel()) : TEXT("on the ground"),
		AboveContact, Landing.ContactBottomZ);
}

void AWildernessCharacter::SettleOnGround()
{
	const FVector Loc = GetActorLocation();
	const FVector2D XY = SettleTargetXY.Get(FVector2D(Loc));
	FLanding Landing;
	FString How;
	// First the cells around where the player is expected to land (a teleport's landing or, after its trace
	// missed, the ground estimate), then the ground itself.
	if (IsReadyToMove(SettleQueryLocation.Get(Loc)))
	{
		Landing = FindLanding(XY, How);
	}
	if (!Landing.bFound)
	{
		if (GEngine)
		{
			// Shown until the next check (StreamingCheckInterval).
			GEngine->AddOnScreenDebugMessage(OverlayKeySaved, 0.2f, FColor::White, TEXT("Loading terrain..."));
		}
		return;
	}
	if (!bStreamingTimedOut && !IsWorldLoadedAround(Landing.Location))
	{
		// The landing moved to where the cells have not streamed in yet: wait for them there.
		SetActorLocation(Landing.Location, false, nullptr, ETeleportType::TeleportPhysics);
		SettleQueryLocation = Landing.Location;
		return;
	}
	const FString Placed = ApplyLanding(Landing);
	bAwaitingGround = false;
	SettleTargetXY.Reset();
	SettleQueryLocation.Reset();
	UE_LOG(LogTemp, Display, TEXT("Wilderness: held at Z=%.0f, ground hit (%s) after %.1f s of streaming; landing %s; settled at %s, %s"),
		Loc.Z, *Landing.What, GetWorld()->GetTimeSeconds() - StreamingWaitStart, *How, *GetActorLocation().ToString(), *Placed);
}

void AWildernessCharacter::ToggleMap()
{
	++GameplayPresses;
	if (IsMapOpen())
	{
		CloseMap(TEXT("map key"));
	}
	else
	{
		OpenMap();
	}
}

void AWildernessCharacter::OpenMap()
{
	APlayerController* PC = Cast<APlayerController>(Controller);
	UGameViewportClient* Viewport = GetWorld()->GetGameViewport();
	if (IsMapOpen() || !PC || !Viewport)
	{
		return;
	}
	if (!MapData)
	{
		if (GEngine)
		{
			GEngine->AddOnScreenDebugMessage(OverlayKeySaved, 3.f, FColor::Orange, TEXT("No map: run Tools/import_map.sh"));
		}
		return;
	}
	int32 UserIndex = 0;
	if (const ULocalPlayer* LocalPlayer = PC->GetLocalPlayer())
	{
		if (const TSharedPtr<const FSlateUser> User = LocalPlayer->GetSlateUser())
		{
			UserIndex = User->GetUserIndex();
		}
	}
	MapWidget = SNew(SWildernessMap).Data(MapData).Owner(this).UserIndex(UserIndex);
	Viewport->AddViewportWidgetContent(MapWidget.ToSharedRef(), 100);
	PC->SetInputMode(FInputModeUIOnly().SetWidgetToFocus(MapWidget).SetLockMouseToViewportBehavior(EMouseLockMode::DoNotLock));
	PC->SetShowMouseCursor(true);
	// The key that opened the map now goes to the map; forget it here so the game does not see it held.
	PC->FlushPressedKeys();
	PC->SetPause(true);
	if (FSlateApplication::IsInitialized())
	{
		if (!MapInputGuard)
		{
			MapInputGuard = MakeShared<FWildernessMapInputGuard>();
			FSlateApplication::Get().RegisterInputPreProcessor(MapInputGuard, 0);
		}
		MapInputGuard->OnMapOpened();
	}
	if (GEngine)
	{
		GEngine->RemoveOnScreenDebugMessage(OverlayKeyHelp);
		GEngine->RemoveOnScreenDebugMessage(OverlayKeyPhoto);
	}
	UE_LOG(LogTemp, Display, TEXT("Wilderness map: opened at %s facing yaw %.1f; game %s at game time %.2f s"),
		*GetActorLocation().ToString(), GetControlRotation().Yaw, GetWorld()->IsPaused() ? TEXT("paused") : TEXT("NOT paused"),
		GetWorld()->GetTimeSeconds());
}

void AWildernessCharacter::CloseMap(const TCHAR* Why)
{
	if (!IsMapOpen())
	{
		return;
	}
	if (UGameViewportClient* Viewport = GetWorld()->GetGameViewport())
	{
		Viewport->RemoveViewportWidgetContent(MapWidget.ToSharedRef());
	}
	MapWidget.Reset();
	if (MapInputGuard)
	{
		MapInputGuard->OnMapClosed();
	}
	if (APlayerController* PC = Cast<APlayerController>(Controller))
	{
		PC->SetInputMode(FInputModeGameOnly());
		PC->SetShowMouseCursor(false);
		PC->FlushPressedKeys();
		PC->SetPause(false);
	}
	UE_LOG(LogTemp, Display, TEXT("Wilderness map: closed (%s); game %s at game time %.2f s"), Why,
		GetWorld()->IsPaused() ? TEXT("paused") : TEXT("running"), GetWorld()->GetTimeSeconds());
}

void AWildernessCharacter::UnPossessed()
{
	// Before Super, which clears Controller: CloseMap restores that controller's input mode and unpauses.
	CloseMap(TEXT("unpossessed"));
	Super::UnPossessed();
}

void AWildernessCharacter::EndPlay(const EEndPlayReason::Type EndPlayReason)
{
	CloseMap(*FString::Printf(TEXT("end play: %s"), *UEnum::GetValueAsString(EndPlayReason)));
	if (MapInputGuard)
	{
		if (FSlateApplication::IsInitialized())
		{
			FSlateApplication::Get().UnregisterInputPreProcessor(MapInputGuard);
		}
		MapInputGuard.Reset();
	}
	Super::EndPlay(EndPlayReason);
}

void AWildernessCharacter::TeleportFromMap(const FVector2D& WorldXY, const TCHAR* Source)
{
	CloseMap(Source);
	TravelTo(WorldXY, Source);
}

void AWildernessCharacter::TravelTo(const FVector2D& WorldXY, const TCHAR* Source)
{
	TeleportRequested = WorldXY;
	TeleportTime = GetWorld()->GetTimeSeconds();
	const FVector2D XY = ClampToLandscape(WorldXY);
	GetCharacterMovement()->StopMovementImmediately();
	bAwaitingView = false;
	// Hold without gravity; SettleOnGround (Tick) waits for the cells around the landing to stream in (the
	// spawn's wait, with its timeout), looks for the landing again and sets the player down.
	auto HoldUntilSettled = [this, XY](const FVector& QueryLocation)
	{
		GetCharacterMovement()->SetMovementMode(MOVE_None);
		bAwaitingGround = true;
		SettleTargetXY = XY;
		SettleQueryLocation = QueryLocation;
		StreamingWaitStart = GetWorld()->GetTimeSeconds();
		NextStreamingCheck = 0.0;
		bStreamingTimedOut = false;
	};
	FString How;
	const FLanding Landing = bTeleportTraceMiss ? FLanding() : FindLanding(XY, How);
	if (!Landing.bFound)
	{
		// Nothing to stand on yet: wait above the highest ground of this map cell, never inside the terrain.
		const double HalfHeight = GetCapsuleComponent()->GetScaledCapsuleHalfHeight();
		const double Highest = MapData ? MapData->HighestGroundNear(XY) : NAN;
		const double HoldZ = FMath::IsNaN(Highest) ? GetActorLocation().Z : Highest + HalfHeight + 100.0;
		SetActorLocation(FVector(XY, HoldZ), false, nullptr, ETeleportType::TeleportPhysics);
		// Ask about the cells around the ground there (the best estimate is that highest ground), not around
		// the hold point up to a few hundred metres above it.
		HoldUntilSettled(FVector(XY, FMath::IsNaN(Highest) ? HoldZ : Highest));
		UE_LOG(LogTemp, Warning, TEXT("Wilderness: teleport (%s) to X=%.0f Y=%.0f: the ground sweep found nothing%s; holding without gravity at Z=%.0f (highest ground of the map cell %.0f) until there is ground"),
			Source, WorldXY.X, WorldXY.Y, bTeleportTraceMiss ? TEXT(" (-TeleportTraceMiss)") : TEXT(""), HoldZ, Highest);
	}
	else
	{
		const FString Placed = ApplyLanding(Landing);
		// The terrain is always loaded, but the tree and rock colliders stream in with their cells: until
		// they have, stay where the player will be, without gravity, so no rock appears around the capsule.
		const bool bLoaded = IsWorldLoadedAround(Landing.Location);
		bAwaitingGround = false;
		SettleTargetXY.Reset();
		SettleQueryLocation.Reset();
		if (!bLoaded)
		{
			HoldUntilSettled(Landing.Location);
		}
		UE_LOG(LogTemp, Display, TEXT("Wilderness: teleport (%s) requested X=%.0f Y=%.0f; ground hit (%s); landing %s; placed at %s facing yaw %.1f, %s; cells within %.0f m %s"),
			Source, WorldXY.X, WorldXY.Y, *Landing.What, *How, *GetActorLocation().ToString(), GetControlRotation().Yaw, *Placed,
			SpawnStreamingRadius / 100.f, bLoaded ? TEXT("loaded") : TEXT("not loaded yet: holding until they are"));
	}
	GetWorldTimerManager().SetTimer(TeleportResultTimer, this, &AWildernessCharacter::LogTeleportResult, TeleportResultDelay, false);
}

void AWildernessCharacter::LogTeleportResult()
{
	if (bAwaitingGround)
	{
		// Still waiting for the ground or the cells around it; look again shortly.
		GetWorldTimerManager().SetTimer(TeleportResultTimer, this, &AWildernessCharacter::LogTeleportResult, 0.5f, false);
		return;
	}
	const FVector Loc = GetActorLocation();
	const double HalfHeight = GetCapsuleComponent()->GetScaledCapsuleHalfHeight();
	const UCharacterMovementComponent* Movement = GetCharacterMovement();
	const UWildernessMovementComponent* Wilderness = Cast<UWildernessMovementComponent>(Movement);
	const AWildernessLake* Lake = Wilderness ? Wilderness->GetCurrentLake() : nullptr;
	FString What;
	const double GroundZ = GroundBelow(Loc, What);
	FString State = FString::Printf(TEXT("capsule bottom %.0f cm above the ground under its centre (%s)"), Loc.Z - HalfHeight - GroundZ, *What);
	if (Movement->MovementMode == MOVE_Swimming && Lake)
	{
		State += FString::Printf(TEXT(", eyes %.0f cm above the surface of %s"),
			Camera->GetComponentLocation().Z - Lake->GetSurfaceZ(), *Lake->GetActorNameOrLabel());
	}
	else if (Movement->IsMovingOnGround())
	{
		const FFindFloorResult& Floor = Movement->CurrentFloor;
		State += FString::Printf(TEXT(", standing (floor slope %.0f deg, %s)"),
			FMath::RadiansToDegrees(FMath::Acos(FMath::Clamp(Floor.HitResult.ImpactNormal.Z, -1.0, 1.0))),
			Floor.bWalkableFloor ? TEXT("walkable") : TEXT("NOT walkable"));
	}
	else
	{
		State += TEXT(", not on the ground");
	}
	FString Blocker;
	State += IsCapsuleBlockedAt(Loc, Blocker) ? FString::Printf(TEXT(", capsule OVERLAPS %s"), *Blocker) : FString(TEXT(", capsule clear"));
	UE_LOG(LogTemp, Display, TEXT("Wilderness: teleport result %.1f s later: chosen X=%.0f Y=%.0f, now at %s facing yaw %.1f, %.2f m from the chosen point, movement %s, %s"),
		GetWorld()->GetTimeSeconds() - TeleportTime, TeleportRequested.X, TeleportRequested.Y, *Loc.ToString(),
		GetControlRotation().Yaw, FVector2D::Distance(FVector2D(Loc), TeleportRequested) / 100.0,
		*Movement->GetMovementName(), *State);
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

void AWildernessCharacter::TickShutter()
{
	if (PendingShotFrames > 0)
	{
		--PendingShotFrames;
	}
	else if (PendingShotFrames == 0)
	{
		PendingShotFrames = -1;
		CapturePhoto();
	}
}

void AWildernessCharacter::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);

	const double Unpaused = GetWorld()->GetUnpausedTimeSeconds();
	if (AutoPhotoAt >= 0.0 && Unpaused >= AutoPhotoAt)
	{
		AutoPhotoAt = -1.0;
		Shutter();
	}
	if (AutoQuitAt >= 0.0 && Unpaused >= AutoQuitAt)
	{
		AutoQuitAt = -1.0;
		FPlatformMisc::RequestExit(false, TEXT("AutoPhoto"));
	}
	// -MeasureFps runs on the same unpaused clock as the photo, so with the map open it times the map's frames.
	if (FpsMeasureAt >= 0.0 && Unpaused >= FpsMeasureAt)
	{
		FpsMeasureAt = -1.0;
		StartFpsMeasure();
	}
	if (FpsMeasureStart >= 0.0)
	{
		FpsFrameTimes.Add(FApp::GetDeltaTime());
		if (FPlatformTime::Seconds() - FpsMeasureStart >= FpsMeasureSeconds)
		{
			FinishFpsMeasure();
		}
	}
	if (MapInputGuard && MapInputGuard->IsIdle() && FSlateApplication::IsInitialized())
	{
		FSlateApplication::Get().UnregisterInputPreProcessor(MapInputGuard);
		MapInputGuard.Reset();
	}
	if (GetWorld()->IsPaused())
	{
		// Only the map pauses the game; a photo of it still has to be taken.
		TickShutter();
		return;
	}

	if (!bAwaitingGround && GetActorLocation().Z < FellOutOfWorldZ)
	{
		UE_LOG(LogTemp, Warning, TEXT("Wilderness: fell out of the world at %s"), *GetActorLocation().ToString());
		bAwaitingGround = true;
		SettleTargetXY.Reset();
		SettleQueryLocation.Reset();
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
	TickShutter();
	DrawOverlay();
}
