#pragma once

#include "CoreMinimal.h"

class AWildernessCharacter;

#if !UE_BUILD_SHIPPING

/**
 * -MapInputTest=mouse, =gamepad, =fade or =cancel (with -MapTeleport=X,Y; only its first point), WILD-19 / WILD-20: drive the map through simulated
 * input sent into Slate the way the platform layer sends real input (FSlateApplication::Process*Event),
 * so it takes the same route as a real key, click or stick through the viewport, the player's Enhanced
 * Input mapping and the map widget.
 *
 * mouse:   M opens the map (paused?); M held with key repeats closes it and keeps it closed; M opens; every
 *          user's focus is cleared (as when switching apps) and the map must take it back; Escape closes;
 *          M opens; a double-click on the target point teleports there and its second click must not
 *          reach the game (no photo).
 * gamepad: the same with View, View held, View, B; then the left stick at a fixed tilt for 1 s must move the
 *          cursor its speed times the real time taken (at any frame rate); the stick steers the cursor to the
 *          target while the test also sends Slate's moves for a pointer resting on the map (they must not pull
 *          the cursor back under it); released, the cursor must stay put; pushed and then the focus cleared before
 *          its release, the cursor must stay put too (the map forgets the stick); A, held with repeats, teleports
 *          there without a jump. The map ignores moves of this Mac's real mouse pointer during the stick steps.
 * fade:    (WILD-20) the target is confirmed by script; from then until the fade-in ends W and Left Shift are held and
 *          the right stick pushed, and Space, P, Enter, gamepad A and the right trigger are tapped during the fade-out,
 *          while black once the player is set down, and during the fade-in: the player must not move, turn, jump,
 *          sprint, enter photo mode or take a photo. After the fade the same held input must walk and turn the player,
 *          and Space must jump (so the input did reach the game). Quits when done.
 * cancel:  (WILD-20) the target is confirmed by script; 0.1 s into the fade-out M reopens the map (the fade must hold
 *          while it is open), Escape closes it without a choice: the teleport is cancelled, the screen fades back in
 *          and the player stays where they were. Quits when done.
 * Each step logs "Wilderness map input test (<mode>): PASS/FAIL ..."; the last line sums them up.
 * Runs on the core ticker (real time), so it keeps going while the game is paused.
 */
void WildernessRunMapInputTest(AWildernessCharacter* Character, const FString& Mode, const FVector2D& TargetXY);

#endif // !UE_BUILD_SHIPPING
