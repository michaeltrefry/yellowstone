#include "SWildernessMap.h"

#include "Engine/Texture2D.h"
#include "Fonts/FontMeasure.h"
#include "Framework/Application/SlateApplication.h"
#include "Rendering/DrawElements.h"
#include "Rendering/SlateRenderer.h"
#include "Styling/CoreStyle.h"
#include "WildernessCharacter.h"
#include "WildernessMapData.h"

namespace
{
	// Room above and below the picture for the title and the help line (Slate units).
	constexpr double MarginTop = 56.0;
	constexpr double MarginBottom = 56.0;
	constexpr double MarginSide = 20.0;

	// Left stick: dead zone, and the cursor's speed at full tilt (picture widths per second).
	constexpr double StickDeadZone = 0.2;
	constexpr double StickSpeed = 0.4;

	const FLinearColor Shadow(0.f, 0.f, 0.f, 0.85f);

	FPaintGeometry BoxAt(const FGeometry& Geometry, const FVector2D& Pos, const FVector2D& Size)
	{
		return Geometry.ToPaintGeometry(FVector2f(Size), FSlateLayoutTransform(FVector2f(Pos)));
	}

	void Text(FSlateWindowElementList& Out, int32 Layer, const FGeometry& Geometry, const FVector2D& Pos,
		const FString& String, const FSlateFontInfo& Font, const FLinearColor& Color)
	{
		const FVector2D Size = FSlateApplication::Get().GetRenderer()->GetFontMeasureService()->Measure(String, Font);
		FSlateDrawElement::MakeText(Out, Layer, BoxAt(Geometry, Pos + FVector2D(1.5, 1.5), Size), String, Font,
			ESlateDrawEffect::None, Shadow);
		FSlateDrawElement::MakeText(Out, Layer + 1, BoxAt(Geometry, Pos, Size), String, Font, ESlateDrawEffect::None, Color);
	}

	FVector2D TextSize(const FString& String, const FSlateFontInfo& Font)
	{
		return FSlateApplication::Get().GetRenderer()->GetFontMeasureService()->Measure(String, Font);
	}

	/** A polyline drawn twice: a dark outline, then the colour on top. */
	void Outlined(FSlateWindowElementList& Out, int32 Layer, const FGeometry& Geometry, const TArray<FVector2f>& Points,
		const FLinearColor& Color, float Thickness)
	{
		FSlateDrawElement::MakeLines(Out, Layer, Geometry.ToPaintGeometry(), Points, ESlateDrawEffect::None, Shadow, true,
			Thickness + 3.f);
		FSlateDrawElement::MakeLines(Out, Layer + 1, Geometry.ToPaintGeometry(), Points, ESlateDrawEffect::None, Color, true,
			Thickness);
	}
}

void SWildernessMap::Construct(const FArguments& InArgs)
{
	Data = InArgs._Data;
	Owner = InArgs._Owner;
	UserIndex = InArgs._UserIndex;
	const UWildernessMapData* D = Data.Get();
	if (D && D->Image)
	{
		MapBrush.SetResourceObject(D->Image);
		MapBrush.ImageSize = FVector2D(D->Image->GetSizeX(), D->Image->GetSizeY());
		MapBrush.DrawAs = ESlateBrushDrawType::Image;
	}
	if (D && Owner.IsValid())
	{
		// Start the cursor on the player.
		CursorUV = D->WorldToUV(FVector2D(Owner->GetActorLocation())).ClampAxes(0.0, 1.0);
	}
	SetCanTick(true);
	// Redraw every frame: the cursor moves and the world behind is paused.
	ForceVolatile(true);
}

FSlateRect SWildernessMap::MapRect(const FVector2D& LocalSize) const
{
	const double Side = FMath::Max(1.0, FMath::Min(LocalSize.X - 2.0 * MarginSide, LocalSize.Y - MarginTop - MarginBottom));
	const double Left = (LocalSize.X - Side) * 0.5;
	const double Top = MarginTop + (LocalSize.Y - MarginTop - MarginBottom - Side) * 0.5;
	return FSlateRect(Left, Top, Left + Side, Top + Side);
}

TOptional<FVector2D> SWildernessMap::LocalToUV(const FGeometry& Geometry, const FVector2D& Local) const
{
	const FSlateRect Rect = MapRect(Geometry.GetLocalSize());
	const FVector2D UV = (Local - Rect.GetTopLeft()) / Rect.GetSize();
	if (UV.X < 0.0 || UV.X > 1.0 || UV.Y < 0.0 || UV.Y > 1.0)
	{
		return {};
	}
	return UV;
}

void SWildernessMap::SetCursorWorld(const FVector2D& WorldXY)
{
	if (const UWildernessMapData* D = Data.Get())
	{
		CursorUV = D->WorldToUV(WorldXY).ClampAxes(0.0, 1.0);
	}
}

FVector2D SWildernessMap::GetCursorWorld() const
{
	const UWildernessMapData* D = Data.Get();
	return D ? D->UVToWorld(CursorUV) : FVector2D::ZeroVector;
}

void SWildernessMap::Confirm(const TCHAR* Source)
{
	// Teleporting closes the map, which removes this widget from the viewport: stay alive until we return.
	const TSharedRef<SWidget> Self = AsShared();
	if (AWildernessCharacter* Character = Owner.Get())
	{
		Character->TeleportFromMap(GetCursorWorld(), Source);
	}
}

TOptional<FVector2D> SWildernessMap::WorldToAbsolute(const FVector2D& WorldXY) const
{
	const UWildernessMapData* D = Data.Get();
	if (!D || !LastGeometry.IsSet())
	{
		return {};
	}
	const FSlateRect Rect = MapRect(LastGeometry->GetLocalSize());
	const FVector2D Local = Rect.GetTopLeft() + D->WorldToUV(WorldXY) * Rect.GetSize();
	return FVector2D(LastGeometry->LocalToAbsolute(Local));
}

void SWildernessMap::Tick(const FGeometry& AllottedGeometry, const double InCurrentTime, const float InDeltaTime)
{
	LastGeometry = AllottedGeometry;

	// Something else took the focus (switching apps, a click outside): take it back, or no key would close the map.
	if (!HasUserFocus(UserIndex).IsSet())
	{
		FSlateApplication::Get().SetUserFocus(UserIndex, AsShared(), EFocusCause::SetDirectly);
		if (bHadFocus)
		{
			UE_LOG(LogTemp, Display, TEXT("Wilderness map: lost the input focus of user %d; took it back: %s"), UserIndex,
				HasUserFocus(UserIndex).IsSet() ? TEXT("yes") : TEXT("not yet"));
		}
	}
	bHadFocus = HasUserFocus(UserIndex).IsSet();
	const double Speed = StickCursorSpeed(Stick.Size());
	if (Speed > 0.0)
	{
		// Real seconds, so the speed does not depend on the frame rate. Stick Y is up; the picture's V is down.
		const FVector2D Dir = Stick.GetSafeNormal();
		CursorUV = (CursorUV + FVector2D(Dir.X, -Dir.Y) * (Speed / Data->WorldSize) * InDeltaTime).ClampAxes(0.0, 1.0);
	}
}

double SWildernessMap::StickCursorSpeed(double Tilt) const
{
	const UWildernessMapData* D = Data.Get();
	Tilt = FMath::Min(Tilt, 1.0);
	if (!D || D->WorldSize <= 0.0 || Tilt <= StickDeadZone)
	{
		return 0.0;
	}
	// Squared response: fine control near the dead zone, fast at full tilt.
	return D->WorldSize * StickSpeed * FMath::Square((Tilt - StickDeadZone) / (1.0 - StickDeadZone));
}

FReply SWildernessMap::OnKeyDown(const FGeometry& MyGeometry, const FKeyEvent& InKeyEvent)
{
	if (InKeyEvent.IsRepeat())
	{
		return FReply::Handled();
	}
	const FKey Key = InKeyEvent.GetKey();
	if (Key == EKeys::M || Key == EKeys::Escape || Key == EKeys::Gamepad_Special_Left || Key == EKeys::Gamepad_FaceButton_Right)
	{
		if (AWildernessCharacter* Character = Owner.Get())
		{
			Character->CloseMap(*Key.ToString());
		}
		return FReply::Handled();
	}
	if (Key == EKeys::Enter || Key == EKeys::Gamepad_FaceButton_Bottom)
	{
		Confirm(Key.IsGamepadKey() ? TEXT("gamepad") : TEXT("keyboard"));
		return FReply::Handled();
	}
	return FReply::Unhandled();
}

FReply SWildernessMap::OnAnalogValueChanged(const FGeometry& MyGeometry, const FAnalogInputEvent& InAnalogInputEvent)
{
	const FKey Key = InAnalogInputEvent.GetKey();
	if (Key == EKeys::Gamepad_LeftX)
	{
		Stick.X = InAnalogInputEvent.GetAnalogValue();
		return FReply::Handled();
	}
	if (Key == EKeys::Gamepad_LeftY)
	{
		Stick.Y = InAnalogInputEvent.GetAnalogValue();
		return FReply::Handled();
	}
	return FReply::Unhandled();
}

void SWildernessMap::OnFocusLost(const FFocusEvent& InFocusEvent)
{
	SLeafWidget::OnFocusLost(InFocusEvent);
	Stick = FVector2D::ZeroVector;
}

FReply SWildernessMap::OnMouseMove(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent)
{
#if !UE_BUILD_SHIPPING
	if (bIgnorePointerMotion && !MouseEvent.GetCursorDelta().IsZero())
	{
		++IgnoredPointerMoves;
		return FReply::Handled();
	}
#endif
	// Follow the mouse only when it moves. Slate also sends moves with the pointer at rest (every frame or two while it
	// is over the window); acting on those put the cursor back under the pointer each time and undid the stick.
	if (MouseEvent.GetCursorDelta().IsZero())
	{
		return FReply::Handled();
	}
	if (const TOptional<FVector2D> UV = LocalToUV(MyGeometry, MyGeometry.AbsoluteToLocal(MouseEvent.GetScreenSpacePosition())))
	{
		CursorUV = *UV;
	}
	return FReply::Handled();
}

FReply SWildernessMap::OnMouseButtonDown(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent)
{
	if (MouseEvent.GetEffectingButton() == EKeys::LeftMouseButton)
	{
		if (const TOptional<FVector2D> UV = LocalToUV(MyGeometry, MyGeometry.AbsoluteToLocal(MouseEvent.GetScreenSpacePosition())))
		{
			CursorUV = *UV;
			Confirm(TEXT("mouse"));
		}
	}
	return FReply::Handled();
}

FNavigationReply SWildernessMap::OnNavigation(const FGeometry& MyGeometry, const FNavigationEvent& InNavigationEvent)
{
	// Keep focus here: the stick moves the cursor, not the focus.
	return FNavigationReply::Stop();
}

int32 SWildernessMap::OnPaint(const FPaintArgs& Args, const FGeometry& AllottedGeometry, const FSlateRect& MyCullingRect,
	FSlateWindowElementList& OutDrawElements, int32 LayerId, const FWidgetStyle& InWidgetStyle, bool bParentEnabled) const
{
	const FVector2D Size = AllottedGeometry.GetLocalSize();
	const FSlateRect Rect = MapRect(Size);
	// Null if the data was freed (the owner holds it, so only if the owner is gone): draw the backdrop and the message only.
	const UWildernessMapData* Map = Data.Get();
	const FVector2D Origin = Rect.GetTopLeft();
	const double Side = Rect.GetSize().X;

	// Backdrop over the paused world, then the picture with a thin frame.
	FSlateDrawElement::MakeBox(OutDrawElements, LayerId, AllottedGeometry.ToPaintGeometry(), &WhiteBrush,
		ESlateDrawEffect::None, FLinearColor(0.02f, 0.03f, 0.04f, 0.92f));
	if (Map && Map->Image && MapBrush.GetResourceObject())
	{
		FSlateDrawElement::MakeBox(OutDrawElements, LayerId + 1, BoxAt(AllottedGeometry, Origin, FVector2D(Side)), &MapBrush);
	}
	const FVector2f TL(Origin), BR(Origin + FVector2D(Side));
	FSlateDrawElement::MakeLines(OutDrawElements, LayerId + 2, AllottedGeometry.ToPaintGeometry(),
		TArray<FVector2f>{TL, FVector2f(BR.X, TL.Y), BR, FVector2f(TL.X, BR.Y), TL}, ESlateDrawEffect::None,
		FLinearColor(0.8f, 0.8f, 0.75f), true, 1.5f);

	const int32 Layer = LayerId + 3;
	const FSlateFontInfo TitleFont = FCoreStyle::GetDefaultFontStyle("Bold", 18);
	const FSlateFontInfo LabelFont = FCoreStyle::GetDefaultFontStyle("Bold", 13);
	const FSlateFontInfo HelpFont = FCoreStyle::GetDefaultFontStyle("Regular", 13);
	auto ToLocal = [&](const FVector2D& WorldXY) { return Origin + (Map ? Map->WorldToUV(WorldXY) : FVector2D(0.5)) * Side; };

	if (!Map || !Map->Image)
	{
		Text(OutDrawElements, Layer, AllottedGeometry, Origin + FVector2D(20.0, 20.0),
			TEXT("Map picture missing: run Tools/make_map_image.py, then Tools/import_map.sh"), TitleFont, FLinearColor::White);
	}

	// Landmarks: a dot and the name beside it.
	if (Map)
	{
		for (const FWildernessMapLabel& Label : Map->Labels)
		{
			const FVector2D P = ToLocal(Label.WorldXY);
			FSlateDrawElement::MakeBox(OutDrawElements, Layer, BoxAt(AllottedGeometry, P - FVector2D(4.5), FVector2D(9.0)),
				&WhiteBrush, ESlateDrawEffect::None, Shadow);
			FSlateDrawElement::MakeBox(OutDrawElements, Layer + 1, BoxAt(AllottedGeometry, P - FVector2D(3.0), FVector2D(6.0)),
				&WhiteBrush, ESlateDrawEffect::None, FLinearColor::White);
			const FVector2D Extent = TextSize(Label.Text, LabelFont);
			// Right of the dot, or left of it near the picture's right edge.
			const double X = P.X + 9.0 + Extent.X < Origin.X + Side ? P.X + 9.0 : P.X - 9.0 - Extent.X;
			Text(OutDrawElements, Layer + 2, AllottedGeometry, FVector2D(X, P.Y - Extent.Y * 0.5), Label.Text, LabelFont,
				FLinearColor::White);
		}
	}

	// The cursor: a ring with cross hairs.
	{
		const FVector2D C = Origin + CursorUV * Side;
		TArray<FVector2f> Ring;
		for (int32 i = 0; i <= 24; ++i)
		{
			const double A = i * UE_DOUBLE_TWO_PI / 24.0;
			Ring.Add(FVector2f(C + FVector2D(FMath::Cos(A), FMath::Sin(A)) * 10.0));
		}
		Outlined(OutDrawElements, Layer + 3, AllottedGeometry, Ring, FLinearColor::White, 1.5f);
		for (const FVector2D& D : {FVector2D(1, 0), FVector2D(-1, 0), FVector2D(0, 1), FVector2D(0, -1)})
		{
			Outlined(OutDrawElements, Layer + 3, AllottedGeometry, {FVector2f(C + D * 4.0), FVector2f(C + D * 16.0)},
				FLinearColor::White, 1.5f);
		}
	}

	// You are here, drawn over the cursor (which starts on it): an arrow pointing the way the player faces (yaw 0 = +X = east = right; +Y = south = down).
	if (const AWildernessCharacter* Character = Owner.Get())
	{
		const FVector2D P = ToLocal(FVector2D(Character->GetActorLocation()));
		const double Yaw = FMath::DegreesToRadians(Character->GetControlRotation().Yaw);
		const FVector2D Dir(FMath::Cos(Yaw), FMath::Sin(Yaw));
		const FVector2D Perp(-Dir.Y, Dir.X);
		const FVector2D Tip = P + Dir * 26.0;
		const FVector2D Left = P - Dir * 15.0 + Perp * 15.0;
		const FVector2D Right = P - Dir * 15.0 - Perp * 15.0;
		const FVector2D Notch = P - Dir * 5.0;
		const FLinearColor ArrowColor(1.f, 0.25f, 0.1f);
		Outlined(OutDrawElements, Layer + 6, AllottedGeometry,
			{FVector2f(Tip), FVector2f(Left), FVector2f(Notch), FVector2f(Right), FVector2f(Tip)}, ArrowColor, 2.5f);
		// Fill it with a fan of lines from the tip.
		for (int32 i = 0; i <= 12; ++i)
		{
			const double T = i / 12.0;
			const FVector2D Edge = T < 0.5 ? FMath::Lerp(Left, Notch, T * 2.0) : FMath::Lerp(Notch, Right, T * 2.0 - 1.0);
			FSlateDrawElement::MakeLines(OutDrawElements, Layer + 8, AllottedGeometry.ToPaintGeometry(),
				TArray<FVector2f>{FVector2f(Tip), FVector2f(Edge)}, ESlateDrawEffect::None, ArrowColor, true, 2.5f);
		}
	}

	// Title and help.
	FString Title = TEXT("MAP");
	if (Map && Map->WorldSize > 0.0)
	{
		Title += FString::Printf(TEXT("   %.1f km square"), Map->WorldSize / 100000.0);
	}
	if (const AWildernessCharacter* Character = Owner.Get())
	{
		const double Km = FVector2D::Distance(GetCursorWorld(), FVector2D(Character->GetActorLocation())) / 100000.0;
		Title += FString::Printf(TEXT("   |   cursor %.1f km from you"), Km);
	}
	const FVector2D TitleSize = TextSize(Title, TitleFont);
	Text(OutDrawElements, Layer + 9, AllottedGeometry, FVector2D((Size.X - TitleSize.X) * 0.5, (MarginTop - TitleSize.Y) * 0.5),
		Title, TitleFont, FLinearColor::White);
	const FString Help = TEXT("Click or Enter / gamepad A: travel there      Left stick: move the cursor      M, Esc / gamepad View or B: close");
	const FVector2D HelpSize = TextSize(Help, HelpFont);
	Text(OutDrawElements, Layer + 9, AllottedGeometry,
		FVector2D((Size.X - HelpSize.X) * 0.5, Size.Y - MarginBottom + (MarginBottom - HelpSize.Y) * 0.5), Help, HelpFont,
		FLinearColor(0.85f, 0.85f, 0.85f));

	return Layer + 11;
}

void FWildernessMapInputGuard::OnMapOpened()
{
	bMapOpen = true;
	Held.Reset();
	LastPressed = FKey();
}

void FWildernessMapInputGuard::OnMapClosed()
{
	bMapOpen = false;
	Blocked = Held;
	CloseKey = LastPressed;
	RepressUntil = FPlatformTime::Seconds() + RepressSeconds;
}

bool FWildernessMapInputGuard::IsIdle() const
{
	return !bMapOpen && Blocked.IsEmpty() && FPlatformTime::Seconds() >= RepressUntil;
}

bool FWildernessMapInputGuard::OnPress(const FKey& Key, bool bRepeat)
{
	if (bMapOpen)
	{
		if (!bRepeat)
		{
			Held.Add(Key);
			LastPressed = Key;
		}
		return false; // the map handles it
	}
	const bool bRepress = Key == CloseKey && FPlatformTime::Seconds() < RepressUntil;
	bool bHeld = Blocked.Contains(Key);
	if (bHeld && !bRepeat && !bRepress)
	{
		// A held key sends only repeats: a fresh press means its release went elsewhere
		// (the app lost focus while it was down), so it is not held any more.
		Blocked.Remove(Key);
		bHeld = false;
	}
	if (!bHeld && !bRepress)
	{
		return false;
	}
	if (!bHeld)
	{
		Blocked.Add(Key); // pressed again right after closing the map: ignore it until released, repeats included
	}
	UE_LOG(LogTemp, Display, TEXT("Wilderness map: ignored %s%s (%s)"), *Key.ToString(), bRepeat ? TEXT(" repeat") : TEXT(""),
		bHeld ? TEXT("held since the map closed") : TEXT("pressed again right after it closed the map"));
	return true;
}

void FWildernessMapInputGuard::OnRelease(const FKey& Key)
{
	Held.Remove(Key);
	Blocked.Remove(Key);
}

bool FWildernessMapInputGuard::HandleKeyDownEvent(FSlateApplication& SlateApp, const FKeyEvent& InKeyEvent)
{
	return OnPress(InKeyEvent.GetKey(), InKeyEvent.IsRepeat());
}

bool FWildernessMapInputGuard::HandleKeyUpEvent(FSlateApplication& SlateApp, const FKeyEvent& InKeyEvent)
{
	OnRelease(InKeyEvent.GetKey());
	return false;
}

bool FWildernessMapInputGuard::HandleMouseButtonDownEvent(FSlateApplication& SlateApp, const FPointerEvent& MouseEvent)
{
	return OnPress(MouseEvent.GetEffectingButton(), false);
}

bool FWildernessMapInputGuard::HandleMouseButtonUpEvent(FSlateApplication& SlateApp, const FPointerEvent& MouseEvent)
{
	OnRelease(MouseEvent.GetEffectingButton());
	return false;
}

bool FWildernessMapInputGuard::HandleMouseButtonDoubleClickEvent(FSlateApplication& SlateApp, const FPointerEvent& MouseEvent)
{
	return OnPress(MouseEvent.GetEffectingButton(), false);
}
