#pragma once

#include "CoreMinimal.h"

class AActor;
class UWorld;

/**
 * The landscape grass check (WILD-5), run by -GroundCoverCheck with -AutoPhoto just before
 * the photo, once the grass around the camera has grown. Grass components keep no
 * per-instance data on the CPU, only their cluster tree: each leaf cluster's bounds and
 * instance count. So the check:
 * - counts the grass components whose collision is on (expected 0);
 * - sweeps the player's capsule from four sides through the centres of up to
 *   SamplesPerMesh leaf clusters of each grass mesh (a few plants each) and counts the
 *   sweeps a grass component blocks (expected 0);
 * - writes every leaf cluster (min x, min y, max x, max y, instance count; float32) to
 *   Saved/Ground/cover_clusters.bin and the mesh path and cluster count of each group to
 *   cover_clusters.json; Tools/ground_cover.py --check-lakes counts the clusters whose
 *   bounds touch a lake outline (expected 0).
 * Logs "Wilderness ground check: ..." lines. Returns false if anything blocked.
 */
bool WildernessRunGroundCoverCheck(UWorld* World, const AActor* Player, int32 SamplesPerMesh = 60);
