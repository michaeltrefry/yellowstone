#!/usr/bin/env python3
"""Unit tests for check_fab.py: python3 Tools/test_check_fab.py
Builds throwaway git repos with synthetic files in a temp dir."""
import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_fab  # noqa: E402


def name_table(*names):
    """Synthetic package bytes holding FName entries (int32 length + ANSI + NUL)."""
    return b"\xc1\x83\x2a\x9e" + b"".join(
        struct.pack("<i", len(n) + 1) + n.encode() + b"\x00" for n in names
    )


class CheckFab(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.git("init", "-q")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, stdout=subprocess.DEVNULL)

    def add(self, path, data):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)
        self.git("add", "-f", path)

    def add_lfs(self, path, data):
        """Stage an LFS pointer and put the real bytes in the LFS store."""
        oid = hashlib.sha256(data).hexdigest()
        obj = check_fab.lfs_object(self.root, oid)
        os.makedirs(os.path.dirname(obj), exist_ok=True)
        with open(obj, "wb") as f:
            f.write(data)
        pointer = ("version https://git-lfs.github.com/spec/v1\noid sha256:%s\nsize %d\n" % (oid, len(data))).encode()
        self.add(path, pointer)

    def test_unknown_top_level_folder_fails(self):
        self.add("Content/StylizedProvence/Meshes/SM_Tree.uasset", b"x")
        problems = check_fab.check(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("not one of the project's own", problems[0])

    def test_loose_content_file_fails(self):
        self.add("Content/Loose.uasset", b"x")
        self.assertEqual(len(check_fab.check(self.root)), 1)

    def test_own_folders_pass(self):
        for d in ("Maps", "Terrain", "Water", "Nature", "PCG", "__ExternalActors__", "__ExternalObjects__", "Test"):
            self.add("Content/%s/a.txt" % d, b"x")
        self.assertEqual(check_fab.check(self.root), [])

    def test_plugin_content_not_allowlisted(self):
        self.add("Plugins/Foo/Content/Anything/a.txt", b"x")
        self.assertEqual(check_fab.check(self.root), [])

    def test_clean_layer_asset_passes(self):
        self.add_lfs("Content/Maps/Tetons_HLODLayer_Merged.uasset",
                     name_table("HLODLayer", "WorldPartitionHLODSourceActors", "HLODBuilderSettings"))
        self.add("Source/a.cpp", b"int x;")
        self.assertEqual(check_fab.check(self.root), [])

    def test_fab_folder_fails(self):
        self.add("Content/Fab/Tree/T_Bark.uasset", b"x")
        self.add("Content/Megascans/a.txt", b"x")
        self.add("Content/MSPresets/a.txt", b"x")
        self.assertEqual(len(check_fab.check(self.root)), 3)

    def test_hlod_folder_fails(self):
        self.add("Content/Maps/Tetons/HLOD/SM_HLOD_0.uasset", b"x")
        self.assertEqual(len(check_fab.check(self.root)), 1)

    def test_hlod_actor_in_lfs_fails(self):
        self.add_lfs("Content/__ExternalActors__/Maps/Tetons/A/BC/XYZ.uasset",
                     name_table("WorldPartitionHLOD", "StaticMesh"))
        problems = check_fab.check(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("WorldPartitionHLOD", problems[0])

    def test_hlod_actor_plain_blob_fails(self):
        self.add("Content/Maps/a.uasset", name_table("WorldPartitionHLOD"))
        self.assertEqual(len(check_fab.check(self.root)), 1)

    def test_hlod_proxy_fails(self):
        self.add("Content/Maps/a.uasset", name_table("HLODProxy"))
        self.assertEqual(len(check_fab.check(self.root)), 1)

    def test_hlod_external_resources_fails(self):
        self.add_lfs("Content/Maps/Tetons/Res.uasset", name_table("HLODActorExternalResources", "StaticMesh"))
        problems = check_fab.check(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("HLODActorExternalResources", problems[0])

    def test_plugin_content_root(self):
        self.add("Plugins/Foo/Content/Fab/a.uasset", b"x")
        self.add("Plugins/Foo/Content/Megascans/b.txt", b"x")
        self.add("Plugins/Foo/Content/Maps/HLOD/c.uasset", b"x")
        self.add("Plugins/Foo/Content/Ok/d.uasset", b"x")
        self.add("Plugins/Fab/Source/e.cpp", b"x")
        self.assertEqual(len(check_fab.check(self.root)), 3)

    def test_missing_lfs_object_fails_closed(self):
        self.add("Content/Maps/a.uasset",
                 b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"0" * 64 + b"\nsize 5\n")
        self.assertIn("could not verify", check_fab.check(self.root)[0])

    def test_staged_mode_only_sees_staged(self):
        self.add("Content/Fab/a.uasset", b"x")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "m")
        self.assertEqual(check_fab.check(self.root, staged=True), [])
        self.add("Content/Fab/b.uasset", b"x")
        self.assertEqual(len(check_fab.check(self.root, staged=True)), 1)


if __name__ == "__main__":
    unittest.main()
