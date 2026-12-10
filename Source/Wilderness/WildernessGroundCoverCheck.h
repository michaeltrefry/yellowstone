#pragma once

#include "CoreMinimal.h"

class AActor;
class UWorld;

/**
 * The landscape grass check (WILD-5), run by -GroundCoverCheck with -AutoPhoto just before
 * the photo, once the grass around the camera has grown. Grass components keep no
 * per-instance data on the CPU, only their cluster tree: each leaf cluster's bounds and
 * instance count. So the check:
 * - counts the grass components that would block the player: query collision on and a
 *   Block response to the Pawn channel (expected 0);
 * - sweeps the player's capsule from four sides through the centres of up to
 *   SamplesPerMesh leaf clusters of each grass mesh (a few plants each), against that
 *   cluster's grass component alone (so terrain in front hides nothing), and counts the
 *   sweeps it blocks (expected 0);
 * - writes every leaf cluster (min x, min y, max x, max y, instance count; float32) to
 *   Saved/Ground/cover_clusters.bin and the mesh path and cluster count of each group to
 *   cover_clusters.json; Tools/ground_cover.py --check-lakes counts the clusters inside a
 *   lake outline and fails on any (clusters straddling a shore are only reported).
 * With -GroundCoverCheckCollide it first turns collision on for every grass component, to
 * show that the check then fails.
 * Logs "Wilderness ground check: ..." lines. Returns false if any grass blocks the player,
 * or if it found no grass components or no instances.
 */
bool WildernessRunGroundCoverCheck(UWorld* World, const AActor* Player, int32 SamplesPerMesh = 60);
