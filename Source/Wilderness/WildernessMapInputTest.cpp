#include "WildernessMapInputTest.h"

#if !UE_BUILD_SHIPPING

#include "Containers/Ticker.h"
#include "Framework/Application/SlateApplication.h"
#include "GameFramework/CharacterMovementComponent.h"
#include "SWildernessMap.h"
#include "WildernessCharacter.h"

namespace
{
	/** Seconds between steps, for the input to arrive and the map to open, close or paint. */
	constexpr double StepSeconds = 0.7;
	/** Key up this long after key down (a press within one frame can be missed). */
	constexpr double KeyHoldSeconds = 0.1;
	/** A held key: OS-style repeats this often, released after HeldSeconds (all within one step). */
	constexpr double RepeatSeconds = 0.05;
	constexpr double HeldSeconds = 0.5;
	/** The second click of a double-click, this long after the first (inside the guard's 0.3 s). */
	constexpr double DoubleClickSeconds = 0.1;
	/** Speed check: the stick at this tilt towards the target for this long (about 2 km, so the cursor stays on the map). */
	constexpr double SpeedTilt = 0.6;
	constexpr double SpeedSeconds = 1.0;
	/** Allowed difference between the distance moved and the stick's speed times the real time (one frame is 7% at 15 fps). */
	constexpr double SpeedTolerance = 0.15;
	/** Steering: ask for the speed that would cover the distance left in this time, so a frame of up to this long covers only
	 * part of it and the cursor closes in without overshooting at any frame rate. */
	constexpr double SteerSeconds = 0.25;
	/** Stop steering the stick once the cursor is this close to the target (cm). */
	constexpr double StickToleranceCm = 150.0;
	constexpr double StickTimeoutSeconds = 30.0;
	/** After the stick is released, the cursor may move at most this far (cm) in a step. */
	constexpr double StoppedCm = 1.0;
	/** Seconds after the teleport to check where the player is (after the character's own result log). */
	constexpr double ResultSeconds = 3.5;
	constexpr double MaxErrorCm = 500.0;

	/** The largest tilt (0..1) at which the stick moves the cursor at most Speed cm/s (the speed rises with the tilt). */
	double TiltFor(const SWildernessMap& Map, double Speed)
	{
		double Lo = 0.0;
		double Hi = 1.0;
		if (Map.StickCursorSpeed(Hi) <= Speed)
		{
			return Hi;
		}
		for (int32 i = 0; i < 40; ++i)
		{
			const double Mid = 0.5 * (Lo + Hi);
			(Map.StickCursorSpeed(Mid) <= Speed ? Lo : Hi) = Mid;
		}
		return Lo;
	}

	struct FMapInputTest
	{
		TWeakObjectPtr<AWildernessCharacter> Character;
		bool bGamepad = false;
		FVector2D Target;
		int32 Phase = 0;
		double NextAt = 0.0;
		double SteerStart = -1.0;
		/** Speed and release checks: where the cursor was, when, and at which frame. */
		FVector2D MarkCursor = FVector2D::ZeroVector;
		double MarkTime = 0.0;
		uint64 MarkFrame = 0;
		/** Gameplay presses the character had acted on just before the confirming input. */
		int32 PressesBefore = 0;
		/** Input to send later (key up, repeats, a second click), by real time. */
		TArray<TPair<double, TFunction<void()>>> Pending;
		int32 Passed = 0;
		int32 Failed = 0;

		const TCHAR* Name() const { return bGamepad ? TEXT("gamepad") : TEXT("mouse"); }

		void Check(bool bOk, const FString& What)
		{
			++(bOk ? Passed : Failed);
			UE_LOG(LogTemp, Display, TEXT("Wilderness map input test (%s): %s %s"), Name(), bOk ? TEXT("PASS") : TEXT("FAIL"), *What);
		}

		static void KeyDown(const FKey& Key, bool bRepeat)
		{
			FSlateApplication::Get().ProcessKeyDownEvent(FKeyEvent(Key, FModifierKeysState(), 0, bRepeat, 0, 0));
		}

		static void KeyUp(const FKey& Key)
		{
			FSlateApplication::Get().ProcessKeyUpEvent(FKeyEvent(Key, FModifierKeysState(), 0, false, 0, 0));
		}

		void Press(const FKey& Key, double Now)
		{
			KeyDown(Key, false);
			Pending.Emplace(Now + KeyHoldSeconds, [Key]() { KeyUp(Key); });
			UE_LOG(LogTemp, Display, TEXT("Wilderness map input test (%s): press %s"), Name(), *Key.ToString());
		}

		/** Press and hold, with key repeats as the OS sends them, then release. */
		void Hold(const FKey& Key, double Now)
		{
			KeyDown(Key, false);
			for (double T = RepeatSeconds; T < HeldSeconds; T += RepeatSeconds)
			{
				Pending.Emplace(Now + T, [Key]() { KeyDown(Key, true); });
			}
			Pending.Emplace(Now + HeldSeconds, [Key]() { KeyUp(Key); });
			UE_LOG(LogTemp, Display, TEXT("Wilderness map input test (%s): hold %s for %.1f s with repeats every %.2f s"), Name(),
				*Key.ToString(), HeldSeconds, RepeatSeconds);
		}

		void Stick(double X, double Y)
		{
			FSlateApplication& App = FSlateApplication::Get();
			App.ProcessAnalogInputEvent(FAnalogInputEvent(EKeys::Gamepad_LeftX, FModifierKeysState(), 0, false, 0, 0, float(X)));
			App.ProcessAnalogInputEvent(FAnalogInputEvent(EKeys::Gamepad_LeftY, FModifierKeysState(), 0, false, 0, 0, float(Y)));
		}

		/** A mouse move with the pointer at rest at P, as Slate sends while the pointer is over the window. */
		static void RestingPointer(const FVector2D& P)
		{
			const FPointerEvent Move(0, FSlateApplicationBase::CursorPointerIndex, P, P, TSet<FKey>(), EKeys::Invalid, 0.f, FModifierKeysState());
			FSlateApplication::Get().ProcessMouseMoveEvent(Move, true);
		}

		/** A left click on the target, and the second click of a double-click right after it. */
		void DoubleClick(AWildernessCharacter& C, double Now)
		{
			const TSharedPtr<SWildernessMap> Map = C.GetMapWidget();
			const TOptional<FVector2D> Pos = Map ? Map->WorldToAbsolute(Target) : TOptional<FVector2D>();
			if (!Pos)
			{
				Check(false, TEXT("click: the map is not open or not painted yet"));
				return;
			}
			const FVector2D P = *Pos;
			const uint32 Pointer = FSlateApplicationBase::CursorPointerIndex;
			const FPointerEvent Down(0, Pointer, P, P, TSet<FKey>{EKeys::LeftMouseButton}, EKeys::LeftMouseButton, 0.f, FModifierKeysState());
			const FPointerEvent Up(0, Pointer, P, P, TSet<FKey>(), EKeys::LeftMouseButton, 0.f, FModifierKeysState());
			FSlateApplication& App = FSlateApplication::Get();
			// The pointer moves onto the point (from 20 px left of it) before the click.
			App.ProcessMouseMoveEvent(FPointerEvent(0, Pointer, P, P - FVector2D(20.0, 0.0), TSet<FKey>(), EKeys::Invalid, 0.f, FModifierKeysState()));
			App.ProcessMouseButtonDownEvent(nullptr, Down);
			App.ProcessMouseButtonUpEvent(Up);
			// A platform reports the second press of a double-click as a double-click event, not a button down.
			Pending.Emplace(Now + DoubleClickSeconds, [Down, Up]()
			{
				FSlateApplication::Get().ProcessMouseButtonDoubleClickEvent(nullptr, Down);
				FSlateApplication::Get().ProcessMouseButtonUpEvent(Up);
			});
			UE_LOG(LogTemp, Display, TEXT("Wilderness map input test (mouse): double-click at screen %s (world X=%.0f Y=%.0f), second click %.1f s after the first"),
				*P.ToString(), Target.X, Target.Y, DoubleClickSeconds);
		}

		void ExpectMap(AWildernessCharacter& C, bool bOpen, const TCHAR* After)
		{
			const bool bPaused = C.GetWorld()->IsPaused();
			Check(C.IsMapOpen() == bOpen && bPaused == bOpen, FString::Printf(TEXT("after %s: map %s (expected %s), game %s"),
				After, C.IsMapOpen() ? TEXT("open") : TEXT("closed"), bOpen ? TEXT("open") : TEXT("closed"),
				bPaused ? TEXT("paused") : TEXT("running")));
		}

		/** One step per call; false when done. */
		bool Tick()
		{
			AWildernessCharacter* C = Character.Get();
			if (!C)
			{
				return false;
			}
			const double Now = FPlatformTime::Seconds();
			for (int32 i = 0; i < Pending.Num();)
			{
				if (Now >= Pending[i].Key)
				{
					const TFunction<void()> Send = MoveTemp(Pending[i].Value);
					Pending.RemoveAt(i);
					Send();
				}
				else
				{
					++i;
				}
			}
			if (Now < NextAt)
			{
				return true;
			}
			NextAt = Now + StepSeconds;
			const FKey Open = bGamepad ? EKeys::Gamepad_Special_Left : EKeys::M;
			const FKey Close = bGamepad ? EKeys::Gamepad_FaceButton_Right : EKeys::Escape;
			const FString OpenName = Open.ToString();
			const FString CloseName = Close.ToString();
			switch (Phase++)
			{
			case 0: Press(Open, Now); break;
			case 1: ExpectMap(*C, true, *OpenName); Hold(Open, Now); break;
			case 2: ExpectMap(*C, false, *(OpenName + TEXT(" held with key repeats"))); Press(Open, Now); break;
			case 3:
				ExpectMap(*C, true, *OpenName);
				// As when switching apps: nothing has the focus, so no key would reach the map.
				FSlateApplication::Get().ClearAllUserFocus();
				UE_LOG(LogTemp, Display, TEXT("Wilderness map input test (%s): cleared every user's focus"), Name());
				break;
			case 4:
			{
				const TSharedPtr<SWildernessMap> Map = C->GetMapWidget();
				Check(Map && Map->HasAnyUserFocus().IsSet(), TEXT("the map took the focus back after it was cleared"));
				Press(Close, Now);
				break;
			}
			case 5: ExpectMap(*C, false, *CloseName); Press(Open, Now); break;
			case 6:
				ExpectMap(*C, true, *OpenName);
				PressesBefore = C->GetGameplayPresses();
				if (!bGamepad)
				{
					DoubleClick(*C, Now);
					Phase = 11; // straight to the check
				}
				break;
			case 7:
			{
				// Gamepad. Speed: the stick at a fixed tilt for SpeedSeconds must move the cursor its speed times the real time taken.
				const TSharedPtr<SWildernessMap> Map = C->GetMapWidget();
				if (!Map)
				{
					Check(false, TEXT("stick: the map closed"));
					break;
				}
				// Someone moving this Mac's mouse must not move the cursor during the stick steps. (An input pre-processor is not
				// enough: in off-screen runs it saw none of the pointer's moves that reached the map.)
				Map->SetIgnorePointerMotion(true);
				MarkCursor = Map->GetCursorWorld();
				MarkTime = Now;
				MarkFrame = GFrameCounter;
				const FVector2D Dir = (Target - MarkCursor).GetSafeNormal();
				Stick(Dir.X * SpeedTilt, -Dir.Y * SpeedTilt); // stick Y is up (north, -Y)
				NextAt = Now + SpeedSeconds;
				break;
			}
			case 8:
			{
				const TSharedPtr<SWildernessMap> Map = C->GetMapWidget();
				if (!Map)
				{
					Check(false, TEXT("stick: the map closed"));
					break;
				}
				const double Moved = FVector2D::Distance(Map->GetCursorWorld(), MarkCursor);
				const double Expected = Map->StickCursorSpeed(SpeedTilt) * (Now - MarkTime);
				const double Frames = double(GFrameCounter - MarkFrame);
				Check(Expected > 0.0 && FMath::Abs(Moved / Expected - 1.0) <= SpeedTolerance,
					FString::Printf(TEXT("stick at %.1f moved the cursor %.0f m in %.2f s (%.0f frames, %.1f ms each); its speed gives %.0f m (%+.1f%%)"),
						SpeedTilt, Moved / 100.0, Now - MarkTime, Frames, (Now - MarkTime) * 1000.0 / FMath::Max(Frames, 1.0),
						Expected / 100.0, Expected > 0.0 ? (Moved / Expected - 1.0) * 100.0 : 0.0));
				SteerStart = Now;
				NextAt = Now;
				break;
			}
			case 9:
			{
				// Steer the cursor with the stick until it is on the target, with the pointer resting on the map where it opened:
				// Slate's moves for a resting pointer must not pull the cursor back under it.
				const TSharedPtr<SWildernessMap> Map = C->GetMapWidget();
				if (!Map)
				{
					Check(false, TEXT("stick: the map closed"));
					break;
				}
				const FVector2D Delta = Target - Map->GetCursorWorld();
				const double Dist = Delta.Size();
				if (Dist > StickToleranceCm && Now - SteerStart < StickTimeoutSeconds)
				{
					if (const TOptional<FVector2D> Rest = Map->WorldToAbsolute(FVector2D(C->GetActorLocation())))
					{
						RestingPointer(*Rest);
					}
					const double Tilt = TiltFor(*Map, Dist / SteerSeconds);
					const FVector2D Dir = Delta / Dist;
					Stick(Dir.X * Tilt, -Dir.Y * Tilt);
					NextAt = Now;
					--Phase; // stay in this phase
					break;
				}
				Stick(0.0, 0.0);
				Check(Dist <= StickToleranceCm, FString::Printf(TEXT("left stick moved the cursor to %.1f m from the target in %.1f s"),
					Dist / 100.0, Now - SteerStart));
				MarkCursor = Map->GetCursorWorld();
				MarkTime = Now;
				break;
			}
			case 10:
			{
				const TSharedPtr<SWildernessMap> Map = C->GetMapWidget();
				if (!Map)
				{
					Check(false, TEXT("stick: the map closed"));
					break;
				}
				const double Moved = FVector2D::Distance(Map->GetCursorWorld(), MarkCursor);
				Check(Moved <= StoppedCm, FString::Printf(TEXT("the cursor stopped when the stick was released (moved %.2f m in %.1f s)"),
					Moved / 100.0, Now - MarkTime));
				UE_LOG(LogTemp, Display, TEXT("Wilderness map input test (gamepad): the map ignored %d mouse moves of this Mac's pointer with a non-zero delta during the stick steps"),
					Map->GetIgnoredPointerMoves());
				Map->SetIgnorePointerMotion(false);
				// Confirm with A and keep holding it: its repeats must not make the player jump.
				Hold(EKeys::Gamepad_FaceButton_Bottom, Now);
				break;
			}
			case 11:
				ExpectMap(*C, false, bGamepad ? TEXT("confirm (Gamepad_FaceButton_Bottom, held)") : TEXT("left click"));
				Check(C->GetGameplayPresses() == PressesBefore, FString::Printf(TEXT("%s reached the game: %d gameplay presses (jump, shutter, photo mode, map) since the confirm"),
					bGamepad ? TEXT("no repeat of the held A") : TEXT("the second click of the double-click never"),
					C->GetGameplayPresses() - PressesBefore));
				NextAt = Now + ResultSeconds;
				break;
			case 12:
			{
				const FVector Loc = C->GetActorLocation();
				const double Err = FVector2D::Distance(FVector2D(Loc), Target);
				const UCharacterMovementComponent* Movement = C->GetCharacterMovement();
				const bool bSettled = Movement->IsMovingOnGround() || Movement->MovementMode == MOVE_Swimming;
				Check(Err <= MaxErrorCm && bSettled, FString::Printf(TEXT("teleported to %s, %.2f m from the target, movement %s"),
					*Loc.ToString(), Err / 100.0, *Movement->GetMovementName()));
				Check(C->GetGameplayPresses() == PressesBefore, FString::Printf(TEXT("still no gameplay press after the teleport (%d)"),
					C->GetGameplayPresses() - PressesBefore));
				UE_LOG(LogTemp, Display, TEXT("Wilderness map input test (%s): %d passed, %d failed"), Name(), Passed, Failed);
				return false;
			}
			default:
				return false;
			}
			return true;
		}
	};
}

void WildernessRunMapInputTest(AWildernessCharacter* Character, const FString& Mode, const FVector2D& TargetXY)
{
	if (!Character || !FSlateApplication::IsInitialized() || (Mode != TEXT("mouse") && Mode != TEXT("gamepad")))
	{
		UE_LOG(LogTemp, Error, TEXT("Wilderness map input test: cannot run (mode '%s'; expected mouse or gamepad)"), *Mode);
		return;
	}
	TSharedRef<FMapInputTest> Test = MakeShared<FMapInputTest>();
	Test->Character = Character;
	Test->bGamepad = Mode == TEXT("gamepad");
	Test->Target = TargetXY;
	UE_LOG(LogTemp, Display, TEXT("Wilderness map input test (%s): start, target X=%.0f Y=%.0f"), *Mode, TargetXY.X, TargetXY.Y);
	FTSTicker::GetCoreTicker().AddTicker(FTickerDelegate::CreateLambda([Test](float) { return Test->Tick(); }));
}

#endif // !UE_BUILD_SHIPPING
