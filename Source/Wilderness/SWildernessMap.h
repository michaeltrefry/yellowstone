#pragma once

#include "CoreMinimal.h"
#include "Brushes/SlateColorBrush.h"
#include "Framework/Application/IInputProcessor.h"
#include "InputCoreTypes.h"
#include "Styling/SlateBrush.h"
#include "Widgets/SLeafWidget.h"

class AWildernessCharacter;
class UWildernessMapData;

/**
 * The full-screen map (WILD-19): the terrain picture, landmark labels, an arrow at the player's
 * position pointing the way they face, and a cursor. Choosing a point (left click, Enter or the
 * gamepad's bottom face button) asks the owner to travel there; the gamepad's left stick moves the
 * cursor. M, Escape, the gamepad's View button or its right face button close it.
 *
 * The owner holds the map data (and so the picture) in a UPROPERTY; the widget keeps only a weak
 * pointer and draws nothing from it once it is gone. While the map is open it takes the user's focus
 * back every tick if something else took it (e.g. after switching apps), so M / Esc / B / View work.
 */
class WILDERNESS_API SWildernessMap : public SLeafWidget
{
public:
	SLATE_BEGIN_ARGS(SWildernessMap) {}
		SLATE_ARGUMENT(const UWildernessMapData*, Data)
		SLATE_ARGUMENT(TWeakObjectPtr<AWildernessCharacter>, Owner)
		/** The Slate user whose focus the map holds (the owner's local player). */
		SLATE_ARGUMENT_DEFAULT(int32, UserIndex) = 0;
	SLATE_END_ARGS()

	void Construct(const FArguments& InArgs);

	/** Put the cursor on a world point (X / Y, cm), clamped to the map. */
	void SetCursorWorld(const FVector2D& WorldXY);
	FVector2D GetCursorWorld() const;

	/** Travel to the cursor. Source names the input in the log ("mouse", "gamepad", "script"). */
	void Confirm(const TCHAR* Source);

	/** Where a world point is on screen (Slate absolute coordinates), as last painted; unset before the first paint. */
	TOptional<FVector2D> WorldToAbsolute(const FVector2D& WorldXY) const;

	/** How fast the left stick moves the cursor at a tilt of 0..1, world cm per real second (0 in the dead zone). */
	double StickCursorSpeed(double Tilt) const;

#if !UE_BUILD_SHIPPING
	/** -MapInputTest: ignore (and count) mouse moves with a non-zero delta, so someone using this Mac's mouse cannot move the cursor. */
	void SetIgnorePointerMotion(bool bIgnore) { bIgnorePointerMotion = bIgnore; }
	int32 GetIgnoredPointerMoves() const { return IgnoredPointerMoves; }
#endif

	// SWidget
	virtual FVector2D ComputeDesiredSize(float) const override { return FVector2D(1.0, 1.0); }
	virtual int32 OnPaint(const FPaintArgs& Args, const FGeometry& AllottedGeometry, const FSlateRect& MyCullingRect,
		FSlateWindowElementList& OutDrawElements, int32 LayerId, const FWidgetStyle& InWidgetStyle,
		bool bParentEnabled) const override;
	virtual void Tick(const FGeometry& AllottedGeometry, const double InCurrentTime, const float InDeltaTime) override;
	virtual bool SupportsKeyboardFocus() const override { return true; }
	virtual FReply OnKeyDown(const FGeometry& MyGeometry, const FKeyEvent& InKeyEvent) override;
	virtual FReply OnAnalogValueChanged(const FGeometry& MyGeometry, const FAnalogInputEvent& InAnalogInputEvent) override;
	/** Forget the stick: its release may go to whatever has the focus now, which would leave the cursor drifting. */
	virtual void OnFocusLost(const FFocusEvent& InFocusEvent) override;
	virtual FReply OnMouseMove(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override;
	virtual FReply OnMouseButtonDown(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override;
	virtual FNavigationReply OnNavigation(const FGeometry& MyGeometry, const FNavigationEvent& InNavigationEvent) override;

private:
	/** The square the picture fills, in the widget's local space. */
	FSlateRect MapRect(const FVector2D& LocalSize) const;

	/** The picture position (0..1) under a local point, or unset outside the picture. */
	TOptional<FVector2D> LocalToUV(const FGeometry& Geometry, const FVector2D& Local) const;

	TWeakObjectPtr<const UWildernessMapData> Data;
	TWeakObjectPtr<AWildernessCharacter> Owner;
	int32 UserIndex = 0;

	/** The map had the focus last tick (to log when it takes it back). */
	bool bHadFocus = true;

	FSlateBrush MapBrush;
	FSlateColorBrush WhiteBrush = FSlateColorBrush(FLinearColor::White);

	/** Cursor position on the picture, 0..1 across and down. */
	FVector2D CursorUV = FVector2D(0.5, 0.5);

	/** The gamepad's left stick (X right, Y up), -1..1. Zero when the map opens (a new widget each time) and when it loses
	 *  the focus. */
	FVector2D Stick = FVector2D::ZeroVector;

	/** Geometry of the last tick, for WorldToAbsolute. */
	TOptional<FGeometry> LastGeometry;

#if !UE_BUILD_SHIPPING
	bool bIgnorePointerMotion = false;
	int32 IgnoredPointerMoves = 0;
#endif
};

/**
 * Keeps the key or button that closed the map from reaching the game (WILD-19). Registered as a Slate input
 * pre-processor while the map is open, it notes the keys and mouse buttons pressed on the map. When the map
 * closes, those still held are ignored until released (OS key repeats of M or View would reopen the map,
 * a held gamepad A would jump, a held Enter would take a photo), and the one that closed it is also ignored
 * for RepressSeconds after (the second click of a double-click would take a photo). Key and button releases
 * always pass. The owner unregisters it once IsIdle().
 */
class WILDERNESS_API FWildernessMapInputGuard : public IInputProcessor
{
public:
	static constexpr double RepressSeconds = 0.3;

	void OnMapOpened();
	void OnMapClosed();
	/** Map closed, nothing held, and the re-press window over. */
	bool IsIdle() const;

	virtual void Tick(const float DeltaTime, FSlateApplication& SlateApp, TSharedRef<ICursor> Cursor) override {}
	virtual bool HandleKeyDownEvent(FSlateApplication& SlateApp, const FKeyEvent& InKeyEvent) override;
	virtual bool HandleKeyUpEvent(FSlateApplication& SlateApp, const FKeyEvent& InKeyEvent) override;
	virtual bool HandleMouseButtonDownEvent(FSlateApplication& SlateApp, const FPointerEvent& MouseEvent) override;
	virtual bool HandleMouseButtonUpEvent(FSlateApplication& SlateApp, const FPointerEvent& MouseEvent) override;
	virtual bool HandleMouseButtonDoubleClickEvent(FSlateApplication& SlateApp, const FPointerEvent& MouseEvent) override;
	virtual const TCHAR* GetDebugName() const override { return TEXT("WildernessMapInputGuard"); }

private:
	/** True to swallow the press. */
	bool OnPress(const FKey& Key, bool bRepeat);
	void OnRelease(const FKey& Key);

	bool bMapOpen = false;
	/** Pressed while the map was open and not yet released. */
	TSet<FKey> Held;
	/** The last key pressed while the map was open (the one that closed it). */
	FKey LastPressed;
	/** Ignored until released. */
	TSet<FKey> Blocked;
	FKey CloseKey;
	double RepressUntil = 0.0;
};
