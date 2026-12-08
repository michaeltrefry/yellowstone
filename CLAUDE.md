# Wilderness — agent notes

A mission-free, walkable national-park world (Grand Teton / Yellowstone) in
Unreal Engine 5.8: first-person exploring, swimming, and a photo mode. Read
**[docs/HANDOFF.md](docs/HANDOFF.md)** first: current state, how to build and
test, what's next, and the traps already hit.

Hard rules:

- **This repo is public.** Never commit Fab / Megascans / Marketplace assets
  (not redistributable). Ask the user to make the repo private first if they
  want those in version control.
- **Never build landscapes with `-nullrhi`.** Landscape edit layers merge on the
  GPU; without a renderer the terrain saves flat.
- **Look at the result.** A clean log is not proof: take an in-game photo
  (`-AutoPhoto`, see HANDOFF) and look at it before calling visual work done.
- **Iterate small.** Use the 1/8-scale test map (`Tools/test_water.py`, ~2 min),
  not the full Tetons rebuild (~30 min, ~400 MB of new LFS data per push).
- Commit messages: write the message file as UTF-8 **without** a BOM (PowerShell
  5.1 `Set-Content -Encoding utf8` adds one, which ended up in commit `0057b15`).
