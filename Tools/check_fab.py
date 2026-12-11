#!/usr/bin/env python3
"""Fail if Fab / Megascans content or built World Partition HLODs are committed.

This repo is public and Fab / Megascans assets are not redistributable. HLOD
meshes and textures that Unreal builds from Fab meshes are derived from them, so
they are kept out too.

    python3 Tools/check_fab.py            # every tracked file (what main holds)
    python3 Tools/check_fab.py --staged   # files staged for the next commit (pre-commit hook)

Exit status 0 = clean, 1 = violation (or a file that could not be verified).
Standard library only. Install the hook with `sh Tools/install_hooks.sh`.

What counts as a violation:
  0. Path: a top-level Content/ entry (folder or loose file) not in OWN_CONTENT_DIRS.
  1. Path: any directory under a Content/ root (the project's or a plugin's) named Fab, Megascans or MSPresets (the
     Fab plugin imports to /Game/Fab; Quixel Bridge used /Game/Megascans and
     /Game/MSPresets), or named HLOD / HLODs / __HLOD__ (where built HLOD
     resources may be saved; see docs/HANDOFF.md).
  2. Content: a .uasset / .umap whose name table holds the class name
     WorldPartitionHLOD (a built World Partition HLOD actor; class
     AWorldPartitionHLOD in Engine/Source/Runtime/Engine/Public/WorldPartition/
     HLOD/HLODActor.h) or HLODProxy (the older Hierarchical LOD proxy asset).
     HLOD *layer* assets (class HLODLayer) are settings only and pass.
"""
import mmap
import os
import re
import struct
import subprocess
import sys

# The project's own top-level entries under Content/ (case-insensitive). Anything
# else there fails: an Unreal-format Fab pack added from the Epic Games Launcher
# lands in Content/<PackName>/. If a folder is really ours, add it here.
OWN_CONTENT_DIRS = {
    "maps", "terrain", "water", "nature", "pcg",
    "__externalactors__", "__externalobjects__",
    "test",  # git-ignored scratch from Tools/test_*.py
}
FAB_DIRS = {"fab", "megascans", "mspresets"}
HLOD_DIRS = {"hlod", "hlods", "__hlod__"}
# FName entries in a package's name table are an int32 length (including the
# terminating NUL) followed by the ANSI characters, so the length prefix makes
# this an exact-name match: "WorldPartitionHLODSourceActors" does not hit.
HLOD_CLASS_NAMES = ("WorldPartitionHLOD", "HLODActorExternalResources", "HLODProxy")
HLOD_NEEDLES = {
    n: struct.pack("<i", len(n) + 1) + n.encode("ascii") + b"\x00" for n in HLOD_CLASS_NAMES
}
SCAN_EXTS = (".uasset", ".umap")
LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"
LFS_OID = re.compile(rb"^oid sha256:([0-9a-f]{64})$", re.M)


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, stdout=subprocess.PIPE).stdout


def list_files(root, staged):
    if staged:
        out = git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    else:
        out = git(root, "ls-files", "-z")
    return [p.decode("utf-8", "surrogateescape") for p in out.split(b"\0") if p]


def path_violation(path):
    parts = path.replace("\\", "/").split("/")
    # any Content root: Content/ or Plugins/<name>/Content/
    roots = [i for i, d in enumerate(parts[:-1]) if d.lower() == "content"]
    if not roots:
        return None
    for d in parts[roots[0] + 1:-1]:
        if d.lower() in FAB_DIRS:
            return "is under a Fab / Megascans folder (%s/)" % d
        if d.lower() in HLOD_DIRS:
            return "is under an HLOD folder (%s/), where built HLOD meshes and textures are saved" % d
    if roots[0] == 0 and len(parts) > 1 and parts[1].lower() not in OWN_CONTENT_DIRS:
        return ("is under Content/%s, which is not one of the project's own folders (a Fab pack "
                "added from the Launcher lands there, and .gitignore ignores it). Unstage it and do not "
                "force-add Fab packs; if the folder really is ours, add it to OWN_CONTENT_DIRS in "
                "Tools/check_fab.py and to the .gitignore allowlist" % parts[1])
    return None


def lfs_object(root, oid):
    common = git(root, "rev-parse", "--git-common-dir").decode().strip()
    return os.path.join(root, common, "lfs", "objects", oid[:2], oid[2:4], oid)


def find_hlod_class(data):
    return next((n for n, needle in HLOD_NEEDLES.items() if data.find(needle) != -1), None)


def hlod_class_in(root, path):
    """Return the HLOD class name found in the file's real bytes, None if clean.

    The staged / indexed blob of an LFS file is only a pointer, so the real bytes
    come from the LFS object store, or failing that the working-tree file.
    Raises OSError if the real bytes cannot be found."""
    blob = git(root, "show", ":" + path)
    if not blob.startswith(LFS_POINTER):
        return find_hlod_class(blob)
    m = LFS_OID.search(blob)
    if not m:
        raise OSError("unreadable LFS pointer")
    oid = m.group(1).decode()
    real = lfs_object(root, oid)
    if not os.path.exists(real):
        real = os.path.join(root, path)
        if not os.path.isfile(real):
            raise OSError("LFS object %s not available; run `git lfs pull`" % oid[:12])
        with open(real, "rb") as f:
            if f.read(len(LFS_POINTER)) == LFS_POINTER:
                raise OSError("LFS object %s not available; run `git lfs pull`" % oid[:12])
    if os.path.getsize(real) == 0:
        return None
    with open(real, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        return find_hlod_class(mm)


def check(root, staged=False):
    """Return a list of 'path: reason' strings; empty means clean."""
    problems = []
    for path in list_files(root, staged):
        why = path_violation(path)
        if why:
            problems.append("%s: %s" % (path, why))
            continue
        if path.lower().endswith(SCAN_EXTS):
            try:
                cls = hlod_class_in(root, path)
            except (OSError, subprocess.CalledProcessError) as e:
                problems.append("%s: could not verify (%s)" % (path, e))
                continue
            if cls:
                problems.append("%s: built World Partition HLOD (name table has class %s)" % (path, cls))
    return problems


def main(argv):
    staged = "--staged" in argv
    root = git(os.getcwd(), "rev-parse", "--show-toplevel").decode().strip()
    problems = check(root, staged)
    if problems:
        print("check_fab: Fab / HLOD content must not be committed (public repo, E1):", file=sys.stderr)
        for p in problems:
            print("  " + p, file=sys.stderr)
        print("Unstage every HLOD package (the actor and its resources) and Fab file: git restore --staged <path>; add the folder to .gitignore.", file=sys.stderr)
        return 1
    print("check_fab: ok (%s)" % ("staged files" if staged else "all tracked files"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
