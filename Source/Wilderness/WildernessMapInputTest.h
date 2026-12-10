#pragma once

#include "CoreMinimal.h"

class AWildernessCharacter;

#if !UE_BUILD_SHIPPING

/**
 * -MapInputTest=mouse or =gamepad (with -MapTeleport=X,Y), WILD-19: drive the map through simulated
 * input sent into Slate the way the platform layer sends real input (FSlateApplication::Process*Event),
 * so it takes the same route as a real key, click or stick through the viewport, the player's Enhanced
 * Input mapping and the map widget.
 *
 * mouse:   M opens the map (paused?); M held with key repeats closes it and keeps it closed; M opens; every
 *          user's focus is cleared (as when switching apps) and the map must take it back; Escape closes;
 *          M opens; a double-click on the target point teleports there and its second click must not
 *          reach the game (no photo).
 * gamepad: the same with View, View held, View, B; then the left stick moves the cursor to the target and
 *          A, held with repeats, teleports there without a jump.
 * Each step logs "Wilderness map input test (<mode>): PASS/FAIL ..."; the last line sums them up.
 * Runs on the core ticker (real time), so it keeps going while the game is paused.
 */
void WildernessRunMapInputTest(AWildernessCharacter* Character, const FString& Mode, const FVector2D& TargetXY);

#endif // !UE_BUILD_SHIPPING
