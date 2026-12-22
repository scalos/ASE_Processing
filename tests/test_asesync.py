#!/usr/bin/env python3
"""Tests for tools/asesync (docs/asesync.md).

A local folder stands in for the cluster: the ssh command is a script that runs the remote
command locally, so listings (GNU find) and transfers (rsync over the fake ssh) take the real
code path. Needs rsync 3.x and GNU find (gfind): brew install rsync findutils.
Run: python3 tests/test_asesync.py   (or python3 -m unittest tests/test_asesync.py)
"""
import fcntl
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODE = os.path.join(REPO, "tools", "asesync")
sys.path.insert(0, CODE)
sys.dont_write_bytecode = True
import asesync as A  # noqa: E402

SCRIPT = os.path.join(CODE, "asesync.py")
GFIND = shutil.which("gfind") or (shutil.which("find") if sys.platform != "darwin" else None)
try:
    RSYNC = A.find_rsync(dict(A.DEFAULTS))
except A.AseError:
    RSYNC = None

FAKESSH = """#!/bin/sh
# fake ssh: skip options and the host, run the command here
while [ $# -gt 0 ]; do case "$1" in -*) shift ;; *) break ;; esac; done
shift
exec /bin/sh -c "$*"
"""

T0 = 1700000000     # cluster file times


@unittest.skipUnless(GFIND and RSYNC, "needs GNU find (gfind) and rsync 3.x")
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="asesync_test_"))
        self.remote = os.path.join(self.tmp, "cluster", "ase")
        os.makedirs(self.remote)
        self.local = os.path.join(self.tmp, "mirror")
        self.ssh = os.path.join(self.tmp, "fakessh")
        with open(self.ssh, "w") as f:
            f.write(FAKESSH)
        os.chmod(self.ssh, 0o755)
        self.cfg = os.path.join(self.tmp, "config")
        self.config()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def config(self, **extra):
        opts = dict(A.DEFAULTS)                          # every setting, as install.sh writes it
        opts.update(host="fakehost", remote_root=self.remote, local_root=self.local,
                    ssh_cmd=self.ssh, rsync=RSYNC, remote_rsync=RSYNC, remote_find=GFIND,
                    include="")
        opts.update(extra)
        with open(self.cfg, "w") as f:
            f.write("# test config\n")
            for k, v in opts.items():
                f.write(f"{k}={v}\n")

    def put(self, rel, data=b"x", mtime=T0):
        p = os.path.join(self.remote, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        os.utime(p, (mtime, mtime))
        return p

    def run_cmd(self, cmd, *args, rc=0, cwd=None):
        env = dict(os.environ, ASESYNC_CONFIG=self.cfg, ASESYNC_TMP=os.path.join(self.tmp, "cache"))
        r = subprocess.run([sys.executable, SCRIPT, cmd, *args], capture_output=True, text=True,
                           env=env, cwd=cwd or self.tmp)
        if rc is not None:
            self.assertEqual(r.returncode, rc, f"{cmd} {args}\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}")
        return r

    def L(self, rel):
        return os.path.join(self.local, rel)

    def read(self, rel, root=None):
        with open(os.path.join(root or self.local, rel), "rb") as f:
            return f.read()

    def state(self):
        p = os.path.join(self.local, ".asesync", "state.tsv")
        out = {}
        if os.path.exists(p):
            with open(p) as f:
                for line in f:
                    if not line.startswith("#"):
                        r, s, m = line.rstrip("\n").split("\t")
                        out[A.unesc(r)] = int(s)
        return out

    def assertPlaceholder(self, rel, size):
        p = self.L(rel)
        self.assertTrue(A.is_placeholder(p), f"{rel} should be a placeholder")
        self.assertEqual(os.path.getsize(p), 0)
        self.assertTrue(A.getx(p, A.XATTR).startswith(f"{size}\t".encode()))
        self.assertNotIn(rel, self.state())

    def assertDownloaded(self, rel):
        self.assertFalse(A.is_placeholder(self.L(rel)))
        self.assertEqual(self.read(rel), self.read(rel, self.remote))
        self.assertIsNone(A.getx(self.L(rel), A.XATTR))
        self.assertIn(rel, self.state())


class TestSync(Base):
    def test_new_file_becomes_placeholder(self):
        self.put("S1/session_ase/ase_e1_proc.nii.gz", b"y" * 1000)
        self.run_cmd("sync")
        p = self.L("S1/session_ase/ase_e1_proc.nii.gz")
        self.assertPlaceholder("S1/session_ase/ase_e1_proc.nii.gz", 1000)
        self.assertEqual(int(os.path.getmtime(p)), T0)
        if sys.platform == "darwin":
            self.assertEqual(A.getx(p, A.TAG_XATTR), A.GRAY_TAG)
        self.assertTrue(os.path.isdir(self.L("S1/session_ase")))

    def test_empty_remote_dirs_are_mirrored(self):
        os.makedirs(os.path.join(self.remote, "S1", "empty"))
        self.run_cmd("sync")
        self.assertTrue(os.path.isdir(self.L("S1/empty")))

    def test_auto_pull_small_review_files_only(self):
        self.put("S1/a_manifest.json", b'{"a": 1}')
        self.put("S1/motion.1D", b"0 0 0\n")
        self.put("S1/summary.mat", b"m" * 100)
        self.put("S1/big.json", b"b" * 6_000_000)          # over the 5 MB cap
        self.put("S1/map.nii.gz", b"n" * 100)              # not an auto-pull type
        r = self.run_cmd("sync")
        for rel in ("S1/a_manifest.json", "S1/motion.1D", "S1/summary.mat"):
            self.assertDownloaded(rel)
        self.assertPlaceholder("S1/big.json", 6_000_000)
        self.assertPlaceholder("S1/map.nii.gz", 100)
        self.assertIn("Downloaded 3 files", r.stdout)

    def test_dry_run_changes_nothing(self):
        self.put("S1/a.json")
        r = self.run_cmd("sync", "--dry-run")
        self.assertIn("1 placeholders would be added", r.stdout)
        self.assertFalse(os.path.exists(self.local))

    def test_subtree_only(self):
        self.put("S1/a.nii")
        self.put("S2/b.nii")
        self.run_cmd("sync", "S1")
        self.assertTrue(os.path.exists(self.L("S1/a.nii")))
        self.assertFalse(os.path.exists(self.L("S2/b.nii")))
        self.run_cmd("sync")                                # a later full sync keeps S1 and adds S2
        self.assertPlaceholder("S1/a.nii", 1)
        self.assertPlaceholder("S2/b.nii", 1)

    def test_deleted_cluster_file(self):
        self.put("S1/p.nii", b"p" * 10)
        self.put("S1/d.json", b"{}")
        self.run_cmd("sync")
        self.assertDownloaded("S1/d.json")
        os.remove(os.path.join(self.remote, "S1/p.nii"))
        os.remove(os.path.join(self.remote, "S1/d.json"))
        r = self.run_cmd("sync")
        self.assertFalse(os.path.lexists(self.L("S1/p.nii")))       # placeholder removed
        self.assertEqual(self.read("S1/d.json"), b"{}")              # download kept
        self.assertIn("Newly orphaned", r.stdout)
        r = self.run_cmd("status")
        self.assertIn("S1/d.json", r.stdout)
        self.assertRegex(r.stdout, r"orphaned\s+1")

    def test_removed_folder_goes_when_only_placeholders(self):
        self.put("S1/x/a.nii")
        self.run_cmd("sync")
        shutil.rmtree(os.path.join(self.remote, "S1/x"))
        self.run_cmd("sync")
        self.assertFalse(os.path.exists(self.L("S1/x")))

    def test_local_only_files_untouched(self):
        self.put("S1/a.nii")
        self.run_cmd("sync")
        mine = self.L("S1/notes.txt")
        with open(mine, "w") as f:
            f.write("mine")
        self.run_cmd("sync")
        self.assertEqual(self.read("S1/notes.txt"), b"mine")
        r = self.run_cmd("status")
        self.assertRegex(r.stdout, r"local only\s+1")

    def test_local_file_at_cluster_path_is_a_conflict(self):
        os.makedirs(self.L("S1"))
        with open(self.L("S1/a.nii"), "w") as f:
            f.write("my own")
        self.put("S1/a.nii", b"cluster version")
        r = self.run_cmd("sync")
        self.assertIn("Conflicts", r.stdout)
        self.assertEqual(self.read("S1/a.nii"), b"my own")
        r = self.run_cmd("pull", "S1/a.nii")
        self.assertEqual(self.read("S1/a.nii"), b"my own")
        self.run_cmd("pull", "S1/a.nii", "--force")
        self.assertDownloaded("S1/a.nii")

    def test_pull_adopts_identical_unrecorded_file(self):
        self.put("S1/a.nii", b"same")                     # e.g. downloaded by a killed pull
        self.run_cmd("sync")
        os.unlink(self.L("S1/a.nii"))
        shutil.copy2(os.path.join(self.remote, "S1/a.nii"), self.L("S1/a.nii"))
        r = self.run_cmd("pull", "S1/a.nii")
        self.assertNotIn("did not make", r.stdout)
        self.assertDownloaded("S1/a.nii")
        with unittest.mock.patch.dict(os.environ, ASESYNC_CONFIG=self.cfg):
            m = A.Mirror(A.load_config())                # pull without a fresh listing (hemolocal)
        m.load()
        del m.state["S1/a.nii"]
        res = m.pull(["S1/a.nii"], quiet=True)
        self.assertEqual((res["adopted"], res["conflicts"]), (1, []))

    def test_placeholder_without_marker_is_restored(self):
        self.put("S1/a.nii", b"cluster data")
        self.run_cmd("sync")
        A.rmx(self.L("S1/a.nii"), A.XATTR)      # as Dropbox delivers it to another computer
        self.assertFalse(A.is_placeholder(self.L("S1/a.nii")))
        r = self.run_cmd("sync", "--dry-run")
        self.assertIn("1 placeholders would be given back their marker", r.stdout)
        self.assertNotIn("Conflicts", r.stdout)
        self.assertFalse(A.is_placeholder(self.L("S1/a.nii")))
        r = self.run_cmd("sync")
        self.assertIn("1 placeholders given back their marker", r.stdout)
        self.assertPlaceholder("S1/a.nii", len(b"cluster data"))
        A.rmx(self.L("S1/a.nii"), A.XATTR)      # pull from the listing alone works too
        self.run_cmd("pull", "S1/a.nii")
        self.assertDownloaded("S1/a.nii")

    def test_empty_file_where_cluster_is_empty_is_not_restored(self):
        self.put("S1/empty.txt", b"", mtime=T0)
        os.makedirs(self.L("S1"))
        open(self.L("S1/empty.txt"), "w").close()         # different time: a conflict as before
        r = self.run_cmd("sync")
        self.assertNotIn("marker", r.stdout)
        self.assertIsNone(A.getx(self.L("S1/empty.txt"), A.XATTR))

    def test_identical_existing_file_is_adopted(self):
        os.makedirs(self.L("S1"))
        self.put("S1/a.nii", b"same")
        shutil.copy2(os.path.join(self.remote, "S1/a.nii"), self.L("S1/a.nii"))
        r = self.run_cmd("sync")
        self.assertIn("1 existing files adopted", r.stdout)
        self.assertIn("S1/a.nii", self.state())

    def test_lock(self):
        os.makedirs(os.path.join(self.local, ".asesync"))
        with open(os.path.join(self.local, ".asesync", "lock"), "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            r = self.run_cmd("sync", rc=2)
            self.assertIn("another asesync command is running", r.stderr)

    def test_missing_remote_root_changes_nothing(self):
        self.put("S1/a.nii")
        self.run_cmd("sync")
        shutil.rmtree(self.remote)
        r = self.run_cmd("sync", rc=2)
        self.assertIn("does not exist", r.stderr)
        self.assertTrue(os.path.lexists(self.L("S1/a.nii")))


class TestPull(Base):
    def test_any_placeholder_pulls(self):
        self.put("S1/raw/dicom/IM 0001.dcm", b"d" * 5000)
        self.run_cmd("sync")
        self.assertPlaceholder("S1/raw/dicom/IM 0001.dcm", 5000)
        r = self.run_cmd("pull", "S1/raw/dicom/IM 0001.dcm")
        self.assertIn("1 file, 5.0 kB", r.stdout)
        self.assertDownloaded("S1/raw/dicom/IM 0001.dcm")
        r = self.run_cmd("pull", "S1/raw")
        self.assertIn("1 already current", r.stdout)

    def test_pull_without_prior_sync_and_folder(self):
        self.put("S1/fits/r1/a.nii", b"a")
        self.put("S1/fits/r1/b.nii", b"bb")
        self.run_cmd("pull", "S1/fits")
        self.assertDownloaded("S1/fits/r1/a.nii")
        self.assertDownloaded("S1/fits/r1/b.nii")

    def test_path_forms(self):
        self.put("S1/a.nii", b"a")
        self.put("S1/b.nii", b"b")
        self.put("S1/c.nii", b"c")
        self.run_cmd("sync")
        self.run_cmd("pull", os.path.join(self.remote, "S1/a.nii"))        # cluster path
        self.assertDownloaded("S1/a.nii")
        self.run_cmd("pull", self.L("S1/b.nii"))                           # absolute mirror path
        self.assertDownloaded("S1/b.nii")
        self.run_cmd("pull", "c.nii", cwd=self.L("S1"))                    # relative to the current folder
        self.assertDownloaded("S1/c.nii")

    def test_glob(self):
        self.put("S1/fits/20260101_000000_a/ase_fit_results_OEF.nii.gz", b"1")
        self.put("S1/fits/20260102_000000_b/ase_fit_results_OEF.nii.gz", b"2")
        self.put("S1/fits/20260102_000000_b/ase_fit_results_R2P.nii.gz", b"3")
        self.run_cmd("pull", "S1/fits/*/*OEF*")
        self.assertDownloaded("S1/fits/20260101_000000_a/ase_fit_results_OEF.nii.gz")
        self.assertDownloaded("S1/fits/20260102_000000_b/ase_fit_results_OEF.nii.gz")
        self.assertPlaceholder("S1/fits/20260102_000000_b/ase_fit_results_R2P.nii.gz", 1)
        self.run_cmd("pull", "S1/**/*R2P*")
        self.assertDownloaded("S1/fits/20260102_000000_b/ase_fit_results_R2P.nii.gz")

    def test_missing_path(self):
        self.put("S1/a.nii")
        r = self.run_cmd("pull", "S1/nope.nii", rc=1)
        self.assertIn("not found on the cluster: S1/nope.nii", r.stdout)

    def test_stale_refresh(self):
        self.put("S1/a.json", b"old")
        self.put("S1/m.nii", b"old map")
        self.run_cmd("sync")
        self.run_cmd("pull", "S1/m.nii")
        self.put("S1/a.json", b"newer", mtime=T0 + 100)
        self.put("S1/m.nii", b"newer map", mtime=T0 + 100)
        self.run_cmd("sync")                              # small stale file auto-pulls
        self.assertEqual(self.read("S1/a.json"), b"newer")
        r = self.run_cmd("status", "--stale")
        self.assertIn("S1/m.nii", r.stdout)
        self.assertRegex(r.stdout, r"stale\s+1")
        self.run_cmd("pull", "S1/m.nii")
        self.assertEqual(self.read("S1/m.nii"), b"newer map")
        r = self.run_cmd("status")
        self.assertRegex(r.stdout, r"stale\s+0")

    def test_placeholder_back_at_downloaded_path(self):
        self.put("S1/m.nii", b"cluster")                  # Dropbox undid a download: the
        self.run_cmd("pull", "S1/m.nii")                  # record says downloaded, the file
        mtime = str(os.path.getmtime(self.L("S1/m.nii")))  # is a placeholder again
        os.unlink(self.L("S1/m.nii"))
        A.make_placeholder(self.L("S1/m.nii"), 7, mtime)
        r = self.run_cmd("pull", "S1/m.nii")
        self.assertNotIn("Changed locally", r.stdout)
        self.assertDownloaded("S1/m.nii")

    def test_local_edit_not_overwritten(self):
        self.put("S1/m.nii", b"cluster")
        self.run_cmd("pull", "S1/m.nii")
        with open(self.L("S1/m.nii"), "ab") as f:
            f.write(b" + my edit")
        self.put("S1/m.nii", b"cluster v2", mtime=T0 + 50)
        r = self.run_cmd("pull", "S1/m.nii")
        self.assertIn("Changed locally", r.stdout)
        self.assertEqual(self.read("S1/m.nii"), b"cluster + my edit")
        r = self.run_cmd("sync")                          # sync does not touch it either
        self.assertEqual(self.read("S1/m.nii"), b"cluster + my edit")
        self.run_cmd("pull", "S1/m.nii", "--force")
        self.assertEqual(self.read("S1/m.nii"), b"cluster v2")

    def test_interrupted_transfer(self):
        self.put("S1/big.nii", os.urandom(3_000_000))
        self.run_cmd("sync")
        self.config(rsync_extra="--bwlimit=200")          # 200 kB/s: ~15 s
        env = dict(os.environ, ASESYNC_CONFIG=self.cfg, ASESYNC_TMP=os.path.join(self.tmp, "cache"))
        p = subprocess.Popen([sys.executable, SCRIPT, "pull", "S1/big.nii"], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             start_new_session=True)
        time.sleep(2.5)
        os.killpg(p.pid, signal.SIGINT)
        out, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 130, out + err)
        self.assertIn("Interrupted", out)
        self.assertPlaceholder("S1/big.nii", 3_000_000)
        leftovers = [n for n in os.listdir(self.L("S1")) if n != "big.nii"]
        self.assertEqual(leftovers, [])
        self.assertFalse(os.path.exists(os.path.join(self.local, ".asesync", "tmp")))
        cache = [f for _, _, fs in os.walk(os.path.join(self.tmp, "cache")) for f in fs]
        self.assertEqual(cache, [])                       # temp folder outside the mirror, emptied
        self.config()
        self.run_cmd("pull", "S1/big.nii")                # resumes
        self.assertDownloaded("S1/big.nii")

    def test_spaces_symlinks_empty_files(self):
        self.put("a dir/b file.txt", b"content")
        os.symlink("b file.txt", os.path.join(self.remote, "a dir/link.nii"))
        os.symlink(os.path.join(self.remote, "a dir/b file.txt"), os.path.join(self.remote, "abs.nii"))
        self.put("empty.log", b"")                        # empty, auto-pull type
        self.put("empty.nii", b"")                        # empty, not auto-pulled
        self.run_cmd("sync")
        self.assertDownloaded("a dir/b file.txt")
        self.assertEqual(os.readlink(self.L("a dir/link.nii")), "b file.txt")
        self.assertEqual(os.readlink(self.L("abs.nii")), "a dir/b file.txt")
        self.assertEqual(self.read("abs.nii"), b"content")
        self.assertDownloaded("empty.log")                # an empty cluster file is not a placeholder
        self.assertPlaceholder("empty.nii", 0)
        r = self.run_cmd("status")
        self.assertRegex(r.stdout, r"placeholders\s+1")
        self.run_cmd("pull", "empty.nii")
        self.assertDownloaded("empty.nii")
        os.remove(os.path.join(self.remote, "a dir/link.nii"))
        self.run_cmd("sync")
        self.assertFalse(os.path.lexists(self.L("a dir/link.nii")))

    def test_pull_through_symlink(self):
        self.put("S1/target.nii", b"t")
        os.symlink("target.nii", os.path.join(self.remote, "S1/link.nii"))
        self.run_cmd("sync")
        self.run_cmd("pull", "S1/link.nii")
        self.assertDownloaded("S1/target.nii")

    def test_dispatch_through_shell_wrapper(self):
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        os.symlink(os.path.join(REPO, "tools", "asesync", "asesync.sh"), os.path.join(bindir, "asepull"))
        self.put("S1/a.nii", b"a")
        env = dict(os.environ, ASESYNC_CONFIG=self.cfg, ASESYNC_TMP=os.path.join(self.tmp, "cache"))
        r = subprocess.run([os.path.join(bindir, "asepull"), "S1/a.nii"], env=env,
                           capture_output=True, text=True, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertDownloaded("S1/a.nii")


class TestGitGuard(Base):
    def test_not_ignored_is_refused(self):
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(repo)
        subprocess.run(["git", "init", "-q", repo], check=True)
        self.local = os.path.join(repo, "mirror")
        self.config()
        self.put("S1/a.nii")
        r = self.run_cmd("sync", rc=2)
        self.assertIn("not git-ignored", r.stderr)
        self.assertFalse(os.path.exists(self.local))
        with open(os.path.join(repo, ".gitignore"), "w") as f:
            f.write("/mirror/\n")
        self.run_cmd("sync")
        self.assertPlaceholder("S1/a.nii", 1)


class TestFree(Base):
    def test_free(self):
        self.put("S1/m.nii", b"map data")
        self.put("S1/e.nii", b"edit me")
        self.run_cmd("pull", "S1")
        with open(self.L("S1/e.nii"), "ab") as f:
            f.write(b"!")
        r = self.run_cmd("free", "S1", rc=1)
        self.assertIn("Freed 1 files", r.stdout)
        self.assertIn("Refused: changed since download", r.stdout)
        self.assertPlaceholder("S1/m.nii", 8)
        self.assertEqual(int(os.path.getmtime(self.L("S1/m.nii"))), T0)
        self.assertEqual(self.read("S1/e.nii"), b"edit me!")

    def test_free_refuses_orphans(self):
        self.put("S1/m.nii", b"m")
        self.run_cmd("pull", "S1/m.nii")
        os.remove(os.path.join(self.remote, "S1/m.nii"))
        self.run_cmd("sync")
        r = self.run_cmd("free", "S1/m.nii", rc=1)
        self.assertIn("only copy", r.stdout)
        self.assertEqual(self.read("S1/m.nii"), b"m")


class TestPrune(Base):
    def setUp(self):
        super().setUp()
        self.put("S1/keep.nii", b"keep")
        self.put("S1/gone.nii", b"gone")
        self.put("S1/gone_edited.nii", b"orig")
        self.put("S1/sub/gone2.nii", b"g2")
        self.put("S1/small.json", b"{}")
        self.run_cmd("pull", "S1")
        with open(self.L("S1/gone_edited.nii"), "ab") as f:
            f.write(b" edited")
        for r in ("S1/gone.nii", "S1/gone_edited.nii", "S1/sub/gone2.nii"):
            os.remove(os.path.join(self.remote, r))
        os.rmdir(os.path.join(self.remote, "S1/sub"))
        with open(self.L("S1/mine.txt"), "w") as f:
            f.write("my notes")

    def test_plain_sync_keeps_orphans(self):
        self.run_cmd("sync")
        self.assertTrue(os.path.exists(self.L("S1/gone.nii")))

    def test_prune_needs_confirmation(self):
        r = self.run_cmd("sync", "--prune", rc=2)            # stdin is not a terminal
        self.assertIn("add --yes", r.stderr)
        self.assertTrue(os.path.exists(self.L("S1/gone.nii")))

    def test_prune_dry_run(self):
        r = self.run_cmd("sync", "--prune", "--dry-run")
        self.assertIn("S1/gone.nii", r.stdout)
        self.assertIn("Dry run: nothing removed", r.stdout)
        self.assertTrue(os.path.exists(self.L("S1/gone.nii")))

    def test_prune(self):
        r = self.run_cmd("sync", "--prune", "--yes")
        self.assertFalse(os.path.lexists(self.L("S1/gone.nii")))
        self.assertFalse(os.path.lexists(self.L("S1/sub")))          # emptied folder gone too
        self.assertEqual(self.read("S1/gone_edited.nii"), b"orig edited")   # changed locally: kept
        self.assertIn("Kept: orphaned but changed locally", r.stdout)
        self.assertEqual(self.read("S1/mine.txt"), b"my notes")       # local only: kept
        self.assertDownloaded("S1/keep.nii")
        self.assertNotIn("S1/gone.nii", self.state())
        self.run_cmd("sync", "--prune", "--yes", "--force")
        self.assertFalse(os.path.lexists(self.L("S1/gone_edited.nii")))
        r = self.run_cmd("status")
        self.assertRegex(r.stdout, r"orphaned\s+0")

    def test_exact(self):
        with open(self.L("S1/small.json"), "w") as f:              # changed locally
            f.write('{"mine": 1}')
        with open(self.L("S1/keep.nii"), "ab") as f:
            f.write(b"!")
        os.makedirs(self.L("S1/myfolder/deeper"))
        with open(self.L("S1/myfolder/deeper/x.txt"), "w") as f:
            f.write("x")
        os.symlink("keep.nii", self.L("S1/mylink"))
        r = self.run_cmd("sync", "--exact", "--yes")
        self.assertIn("WARNING", r.stdout)
        for gone in ("S1/gone.nii", "S1/gone_edited.nii", "S1/mine.txt", "S1/myfolder", "S1/mylink", "S1/sub"):
            self.assertFalse(os.path.lexists(self.L(gone)), gone)
        self.assertPlaceholder("S1/keep.nii", 4)                    # changed locally: placeholder again
        self.assertDownloaded("S1/small.json")                      # ... and auto-pulled back
        r = self.run_cmd("status")
        self.assertRegex(r.stdout, r"orphaned\s+0")
        self.assertNotIn("local only", r.stdout)

    def test_exact_subtree_only(self):
        self.put("S2/a.nii", b"a")
        self.run_cmd("sync")
        with open(self.L("S2/mine.txt"), "w") as f:
            f.write("s2 notes")
        self.run_cmd("sync", "S1", "--exact", "--yes")
        self.assertFalse(os.path.lexists(self.L("S1/mine.txt")))
        self.assertEqual(self.read("S2/mine.txt"), b"s2 notes")

    def test_incomplete_listing_does_not_prune(self):
        os.chmod(os.path.join(self.remote, "S1"), 0o000)
        try:
            r = self.run_cmd("sync", "--exact", "--yes")
        finally:
            os.chmod(os.path.join(self.remote, "S1"), 0o755)
        self.assertIn("Not pruning", r.stdout)
        self.assertTrue(os.path.exists(self.L("S1/mine.txt")))


class TestIncludedTrees(Base):
    """The cluster layout: subjects in ase/, links into the sibling tree o2co2_ase/."""
    def setUp(self):
        super().setUp()
        self.config(include="ase o2co2_ase")
        fs = self.put("o2co2_ase/fsrecon/S1/mri/aseg.mgz", b"aseg")
        self.put("o2co2_ase/analyzed/S1/session_afni_nortc/anat.HEAD", b"head")
        self.put("other/not_mirrored.txt", b"x")
        self.put("ase/S1/session_ase/ase_hdr.json", b"{}")
        os.symlink(os.path.dirname(os.path.dirname(fs)), os.path.join(self.remote, "ase/S1/fsrecon"))
        os.makedirs(os.path.join(self.remote, "ase/S1/session_afni_nortc"))
        os.symlink(os.path.join(self.remote, "o2co2_ase/analyzed/S1/session_afni_nortc/anat.HEAD"),
                   os.path.join(self.remote, "ase/S1/session_afni_nortc/anat.HEAD"))
        run = "ase/S1/session_ase/fits/20261201_120000_calib1"
        oef = self.put(f"{run}/ase_fit_results_OEF.nii.gz", b"oef")
        self.put(f"{run}/ase_fit_results_manifest.json", json.dumps({"paths": {"OEF": oef}}).encode())

    def test_both_trees_mirrored_links_work(self):
        self.run_cmd("sync")
        self.assertFalse(os.path.exists(self.L("other")))
        self.assertEqual(os.readlink(self.L("ase/S1/fsrecon")), "../../o2co2_ase/fsrecon/S1")
        self.assertEqual(os.readlink(self.L("ase/S1/session_afni_nortc/anat.HEAD")),
                         "../../../o2co2_ase/analyzed/S1/session_afni_nortc/anat.HEAD")
        self.assertPlaceholder("o2co2_ase/fsrecon/S1/mri/aseg.mgz", 4)
        self.assertTrue(A.is_placeholder(self.L("ase/S1/fsrecon/mri/aseg.mgz")))   # through the link
        self.assertDownloaded("ase/S1/session_ase/ase_hdr.json")

    def test_paths_from_mirror_root_and_links(self):
        self.run_cmd("sync", "ase/S1")                      # from the mirror root
        self.assertTrue(os.path.islink(self.L("ase/S1/fsrecon")))
        r = self.run_cmd("sync", "S1", rc=2)                # no bare subject names (shortcuts removed)
        self.assertIn("not in a mirrored folder", r.stderr)
        self.run_cmd("pull", "session_afni_nortc", cwd=self.L("ase/S1"))   # from the current folder: a
        # folder of links pulls their targets
        self.assertDownloaded("o2co2_ase/analyzed/S1/session_afni_nortc/anat.HEAD")
        self.assertEqual(self.read("ase/S1/session_afni_nortc/anat.HEAD"), b"head")

    def test_pull_through_linked_folder_without_sync(self):
        self.run_cmd("pull", "ase/S1/fsrecon/mri/aseg.mgz")
        self.assertDownloaded("o2co2_ase/fsrecon/S1/mri/aseg.mgz")
        self.assertNotIn("ase/S1/fsrecon/mri/aseg.mgz", self.state())
        self.run_cmd("pull", os.path.join(self.remote, "ase/S1/fsrecon/mri/*.mgz"))   # cluster path, glob
        r = self.run_cmd("pull", "ase/S1/fsrecon/mri/aseg.mgz")
        self.assertIn("1 already current", r.stdout)

    def test_not_included(self):
        r = self.run_cmd("pull", os.path.join(self.remote, "other/not_mirrored.txt"), rc=2)
        self.assertIn("not in a mirrored folder", r.stderr)

    def test_missing_included_folder_changes_nothing(self):
        self.run_cmd("sync")
        shutil.rmtree(os.path.join(self.remote, "o2co2_ase"))
        r = self.run_cmd("sync", rc=2)
        self.assertIn("does not exist", r.stderr)
        self.assertTrue(os.path.lexists(self.L("o2co2_ase/fsrecon/S1/mri/aseg.mgz")))


class TestUnits(unittest.TestCase):
    def test_glob_regex(self):
        rx = A.glob_regex("S1/fits/*/*OEF*")
        self.assertTrue(rx.match("S1/fits/r1/x_OEF.nii"))
        self.assertFalse(rx.match("S1/fits/r1/sub/x_OEF.nii"))
        self.assertTrue(A.glob_regex("S1/**/*.json").match("S1/a/b/c.json"))
        self.assertTrue(A.glob_regex("S1/**/*.json").match("S1/c.json"))
        self.assertTrue(A.glob_regex("S[12]/a?.nii").match("S2/ab.nii"))
        self.assertFalse(A.glob_regex("S[!12]/a.nii").match("S1/a.nii"))
        self.assertEqual(A.literal_prefix("S1/fits/*/x"), "S1/fits")

    def test_escape_roundtrip(self):
        for s in ("plain", "tab\there", "new\nline", "back\\slash\\t"):
            self.assertEqual(A.unesc(A.esc(s)), s)


LOCALSCRIPT = os.path.join(CODE, "hemolocal.py")


@unittest.skipUnless(GFIND and RSYNC, "needs GNU find (gfind) and rsync 3.x")
class TestConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = os.path.join(self.tmp, "sub", "config")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def keys(self):
        with open(self.cfg) as f:
            return [l.split("=")[0].strip() for l in f if "=" in l and not l.lstrip().startswith("#")]

    def test_new_config_has_every_setting(self):
        A.update_config(self.cfg, "/m")
        self.assertEqual(sorted(self.keys()), sorted(A.DEFAULTS))
        self.assertIn("local_root=/m ", open(self.cfg).read())

    def test_existing_config_keeps_values_and_gains_missing(self):
        os.makedirs(os.path.dirname(self.cfg))
        with open(self.cfg, "w") as f:
            f.write("host=other   # mine\nlocal_root=/mine\n# rsync_extra=--bwlimit=1m\n")
        added = A.update_config(self.cfg, "/m")
        self.assertNotIn("host", added)
        self.assertIn("rsync_extra", added)
        txt = open(self.cfg).read()
        self.assertIn("host=other   # mine", txt)
        self.assertIn("local_root=/mine", txt)
        self.assertNotIn("# rsync_extra", txt)                 # replaced in place, not duplicated
        self.assertEqual(sorted(self.keys()), sorted(A.DEFAULTS))
        self.assertEqual(A.update_config(self.cfg, "/m"), [])  # a second run changes nothing

    def test_retired_settings_ignored_then_removed(self):
        A.update_config(self.cfg, "/m")
        with open(self.cfg, "a") as f:
            f.write("subjects_dir=ase\nfits_subdir=fits   # old\n")
        with unittest.mock.patch.dict(os.environ, ASESYNC_CONFIG=self.cfg), \
                unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            cfg = A.load_config()
        self.assertNotIn("subjects_dir", cfg)
        self.assertIn("no longer used", err.getvalue())
        A.update_config(self.cfg, "/m")                        # install.sh: removes them
        self.assertNotIn("subjects_dir", open(self.cfg).read())
        self.assertEqual(sorted(self.keys()), sorted(A.DEFAULTS))


class TestSpeedtestUnits(unittest.TestCase):
    def test_verdict(self):
        self.assertEqual(A.verdict({"rate": 4, "tail": 3.9}), "ok")
        self.assertEqual(A.verdict({"rate": 4, "tail": 0.08}), "throttled")
        self.assertEqual(A.verdict({"rate": 4, "tail": 2.5}), "limited")

    def test_with_bwlimit(self):
        self.assertEqual(A.with_bwlimit("", 2), "--bwlimit=2m")
        self.assertEqual(A.with_bwlimit("--bwlimit=1m -v", 1.5), "-v --bwlimit=1.5m")
        self.assertEqual(A.with_bwlimit("--bwlimit=1m", None), "")

    def test_set_config_value_keeps_comment(self):
        d = tempfile.mkdtemp()
        try:
            cfg = os.path.join(d, "config")
            A.update_config(cfg, "/m")
            A.set_config_value(cfg, "rsync_extra", "--bwlimit=2m")
            with open(cfg) as f:
                txt = f.read()
            self.assertIn("rsync_extra=--bwlimit=2m", txt)
            self.assertIn("# extra rsync options", txt)
            self.assertEqual(txt.count("rsync_extra="), 1)
        finally:
            shutil.rmtree(d)


class TestConnection(unittest.TestCase):
    PORTS = "Hardware Port: Wi-Fi\nDevice: en0\nEthernet Address: x\n\nHardware Port: AX88179B\nDevice: en7\n"

    def test_macos_ports(self):
        self.assertEqual(A.macos_ports(self.PORTS), {"en0": "Wi-Fi", "en7": "AX88179B"})

    def test_kind_from_macos_ports(self):
        ports = A.macos_ports(self.PORTS)
        self.assertEqual(A.interface_kind("en0", ports), "wireless")
        self.assertEqual(A.interface_kind("en7", ports), "wired")
        self.assertEqual(A.interface_kind("utun4", ports), "unknown")     # VPN: keep the cap
        self.assertEqual(A.interface_kind("en9", ports), "unknown")
        self.assertEqual(A.interface_kind("", ports), "unknown")

    def test_kind_from_linux_sysfs(self):
        d = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(d, "wlan0", "wireless"))
            os.makedirs(os.path.join(d, "wlan0", "device"))
            os.makedirs(os.path.join(d, "eth0", "device"))
            os.makedirs(os.path.join(d, "br0"))
            self.assertEqual(A.interface_kind("wlan0", sysfs=d), "wireless")
            self.assertEqual(A.interface_kind("eth0", sysfs=d), "wired")
            self.assertEqual(A.interface_kind("br0", sysfs=d), "unknown")
            self.assertEqual(A.interface_kind("wg0", sysfs=d), "unknown")
        finally:
            shutil.rmtree(d)

    def mirror(self, kind, extra="--bwlimit=1m -v", uncapped="yes"):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        m = A.Mirror(dict(A.DEFAULTS, local_root=d, rsync_extra=extra, wired_uncapped=uncapped))
        m._conn = (kind, "en7" if kind == "wired" else "en0")
        os.makedirs(m.meta)
        return m

    def test_cap_dropped_on_wired_only(self):
        with unittest.mock.patch("builtins.print"):
            self.assertEqual(self.mirror("wired").rsync_extra(), "-v")
            self.assertEqual(self.mirror("wireless").rsync_extra(), "--bwlimit=1m -v")
            self.assertEqual(self.mirror("unknown").rsync_extra(), "--bwlimit=1m -v")
            self.assertEqual(self.mirror("wired", uncapped="no").rsync_extra(), "--bwlimit=1m -v")
            self.assertEqual(self.mirror("wired", extra="-v").rsync_extra(), "-v")

    def test_speed_estimate_from_the_same_kind(self):
        for kind, want in (("wired", 100.0), ("wireless", 1.5)):
            m = self.mirror(kind)
            with open(os.path.join(m.meta, "speed"), "w") as f:
                f.write("1\t2\t1\n")                  # old row, no kind: counted as wireless
                f.write("2\t1\t1\twireless\n")
                f.write("3\t1000\t10\twired\n")
            self.assertAlmostEqual(m.speed()[0], want)


class TestSpeedtest(Base):
    def test_local_link_is_never_throttled(self):
        r = self.run_cmd("speedtest", "--rates", "1 2", "--seconds", "1.5", "--write")
        self.assertIn("no cap needed", r.stdout)
        self.assertRegex(r.stdout, r"2 MiB/s: +[12]\.\d+ MiB/s overall")      # paced, not unlimited
        with open(self.cfg) as f:
            self.assertNotIn("--bwlimit", f.read())


class TestLocal(Base):
    """hemolocal: the test session is downloaded into the mirror, and the working copy is rebuilt from it
    with clones; runs write only to the working copy."""

    D = "hemoProc/derivatives/hemostat/"              # the pipeline's allSubjDir, under the mirror root
    S1 = D + "sub-S1/ses-1/"

    def setUp(self):
        super().setUp()
        self.work = os.path.join(self.tmp, "work")
        self.config(local_work_root=self.work, local_subjects="S1_1", local_skip="ase/fits")
        self.put("hemoProc/dataset_description.json", b"{}")
        self.put("hemoProc/participants.tsv", b"participant_id\texclude\nsub-S1\tn/a\nsub-S2\tn/a\n")
        self.put("hemoProc/sub-S1/sub-S1_sessions.tsv", b"session_id\tase_run\nses-1\tn/a\n")
        self.put("hemoProc/sub-S1/ses-1/ase/sub-S1_ses-1_echo-1_ase.nii.gz", b"r" * 1000)
        self.put("hemoProc/sourcedata/sub-S1/ses-1/convert.json", b"{}")
        self.put("hemoProc/sub-S2/ses-1/ase/sub-S2_ses-1_echo-1_ase.nii.gz", b"q")
        self.put(self.D + "dataset_description.json", b"{}")
        self.put(self.S1 + "ase/a.nii", b"a" * 3000)
        self.put(self.S1 + "ase/provenance/a.json", b"{}")
        self.put(self.S1 + "ase/fits/20261201_000000_old/OEF.nii", b"f" * 4000)
        self.put(self.D + "sub-S2/ses-1/ase/a.nii", b"z")
        self.put("o2co2_ase/fsrecon/S1_1/mri/aseg.mgz", b"g" * 2000)
        os.makedirs(os.path.join(self.remote, "hemoProc/derivatives/freesurfer"))
        os.symlink("../../../o2co2_ase/fsrecon/S1_1", os.path.join(self.remote, "hemoProc/derivatives/freesurfer/sub-S1_ses-1"))
        self.put("ase/GM_WM_long.txt", b"lut")
        # the pipeline's settings (hemolocal finds the folders there): the study file, with the fake cluster
        with open(os.path.join(REPO, "config", "study.json")) as f:
            study = json.load(f)
        study["paths"]["allSubjDir"] = os.path.join(self.remote, self.D)
        self.study = os.path.join(self.tmp, "study.json")
        with open(self.study, "w") as f:
            json.dump(study, f)
        self.script = os.path.join(self.tmp, "fake.sh")
        with open(self.script, "w") as f:                               # writes outputs and an input
            f.write('#!/bin/bash\nroot=$(dirname "$2")/%s\necho out > "$root/ase/out.txt"\n'
                    'echo changed >> "$root/ase/a.nii"\necho "args: $*"\n' % self.S1)

    def hemolocal(self, *args, rc=0):
        env = dict(os.environ, ASESYNC_CONFIG=self.cfg, ASESYNC_TMP=os.path.join(self.tmp, "cache"),
                   HEMO_CONFIG=self.study)
        env.pop("HEMO_LOCAL", None)
        r = subprocess.run([sys.executable, LOCALSCRIPT, *args], capture_output=True, text=True,
                           env=env, cwd=self.tmp)
        if rc is not None:
            self.assertEqual(r.returncode, rc, f"hemolocal {args}\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}")
        return r

    def W(self, rel):
        return os.path.join(self.work, rel)

    def test_setup_downloads_session_without_fits(self):
        r = self.hemolocal("setup")
        self.assertDownloaded(self.S1 + "ase/a.nii")
        self.assertDownloaded("hemoProc/sub-S1/ses-1/ase/sub-S1_ses-1_echo-1_ase.nii.gz")     # raw BIDS
        self.assertDownloaded("o2co2_ase/fsrecon/S1_1/mri/aseg.mgz")      # followed through the recon link
        self.assertDownloaded("hemoProc/participants.tsv")
        self.assertDownloaded("hemoProc/sub-S1/sub-S1_sessions.tsv")
        self.assertDownloaded("ase/GM_WM_long.txt")                       # the settings' LUT
        self.run_cmd("sync")
        self.assertPlaceholder(self.S1 + "ase/fits/20261201_000000_old/OEF.nii", 4000)
        self.assertPlaceholder(self.D + "sub-S2/ses-1/ase/a.nii", 1)
        self.assertIn("files", r.stdout)

    def test_run_writes_only_to_the_working_copy(self):
        self.hemolocal("setup")
        r = self.hemolocal("run", self.script, "--singleSubjID", "sub-S1_ses-1")
        self.assertIn("--config " + self.W("ase_config.local.json") + " --singleSubjID sub-S1_ses-1", r.stdout)
        self.assertEqual(self.read(self.S1 + "ase/a.nii"), b"a" * 3000)                # mirror untouched
        self.assertEqual(self.read(self.S1 + "ase/a.nii", self.work), b"a" * 3000 + b"changed\n")
        self.assertTrue(os.path.exists(self.W(self.S1 + "ase/out.txt")))
        self.assertFalse(os.path.exists(self.L(self.S1 + "ase/out.txt")))
        self.assertFalse(os.path.exists(self.W(self.S1 + "ase/fits")))                   # skipped
        self.assertFalse(os.path.exists(self.W(self.D + "sub-S2")))                       # not a test session
        self.assertFalse(os.path.exists(self.W("hemoProc/sub-S2")))
        link = self.W("hemoProc/derivatives/freesurfer/sub-S1_ses-1")
        self.assertEqual(os.readlink(link), "../../../o2co2_ase/fsrecon/S1_1")             # kept relative
        self.assertEqual(self.read("hemoProc/derivatives/freesurfer/sub-S1_ses-1/mri/aseg.mgz", self.work), b"g" * 2000)
        self.assertIsNone(A.getx(self.W(self.S1 + "ase/a.nii"), A.XATTR))
        with open(self.W("ase_config.local.json")) as f:
            self.assertEqual(json.load(f)["paths"]["allSubjDir"], self.W(self.D).rstrip("/"))
        self.hemolocal("run", self.script)                                            # fresh copy again
        self.assertEqual(self.read(self.S1 + "ase/a.nii", self.work), b"a" * 3000 + b"changed\n")

    def test_new_session_without_derivatives(self):
        shutil.rmtree(os.path.join(self.remote, self.D, "sub-S1"))                    # not processed yet
        self.hemolocal("setup")
        self.hemolocal("reset")
        self.assertTrue(os.path.exists(self.W("hemoProc/sub-S1/ses-1/ase/sub-S1_ses-1_echo-1_ase.nii.gz")))

    def test_keep_chains_runs(self):
        self.hemolocal("setup")
        self.hemolocal("run", self.script)
        self.hemolocal("run", "--keep", self.script)
        self.assertEqual(self.read(self.S1 + "ase/a.nii", self.work), b"a" * 3000 + b"changed\nchanged\n")
        self.hemolocal("reset")
        self.assertEqual(self.read(self.S1 + "ase/a.nii", self.work), b"a" * 3000)

    def test_run_refreshes_from_the_cluster(self):
        self.hemolocal("setup")
        self.put(self.S1 + "ase/a.nii", b"new", mtime=T0 + 100)
        self.hemolocal("run", self.script)
        self.assertEqual(self.read(self.S1 + "ase/a.nii"), b"new")
        self.assertEqual(self.read(self.S1 + "ase/a.nii", self.work), b"new" + b"changed\n")

    def test_offline_with_placeholders_refuses(self):
        self.run_cmd("sync")                                   # placeholders only, nothing downloaded
        r = self.hemolocal("run", "--offline", self.script, rc=1)
        self.assertIn("placeholders", r.stderr)

    def test_root_safety(self):
        self.config(local_work_root=os.path.join(self.local, "w"), local_subjects="S1_1")
        self.assertIn("overlaps the mirror", self.hemolocal("reset", rc=2).stderr)
        foreign = os.path.join(self.tmp, "foreign")
        os.makedirs(foreign)
        with open(os.path.join(foreign, "keep.txt"), "w") as f:
            f.write("mine")
        self.config(local_work_root=foreign, local_subjects="S1_1")
        self.assertIn("was not made by hemolocal", self.hemolocal("reset", rc=2).stderr)
        self.assertTrue(os.path.exists(os.path.join(foreign, "keep.txt")))

    def test_path_and_clean(self):
        self.hemolocal("setup")
        self.hemolocal("reset")
        self.assertEqual(self.hemolocal("path").stdout.strip(), self.W(self.D).rstrip("/"))
        self.hemolocal("clean")
        self.assertFalse(os.path.exists(self.work))
        self.assertDownloaded(self.S1 + "ase/a.nii")                  # the mirror keeps the downloads


if __name__ == "__main__":
    unittest.main(verbosity=2)
