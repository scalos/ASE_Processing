#!/usr/bin/env python3
"""Tests for bin/hemoSubmit.sh (docs/slurm.md), without a cluster.

A throwaway git repository holds the real hemoSubmit.sh and lib/ and stub stage scripts (asePreProcess.sh and the others; a session named
bad* fails; every call is recorded). A fake sbatch runs the job scripts at once (array tasks in
order; FAKE_SKIP_TASKS lists tasks to treat as killed by SLURM) and keeps what a fake sacct reports.
Runs with the macOS bash (3.2), as hemoSubmit.sh avoids bash-4 features.
Run: python3 tests/test_hemoSubmit.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBMIT = os.path.join(REPO, "bin", "hemoSubmit.sh")


BASH = shutil.which("bash") or "/bin/bash"     # bash 3.2 (macOS) or later; MLSC has 4.4

STUB = r"""#!/bin/bash
# stub asePreProcess.sh: records its arguments; subjects named bad* fail
subj=""; fail=""; cohort=0; root=""
args=("$@")
while [[ $# -gt 0 ]]; do
	case $1 in
		--singleSubjID) subj=$2; shift 2 ;;
		--failFile) fail=$2; shift 2 ;;
		--allSubjDir) root=$2; shift 2 ;;
		--cohortOnly) cohort=1; shift ;;
		*) shift ;;
	esac
done
echo "${args[*]}" >> "$root/calls.txt"
if ((cohort == 1)); then echo "Cohort motion report: $root/motion_cohort.png (and .csv)"; exit 0; fi
printf 'Run started: now\nCompleted subjects:\n' > "$fail"
if [[ $subj == *bad* ]]; then printf 'Failed %s:\n  - stub failure for %s\n' "$subj" "$subj" >> "$fail"; exit 1; fi
[[ $subj == *warn* ]] && printf 'Warnings for %s:\n  - note: a stub warning\n' "$subj" >> "$fail"
echo "+$subj" >> "$fail"
echo "STUB VERSION 1"
"""

FAKE_SBATCH = r"""#!/bin/bash
# fake sbatch: runs the script now; array tasks in order (FAKE_SKIP_TASKS: comma list treated as killed);
# a job depending (afterok) on a failed job is cancelled, as with --kill-on-invalid-dep=yes
db=$FAKE_DB; script=${@: -1}
id=$(( $(cat "$db.id" 2>/dev/null || echo 1000) + 1 )); echo $id > "$db.id"
echo "$*" >> "$db.calls"
cpus=$(sed -n 's/^#SBATCH --cpus-per-task=//p' "$script")
arr=$(sed -n 's/^#SBATCH --array=1-\([0-9]*\).*/\1/p' "$script")
dep=$(printf '%s\n' "$@" | sed -n 's/^--dependency=afterok://p')
if [[ -n $dep ]] && grep -q "^$dep|FAILED" "$db"; then
	for ((i = 1; i <= ${arr:-1}; i++)); do echo "${id}_$i|CANCELLED|00:00:00|" >> "$db"; done
	echo "$id"; exit 0
fi
if [[ -n $arr ]]; then
	for ((i = 1; i <= arr; i++)); do
		if [[ ",${FAKE_SKIP_TASKS:-}," == *",$i,"* ]]; then
			echo "${id}_$i|TIMEOUT|01:00:00|" >> "$db"; echo "${id}_$i.batch|CANCELLED||7.9G" >> "$db"; continue
		fi
		SLURM_ARRAY_TASK_ID=$i SLURM_CPUS_PER_TASK=$cpus bash "$script" > /dev/null 2>&1
		rc=$?; st=COMPLETED; ((rc != 0)) && st=FAILED
		echo "${id}_$i|$st|00:02:0$i|" >> "$db"; echo "${id}_$i.batch|$st||1.${i}G" >> "$db"
	done
else
	out=$(sed -n 's/^#SBATCH --output=//p' "$script"); [[ -n $out ]] || out=/dev/null
	SLURM_CPUS_PER_TASK=$cpus bash "$script" > "$out" 2>&1
	rc=$?; st=COMPLETED; ((rc != 0)) && st=FAILED
	echo "$id|$st|00:00:05|" >> "$db"
fi
echo "$id"
"""

STUB_COMPILE = r"""#!/bin/bash
# stub hemoCompile.sh: makes <outDir>/run_hemoMatlab.sh unless FAKE_COMPILE_FAIL is set
[[ -n ${FAKE_COMPILE_FAIL:-} ]] && { echo "stub mcc failed"; exit 1; }
mkdir -p "$1" && printf '#!/bin/bash\necho compiled\n' > "$1/run_hemoMatlab.sh" && chmod +x "$1/run_hemoMatlab.sh"
echo "$1" >> "$(dirname "$1")/builds.txt"
"""

STUB_SWEEP = r"""#!/bin/bash
# stub aseSweep.sh: --spec ... --dryRun plans (sweep.env from the spec's test-only "units" field);
# --sweepDir <d> --only <unit> runs a unit (units named bad* are left partial, exit 2);
# --status <d> --collect collects. Every call is recorded in <allSubjDir>/calls.txt.
spec=""; root=""; sdir=""; only=""; status=""; dry=0; collect=0; prep=""
args=("$@")
while [[ $# -gt 0 ]]; do
	case $1 in
		--spec) spec=$2; shift 2 ;;
		--allSubjDir) root=$2; shift 2 ;;
		--sweepDir) sdir=$2; shift 2 ;;
		--only) only=$2; shift 2 ;;
		--status) status=$2; shift 2 ;;
		--dryRun) dry=1; shift ;;
		--collect) collect=1; shift ;;
		--prepSets) prep=$2; shift 2 ;;
		*) shift ;;
	esac
done
[[ -n $status ]] && sdir=$status
[[ -z $root ]] && root=$(cd "$sdir/../.." && pwd)
echo "sweep ${args[*]}" >> "$root/calls.txt"
if [[ -n $spec ]]; then
	name=$(sed -n 's/.*"name": *"\([^"]*\)".*/\1/p' "$spec")
	units=$(sed -n 's/.*"units": *"\([^"]*\)".*/\1/p' "$spec")
	motion=$(sed -n 's/.*"motion": *\([01]\).*/\1/p' "$spec"); subs=$(sed -n 's/.*"subjects": *"\([^"]*\)".*/\1/p' "$spec")
	[[ -n $only ]] && units=$only
	sdir=$root/sweeps/$name; mkdir -p "$sdir/units"
	printf 'name=%s\nunits=%s\nmotion=%s\n' "$name" "$units" "${motion:-0}" > "$sdir/sweep.env"
	for u in ${units//,/ }; do printf '%s\n' ${subs//,/ } > "$sdir/units/$u.subjects"; done
	echo "condition  state  done"
	echo "Dry run: sweep $name in $sdir"
	exit 0
fi
if [[ -n $prep ]]; then exit 0; fi
if [[ -n $status ]]; then
	((collect == 1)) && echo "Metrics written: $sdir/metrics (metrics.csv, summary.csv, sweep_metrics.png)"
	exit 0
fi
if [[ $only == bad* ]]; then printf 'state=partial\nfitted=1\nfailed=1\n' > "$sdir/units/$only.status"; exit 2; fi
printf 'state=done\nfitted=2\nfailed=0\n' > "$sdir/units/$only.status"
"""

STUB_STAGE = r"""#!/bin/bash
# stub hemoConvert.sh / hemoAnat.sh: records "<script> <args>"; a session named bad* fails as the real ones do
cmd=$1; shift; sess=""; root=""
args=("$@")
while [[ $# -gt 0 ]]; do
	case $1 in
		--sessions) sess=$2; shift 2 ;;
		--set) [[ $2 == paths.allSubjDir=* ]] && root=${2#paths.allSubjDir=}; shift 2 ;;
		*) shift ;;
	esac
done
echo "$(basename "$0") $cmd ${args[*]}" >> "$root/calls.txt"
[[ $cmd == tables ]] && { echo "participants.tsv written"; exit 0; }
if [[ $sess == bad* ]]; then echo "[$sess] failed: stub failure for $sess"; echo "Done: 1 session(s), 1 failed"; exit 1; fi
[[ $sess == warn* ]] && echo "[$sess] warning: a stub warning"
echo "Done: 1 session(s), 0 failed"
"""

FAKE_SACCT = r"""#!/bin/bash
# fake sacct: -j <id> [-X] -o fields (JobID, State, Elapsed, MaxRSS) from the fake sbatch's records
db=$FAKE_DB; job=""; fields=""; x=0
while [[ $# -gt 0 ]]; do
	case $1 in -j) job=$2; shift 2 ;; -o) fields=$2; shift 2 ;; -X) x=1; shift ;; *) shift ;; esac
done
grep -E "^${job}(_[0-9]+)?(\.batch)?\|" "$db" | while IFS='|' read -r id st el mr; do
	[[ $x == 1 && $id == *.batch ]] && continue
	out=""
	IFS=',' read -ra F <<< "$fields"
	for f in "${F[@]}"; do
		case $f in JobID) v=$id ;; State) v=$st ;; Elapsed) v=$el ;; MaxRSS) v=$mr ;; Partition) v=${FAKE_PART:-basic} ;; esac
		out+="${out:+|}$v"
	done
	echo "$out"
done
"""


FAKE_SQUEUE = r"""#!/bin/bash
# fake squeue: -j <array> [-t PENDING] -r -o <fields>: rows of $FAKE_SQ ("K|T|P|N|M|r" per task), fields picked
# from %K %T %P %N %M %r; without -j (all users) -t PENDING -o %P: the lines of $FAKE_SQ_ALL
job=""; fmt=""; state=""
while [[ $# -gt 0 ]]; do
	case $1 in -j) job=$2; shift 2 ;; -o) fmt=$2; shift 2 ;; -t) state=$2; shift 2 ;; *) shift ;; esac
done
if [[ -z $job ]]; then
	if [[ $fmt == *%u* ]]; then cat "${FAKE_SQ_USERS:-/dev/null}"; else cat "${FAKE_SQ_ALL:-/dev/null}"; fi
	exit 0
fi
[[ -e ${FAKE_SQ:-} ]] || exit 0
while IFS='|' read -r K T P N M r; do
	[[ -n $state && ",$state," != *",$T,"* ]] && continue
	out=$fmt
	out=${out//%K/$K}; out=${out//%T/$T}; out=${out//%P/$P}; out=${out//%N/$N}; out=${out//%M/$M}; out=${out//%r/$r}
	echo "$out"
done < "$FAKE_SQ"
"""

FAKE_SINFO = r"""#!/bin/bash
# fake sinfo -h -o '%R|%a|%C|%D' (or '%R|%C'): from $FAKE_SINFO_FILE ("partition|state|A/I/O/T|nodes"), else fixed
f=${FAKE_SINFO_FILE:-}
if [[ -n $f && -e $f ]]; then src=$(cat "$f")
else src=$(printf 'basic|up|716/4/0/720|30\npubcpu|up|10/38/0/48|1\nrtx8000|up|60/100/0/160|5')
fi
fmt=""; while [[ $# -gt 0 ]]; do [[ $1 == -o ]] && fmt=$2; shift; done
if [[ $fmt == '%R|%C' ]]; then awk -F'|' '{print $1 "|" $3}' <<< "$src"; else echo "$src"; fi
"""

FAKE_SCONTROL = r"""#!/bin/bash
# fake scontrol: records its arguments; FAKE_SCONTROL_FAIL makes it fail; "show job" prints the throttle
# last set by "update ... ArrayTaskThrottle=N" (0 before)
if [[ $1 == show ]]; then echo "JobId=$3 ArrayTaskThrottle=$(cat "$FAKE_DB.throttle" 2>/dev/null || echo 0)"; exit 0; fi
echo "$*" >> "$FAKE_DB.scontrol"
[[ -z ${FAKE_SCONTROL_FAIL:-} ]] || { echo "slurm_update error: Job is no longer pending execution" >&2; exit 1; }
for a in "$@"; do [[ $a == ArrayTaskThrottle=* ]] && echo "${a#ArrayTaskThrottle=}" > "$FAKE_DB.throttle"; done
exit 0
"""


class TestSubmit(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="asesubmit_test_"))
        self.repo = os.path.join(self.tmp, "repo")
        self.data = os.path.join(self.tmp, "hemo", "derivatives", "hemostat")      # allSubjDir
        os.makedirs(self.data)
        for d in ("bin", "lib", "matlab", "config"):
            os.makedirs(os.path.join(self.repo, d))
        shutil.copy(SUBMIT, os.path.join(self.repo, "bin", "hemoSubmit.sh"))
        here = os.path.dirname(os.path.dirname(os.path.abspath(SUBMIT)))     # the real repository
        for f in ("hemoConfig.py", "hemoSessions.py", "hemoStages.py", "hemoProvenance.py", "hemoConvert.py", "hemoAnat.py",
                  "hemoUnpack.py", "hemoRecon.py"):
            shutil.copy(os.path.join(here, "lib", f), os.path.join(self.repo, "lib"))
        shutil.copy(os.path.join(here, "config", "schema.json"), os.path.join(self.repo, "config"))
        self.write("repo/bin/asePreProcess.sh", STUB)
        self.write("repo/bin/hemoCompile.sh", STUB_COMPILE)
        self.write("repo/bin/aseFit.sh", STUB)                    # the same stub stands in for aseFit.sh
        self.write("repo/bin/aseSweep.sh", STUB_SWEEP)
        self.write("repo/bin/hemoConvert.sh", STUB_STAGE)
        self.write("repo/bin/hemoAnat.sh", STUB_STAGE)
        self.write("repo/bin/hemoUnpack.sh", STUB_STAGE)
        for sid in ("sa01_250101", "bad09_250101", "warn03_250101"):                  # DICOM sessions (unpacked)
            os.makedirs(os.path.join(self.tmp, "raw", sid, "dcm", "001"))
        for sid in ("new01_251201", "badnew02_251201"):                               # raw: unsorted files
            os.makedirs(os.path.join(self.tmp, "raw", sid))
            self.write(os.path.join(self.tmp, "raw", sid, "MR.1"), "x")
        os.makedirs(os.path.join(self.tmp, "raw", "badnew02_251201", "dcm"))           # an empty dcm/ is raw too
        os.makedirs(os.path.join(self.tmp, "fs"))
        self.write(os.path.join(self.tmp, "fs", "SetUpFreeSurfer.sh"), "true\n")
        os.makedirs(os.path.join(self.repo, "calibration", "sweeps"))
        self.write("repo/calibration/sweeps/sw.json", '{"name": "sw", "units": "condA,condB,bad1"}\n')
        self.write("repo/calibration/sweeps/swm.json",
                   '{"name": "swm", "units": "u1,u2", "motion": 1, "subjects": "sA,sB,sC"}\n')
        self.mroot = os.path.join(self.tmp, "matlab", "26.1")
        os.makedirs(self.mroot)
        self.write("repo/matlab/a.m", "% stub\n")
        self.write("repo/matlab/b.m", "% stub\n")
        self.write("repo/config/study.json",
                   '{"paths": {"allSubjDir": "%s", "dataList": "datalist_ase", "bidsRoot": "../.."},\n'
                   ' "convert": {"dicomDir": "%s/raw/{id}/dcm"},\n'
                   ' "unpack": {"rawDir": "%s/raw/{id}"}, "freesurfer": {"home": "%s/fs"},\n'
                   ' "anatomy": {"fsRecon": "%s/fsrecon/{subject}_{session}"},\n'
                   ' "recon": {"t1": ["T1w"]},\n'
                   ' "slurm": {"account": "yen", "partition": "basic", "runRoot": "slurm", "mailType": "END",\n'
                   '           "compiled": "auto", "matlabRoot": "%s", "binRoot": "slurm/bin", "maxConcurrent": 0,\n'
                   '           "maxMatlabJobs": 5, "matlabLicense": "matlab:1",\n'
                   '           "asePreprocess": {"cpus": 2, "mem": "8G", "time": "0-01:00:00"},\n'
                   '           "aseFit": {"cpus": 3, "mem": "12G", "time": "0-02:00:00"},\n'
                   '           "aseSweep": {"cpus": 1, "mem": "12G", "time": "0-03:00:00"},\n'
                   '           "finish": {"cpus": 1, "mem": "4G", "time": "0-00:30:00"},\n'
                   '           "compile": {"cpus": 2, "mem": "8G", "time": "0-00:30:00"}}}\n'
                   % (self.data, self.tmp, self.tmp, self.tmp, self.tmp, self.mroot))
        self.write("hemo/derivatives/hemostat/datalist_ase", "#session\nsub-subjA_ses-1\nsub-bad1_ses-1\nsub-warnC_ses-1\n")
        for subj in ("subjA", "bad1", "warnC", "other"):                  # raw BIDS sessions
            os.makedirs(os.path.join(self.tmp, "hemo", "sub-" + subj, "ses-1"))
        for subj in ("subjA", "bad1", "warnC"):
            os.makedirs(os.path.join(self.data, "sub-" + subj, "ses-1", "ase"))
        g = ["git", "-C", self.repo]
        subprocess.run(g + ["init", "-q"], check=True)
        subprocess.run(g + ["add", "-A"], check=True)
        subprocess.run(g + ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], check=True)
        for name, body in (("sbatch", FAKE_SBATCH), ("sacct", FAKE_SACCT), ("squeue", FAKE_SQUEUE),
                           ("sinfo", FAKE_SINFO), ("scontrol", FAKE_SCONTROL)):
            self.write(name, body)
            os.chmod(os.path.join(self.tmp, name), 0o755)
        self.env = dict(os.environ, SBATCH=os.path.join(self.tmp, "sbatch"), SACCT=os.path.join(self.tmp, "sacct"),
                        SQUEUE=os.path.join(self.tmp, "squeue"), SINFO=os.path.join(self.tmp, "sinfo"),
                        SCONTROL=os.path.join(self.tmp, "scontrol"), FAKE_SQ=os.path.join(self.tmp, "sq.txt"),
                        FAKE_SQ_ALL=os.path.join(self.tmp, "sq_all.txt"),
                        FAKE_DB=os.path.join(self.tmp, "slurm.db"),
                        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, text):
        with open(os.path.join(self.tmp, rel), "w") as f:
            f.write(text)

    def read(self, path):
        with open(path) as f:
            return f.read()

    def submit(self, *args, rc=0, check=False, **env):
        """hemoSubmit.sh with args; a stage is submitted with --noCheck unless check (the fixtures' sessions have
        no anatomy or preprocessing outputs)."""
        e = dict(self.env, **env)
        args = list(args)
        if args and "." in args[0] and not check and "--noCheck" not in args:
            args.insert(1, "--noCheck")
        r = subprocess.run([BASH, os.path.join(self.repo, "bin", "hemoSubmit.sh"), *args],
                           capture_output=True, text=True, env=e, cwd=self.repo)
        if rc is not None:
            self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r

    def run_dir(self, r):
        return re.search(r"Run folder: (\S+)", r.stdout).group(1)

    def test_run(self):
        r = self.submit("ase.preprocess", "--", "--set", "motionQC=true")
        run = self.run_dir(r)
        self.assertTrue(run.startswith(os.path.join(self.data, "slurm") + os.sep))
        self.assertEqual(self.read(os.path.join(run, "subjects.txt")).split(), ["sub-subjA_ses-1", "sub-bad1_ses-1", "sub-warnC_ses-1"])
        self.assertIn("STUB VERSION 1", self.read(os.path.join(run, "code/bin/asePreProcess.sh")))
        commit = subprocess.run(["git", "-C", self.repo, "rev-parse", "--short", "HEAD"],
                                capture_output=True, text=True).stdout.strip()
        self.assertIn(f"commit {commit}", self.read(os.path.join(run, "COMMIT")))
        arr = self.read(os.path.join(run, "prep_array.sbatch"))
        for line in ("--account=yen", "--partition=basic", "--cpus-per-task=2", "--mem=8G", "--array=1-3\n"):
            self.assertIn(line, arr)
        self.assertNotIn("--license", arr)                            # compiled MATLAB: no license, no limit
        self.assertIn("--mail-type=END", self.read(os.path.join(run, "finish.sbatch")))
        self.assertNotIn("--mail-type", arr)                          # one mail per run, from the final job
        calls = self.read(os.path.join(self.data, "calls.txt"))
        self.assertIn("--singleSubjID sub-subjA_ses-1", calls)
        self.assertIn("--set motionQC=true", calls)
        self.assertIn(f"--config {run}/config.json", calls)
        self.assertIn("--cohortOnly", calls)
        bins = self.read(os.path.join(self.data, "slurm", "bin", "builds.txt")).split()
        self.assertEqual(len(bins), 1)                                 # compiled once, by the compile job
        self.assertIn(f"--set matlabCompiled={bins[0]} --set matlabRuntime={self.mroot}", calls)
        self.assertIn(f"--dependency=afterany:", self.read(self.env["FAKE_DB"] + ".calls"))
        # the merged run log and the summary
        log = os.path.join(self.data, "logs", "prepASE_failures_" + os.path.basename(run)[:-len("_ase.preprocess")] + ".txt")
        txt = self.read(log)
        self.assertIn("+sub-subjA_ses-1", txt)
        self.assertIn("+sub-warnC_ses-1", txt)
        self.assertNotIn("+sub-bad1_ses-1", txt)
        self.assertIn("Failed sub-bad1_ses-1:\n  - stub failure for sub-bad1_ses-1", txt)
        self.assertIn("Warnings for sub-warnC_ses-1:", txt)
        summ = self.read(os.path.join(run, "summary.txt"))
        self.assertRegex(summ, r"sub-subjA_ses-1\s+done\s+00:02:01\s+1\.1G")
        self.assertRegex(summ, r"sub-bad1_ses-1\s+failed\s+\S+\s+\S+\s+basic\s+stub failure for sub-bad1_ses-1")
        self.assertRegex(summ, r"sub-warnC_ses-1\s+done\s+.*warnings")
        self.assertIn("2 done, 1 failed or ended early, of 3", summ)
        self.assertIn("Cohort figure:", summ)
        # status
        r = self.submit("status", os.path.basename(run))
        self.assertRegex(r.stdout, r"COMPLETED\s+2")
        self.assertRegex(r.stdout, r"FAILED\s+1")

    def test_fit_run(self):
        r = self.submit("ase.fit", "--", "--tag", "init", "--fit", "normErr=false")
        run = self.run_dir(r)
        self.assertTrue(run.endswith("_ase.fit"))
        arr = self.read(os.path.join(run, "prep_array.sbatch"))
        self.assertIn("--job-name=hemo_ase.fit", arr)
        self.assertIn("--cpus-per-task=3", arr)                          # slurm.aseFit
        self.assertIn("--mem=12G", arr)
        self.assertIn("bin/aseFit.sh", arr)
        calls = self.read(os.path.join(self.data, "calls.txt"))
        self.assertIn("--tag init --fit normErr=false --matlabCompiled", calls)
        self.assertNotIn("--cohortOnly", calls)                          # no cohort figure for fits
        log = os.path.join(self.data, "logs", "fitASE_failures_" + os.path.basename(run)[:-len("_ase.fit")] + ".txt")
        txt = self.read(log)
        self.assertIn("+sub-subjA_ses-1", txt)
        self.assertIn("Failed sub-bad1_ses-1:", txt)
        summ = self.read(os.path.join(run, "summary.txt"))
        self.assertIn("2 done, 1 failed or ended early, of 3", summ)
        self.assertNotIn("Cohort figure", summ)
        r = self.submit("status")                                        # the latest run: this one
        self.assertIn(os.path.basename(run), r.stdout)
        r = self.submit("ase.fit", "--", "--logPrefix", "x", rc=1)
        self.assertIn("is set by hemoSubmit.sh", r.stderr)

    def test_sweep_run(self):
        spec = os.path.join(self.repo, "calibration", "sweeps", "sw.json")
        sweep = os.path.join(self.data, "sweeps", "sw")
        # no build yet: a dry run says it would compile first, and submits nothing
        r = self.submit("ase.sweep", "--spec", spec, "--dryRun")
        self.assertIn("compiles first", r.stdout)
        self.assertFalse(os.path.exists(self.env["FAKE_DB"] + ".calls"))
        # one command: compile (waited for), plan, one task per unit, then the final job collects
        r = self.submit("ase.sweep", "--spec", spec, "--", "--aseSubjDir", "session_ase", rc=0)
        self.assertIn("waiting for it", r.stdout)
        self.assertIn("Built: ", r.stdout)
        self.assertIn("--wait", self.read(self.env["FAKE_DB"] + ".calls").splitlines()[0])
        run = self.run_dir(r)
        self.assertRegex(self.read(os.path.join(run, "jobs.txt")), r"compile=\d+\narray=\d+")
        self.assertTrue(run.endswith("_ase.sweep"))
        self.assertIn("Units: 3", r.stdout)
        self.assertEqual(self.read(os.path.join(run, "units.txt")).split(), ["condA", "condB", "bad1"])
        self.assertIn(f"sweepDir={sweep}", self.read(os.path.join(run, "sweep.txt")))
        self.assertTrue(os.path.exists(os.path.join(run, "code", "calibration", "sweeps", "sw.json")))
        self.assertTrue(os.path.exists(os.path.join(run, "spec.json")))
        self.assertFalse(os.path.exists(os.path.join(run, "sets.sbatch")))          # no motion: no image-sets stage
        arr = self.read(os.path.join(run, "prep_array.sbatch"))
        for line in ("--job-name=hemo_ase.sweep", "--array=1-3\n", "--mem=12G", "--time=0-03:00:00"):
            self.assertIn(line, arr)                                     # slurm.aseSweep defaults
        fin = self.read(os.path.join(run, "finish.sbatch"))
        self.assertIn("--mem=16G", fin)                                  # slurm.aseSweepFinish: it collects
        self.assertIn("--time=0-02:00:00", fin)
        calls = self.read(os.path.join(self.data, "calls.txt")).splitlines()
        plan = [c for c in calls if "--dryRun" in c]
        self.assertEqual(len(plan), 1)
        self.assertIn(f"--spec {spec}", plan[0])
        self.assertIn("--matlabCompiled", plan[0])
        self.assertIn("--aseSubjDir session_ase", plan[0])
        units = [c for c in calls if "--sweepDir" in c]
        self.assertEqual(len(units), 3)
        self.assertIn(f"--sweepDir {sweep} --only condA", units[0])
        self.assertIn("--matlabCompiled", units[0])
        self.assertIn("--aseSubjDir session_ase", units[0])
        collect = [c for c in calls if "--status" in c]
        self.assertEqual(len(collect), 1)
        self.assertIn("--collect", collect[0])
        summ = self.read(os.path.join(run, "summary.txt"))
        self.assertRegex(summ, r"condA\s+done\s+2\s+0\s+00:02:01\s+1\.1G")
        self.assertRegex(summ, r"bad1\s+partial\s+1\s+1\s+")
        self.assertIn("2 unit(s) done, 1 with subjects left or ended early, of 3", summ)
        self.assertIn("fits only what is left", summ)
        self.assertIn(f"Metrics: {sweep}/metrics", summ)
        r = self.submit("status", os.path.basename(run))
        self.assertIn("Units: 3", r.stdout)
        self.assertIn(f"Sweep folder: {sweep}", r.stdout)

    def test_sweep_only_nocollect_killed(self):
        spec = os.path.join(self.repo, "calibration", "sweeps", "sw.json")
        r = self.submit("ase.sweep", "--spec", spec, "--only", "condB,condA", "--noCollect", FAKE_SKIP_TASKS="2")
        run = self.run_dir(r)
        self.assertEqual(self.read(os.path.join(run, "units.txt")).split(), ["condB", "condA"])
        calls = self.read(os.path.join(self.data, "calls.txt"))
        self.assertIn("--only condB,condA", calls)                          # the plan is limited too
        self.assertNotIn("--status", calls)
        summ = self.read(os.path.join(run, "summary.txt"))
        self.assertIn("Metrics: not collected", summ)
        self.assertRegex(summ, r"condB\s+done")
        self.assertRegex(summ, r"condA\s+ended\s+.*TIMEOUT")

    def test_sessions_checked_before_submitting(self):
        def nothing_made():
            slurm = os.path.join(self.data, "slurm")
            self.assertEqual([d for d in (os.listdir(slurm) if os.path.isdir(slurm) else []) if d != "bin"], [])
        r = self.submit("ase.fit", "--sessions", "sub-subjA_ses-1,nosuch", rc=1)
        self.assertIn("1 of 2 session(s) not found; nothing submitted", r.stderr)
        self.assertIn("nosuch: not a session ID", r.stderr)
        r = self.submit("ase.fit", "--sessions", "sub-nosuch_ses-1", rc=1)
        self.assertIn("sub-nosuch_ses-1: not a session of the BIDS dataset", r.stderr)
        nothing_made()
        self.write("hemo/derivatives/hemostat/run_log_x.txt", "Run started: now\n")    # a run log given as a session
        r = self.submit("ase.fit", "--sessions", "run_log_x.txt", rc=1)
        self.assertIn("use --retry <run log>", r.stderr)
        nothing_made()

    def test_prerequisites_checked(self):
        # ase.fit needs ase.preprocess: a session without its ASE folder, header or processed echoes is not ready
        os.makedirs(os.path.join(self.tmp, "hemo", "sub-prepOnly", "ses-1"))      # converted, not preprocessed
        r = self.submit("ase.fit", "--sessions", "sub-prepOnly_ses-1,sub-subjA_ses-1", rc=1, check=True)
        self.assertIn("2 of 2 session(s) not ready for ase.fit; nothing submitted", r.stderr)
        self.assertIn("sub-prepOnly_ses-1: no ASE session folder", r.stderr)
        self.assertIn("sub-subjA_ses-1: no header ase_hdr.json: submit ase.preprocess first", r.stderr)
        sA = os.path.join(self.data, "sub-subjA", "ses-1", "ase")
        for f in ("ase_hdr.json", "preproc/ase_e1_proc.nii.gz", "preproc/ase_e2_proc.nii.gz"):
            os.makedirs(os.path.dirname(os.path.join(sA, f)), exist_ok=True)
            self.write(os.path.join(sA, f), "x")
        r = self.submit("ase.fit", "--sessions", "sub-subjA_ses-1", "--dryRun", check=True, rc=1)
        self.assertIn("no ASE-grid segmentation", r.stderr)
        seg = os.path.join(sA, "anat_ase", "anat_fs_aparc_aseg_ase.nii.gz")      # one segmentation, no record
        os.makedirs(os.path.dirname(seg))
        self.write(seg, "seg")
        r = self.submit("ase.fit", "--sessions", "sub-subjA_ses-1", "--dryRun", check=True, rc=1)
        self.assertIn("anat_ase/anat_fs_aparc_aseg_ase.nii.gz is unknown: no provenance record", r.stderr)
        sys.path.insert(0, os.path.join(REPO, "lib"))
        import hemoProvenance
        hemoProvenance.make_record(seg, "test")                                    # now current
        r = self.submit("ase.fit", "--sessions", "sub-prepOnly_ses-1,sub-subjA_ses-1", "--skipNotReady", "--dryRun",
                        check=True)
        self.assertIn("Left out, not ready for ase.fit (1):", r.stdout)
        self.assertIn("sub-prepOnly_ses-1: no ASE session folder", r.stdout)
        self.assertEqual(self.read(os.path.join(self.run_dir(r), "subjects.txt")).split(), ["sub-subjA_ses-1"])
        self.write(seg, "changed")                                                # stale
        r = self.submit("ase.fit", "--sessions", "sub-subjA_ses-1", "--dryRun", check=True, rc=1)
        self.assertIn("anat_fs_aparc_aseg_ase.nii.gz is stale: the file changed after it was made", r.stderr)
        # ase.preprocess needs anat: the anatomy stage has not run
        r = self.submit("ase.preprocess", "--sessions", "sub-subjA_ses-1", "--dryRun", check=True, rc=1)
        self.assertIn("the anatomy stage has not run for it: submit anat first", r.stderr)
        r = self.submit("ase.preprocess", "--sessions", "sub-subjA_ses-1", "--dryRun", "--noCheck", check=True)
        self.assertIn("Dry run: nothing submitted", r.stdout)

    def test_convert_stage(self):
        r = self.submit("convert")                                              # every DICOM session
        run = self.run_dir(r)
        self.assertTrue(run.endswith("_convert"))
        self.assertEqual(self.read(os.path.join(run, "subjects.txt")).split(), ["bad09_250101", "sa01_250101", "warn03_250101"])
        self.assertNotIn("compile", r.stdout.lower().replace("compiled", ""))   # no MATLAB: no build
        self.assertFalse(os.path.exists(os.path.join(run, "compile.sbatch")))
        arr = self.read(os.path.join(run, "prep_array.sbatch"))
        self.assertIn("# (no MATLAB in this stage)", arr)
        self.assertIn("--job-name=hemo_convert", arr)
        self.assertIn("--mem=4G", arr)                                           # slurm.convert defaults
        calls = self.read(os.path.join(self.data, "calls.txt")).splitlines()
        tasks = [c for c in calls if c.startswith("hemoConvert.sh run")]
        self.assertEqual(len(tasks), 3)
        self.assertIn("--noTables", tasks[0])
        self.assertIn("--sessions sa01_250101", "\n".join(tasks))
        self.assertIn(f"--config {run}/config.json", tasks[0])
        self.assertTrue(calls[-1].startswith("hemoConvert.sh tables"))           # once, in the final job
        log = os.path.join(self.data, "logs", "convert_failures_" + os.path.basename(run)[:-len("_convert")] + ".txt")
        txt = self.read(log)
        self.assertIn("+sa01_250101", txt)
        self.assertIn("Failed bad09_250101:\n  - [bad09_250101] failed: stub failure for bad09_250101", txt)
        self.assertIn("Warnings for warn03_250101:", txt)
        summ = self.read(os.path.join(run, "summary.txt"))
        self.assertIn("2 done, 1 failed or ended early, of 3", summ)
        self.assertIn("Dataset tables: written", summ)
        r = self.submit("convert", "--sessions", "sa01_250101,nosuch01_250101,x", rc=1)
        self.assertIn("2 of 3 session(s) not found; nothing submitted", r.stderr)
        self.assertIn("nosuch01_250101: no DICOM folder", r.stderr)
        self.assertIn("x: neither sub-<s>_ses-<t> nor a source ID", r.stderr)
        self.assertEqual(r.stderr.count("Error"), 1)
        r = self.submit("convert", "--retry", log, "--", "--overwrite")
        self.assertEqual(self.read(os.path.join(self.run_dir(r), "subjects.txt")).split(), ["bad09_250101"])
        self.assertIn("--overwrite", self.read(os.path.join(self.data, "calls.txt")).splitlines()[-2])
        r = self.submit("convert", "--", "--noTables", rc=1)
        self.assertIn("is set by hemoSubmit.sh", r.stderr)

    def test_unpack_stage(self):
        r = self.submit("unpack")                                               # every raw session
        run = self.run_dir(r)
        self.assertTrue(run.endswith("_unpack"))
        self.assertEqual(self.read(os.path.join(run, "subjects.txt")).split(), ["badnew02_251201", "new01_251201"])
        arr = self.read(os.path.join(run, "prep_array.sbatch"))
        self.assertIn("--job-name=hemo_unpack", arr)
        self.assertIn("--mem=2G", arr)                                           # slurm.unpack defaults
        self.assertIn("--time=0-03:00:00", arr)
        calls = self.read(os.path.join(self.data, "calls.txt")).splitlines()
        tasks = [c for c in calls if c.startswith("hemoUnpack.sh run")]
        self.assertEqual(len(tasks), 2)
        self.assertIn("--sessions new01_251201", "\n".join(tasks))
        log = os.path.join(self.data, "logs", "unpack_failures_" + os.path.basename(run)[:-len("_unpack")] + ".txt")
        self.assertIn("+new01_251201", self.read(log))
        self.assertIn("Failed badnew02_251201:", self.read(log))
        r = self.submit("unpack", "--sessions", "new01_251201,sa01_250101", rc=1)  # sa01 is unpacked
        self.assertIn("1 of 2 session(s) not raw; nothing done", r.stderr)
        self.assertIn("sa01_250101: unpacked", r.stderr)
        r = self.submit("convert", "--sessions", "new01_251201", rc=1)            # convert waits for unpack
        self.assertIn("no DICOM folder", r.stderr)
        r = self.submit("convert", "--sessions", "badnew02_251201", rc=1)
        self.assertIn("no series folders in", r.stderr)
        self.assertIn("submit unpack first", r.stderr)

    def test_anat_stage_needs_conversion(self):
        src = os.path.join(self.tmp, "hemo", "sourcedata", "sub-subjA", "ses-1")
        os.makedirs(src)
        self.write(os.path.join(src, "convert.json"), "{}")
        r = self.submit("anat", "--sessions", "sub-subjA_ses-1", rc=1, check=True)     # converted, no recon
        self.assertIn("sub-subjA_ses-1: no FreeSurfer recon at %s/fsrecon/subjA_1: submit recon first" % self.tmp,
                      r.stderr)
        os.makedirs(os.path.join(self.tmp, "fsrecon", "subjA_1", "mri"))
        r = self.submit("anat", "--sessions", "sub-subjA_ses-1,sub-warnC_ses-1", rc=1, check=True)
        self.assertIn("1 of 2 session(s) not ready for anat", r.stderr)
        self.assertIn("sub-warnC_ses-1: not converted (no sourcedata/sub-warnC/ses-1/convert.json): submit convert first", r.stderr)
        r = self.submit("anat", "--sessions", "sub-subjA_ses-1,sub-warnC_ses-1", "--skipNotReady", check=True)
        run = self.run_dir(r)
        self.assertEqual(self.read(os.path.join(run, "subjects.txt")).split(), ["sub-subjA_ses-1"])
        calls = self.read(os.path.join(self.data, "calls.txt")).splitlines()
        self.assertTrue(calls[0].startswith("hemoAnat.sh run "))
        self.assertIn("--sessions sub-subjA_ses-1", calls[0])
        self.assertEqual(len(calls), 1)                                          # no final step
        self.assertIn("1 done, 0 failed", self.read(os.path.join(run, "summary.txt")))

    def test_recon_stage(self):
        for subj in ("subjA", "warnC"):                                          # converted, with a T1
            anat = os.path.join(self.tmp, "hemo", "sub-" + subj, "ses-1", "anat")
            os.makedirs(anat)
            self.write(os.path.join(anat, "sub-%s_ses-1_T1w.nii.gz" % subj), "x")
            src = os.path.join(self.tmp, "hemo", "sourcedata", "sub-" + subj, "ses-1")
            os.makedirs(src)
            self.write(os.path.join(src, "convert.json"), "{}")
        os.makedirs(os.path.join(self.tmp, "fsrecon", "warnC_1", "mri"))           # already has a recon
        r = self.submit("recon", "--dryRun", check=True)                          # by default: only subjA
        run = self.run_dir(r)
        self.assertEqual(self.read(os.path.join(run, "subjects.txt")).split(), ["sub-subjA_ses-1"])
        arr = self.read(os.path.join(run, "prep_array.sbatch"))
        self.assertIn("--cpus-per-task=4", arr)                                  # slurm.recon defaults
        self.assertIn("--time=1-00:00:00", arr)
        self.assertIn("MATLAB: not used by this stage", r.stdout)
        self.assertIn("  sub-subjA_ses-1\n", r.stdout)                            # the sessions are listed
        r = self.submit("recon", "--sessions", "sub-warnC_ses-1", rc=1, check=True)
        self.assertIn("has a recon at %s/fsrecon/warnC_1 (remove it by hand to redo)" % self.tmp, r.stderr)

    def test_validate_stage(self):
        r = self.submit("validate", "--dryRun")
        run = self.run_dir(r)
        self.assertEqual(self.read(os.path.join(run, "subjects.txt")).split(), ["dataset"])   # one task
        arr = self.read(os.path.join(run, "prep_array.sbatch"))
        self.assertIn("--array=1-1", arr)
        self.assertIn("--mem=4G", arr)                                             # slurm.validate defaults
        self.assertIn("--time=0-01:00:00", arr)
        self.assertRegex(arr, r'hemoConvert\.sh" validate --config "[^"]*" --set "paths\.allSubjDir=[^"]*" \\\n\s* >')
        self.assertNotIn("--sessions", arr)
        self.assertIn("MATLAB: not used by this stage", r.stdout)
        r = self.submit("validate", "--sessions", "sub-subjA_ses-1", "--dryRun", rc=1)
        self.assertIn("validate checks the whole BIDS dataset: it takes no --sessions", r.stderr)

    def test_asl_stage_only_sessions_with_asl(self):
        perf = os.path.join(self.tmp, "hemo", "sub-subjA", "ses-1", "perf")
        os.makedirs(perf)
        self.write(os.path.join(perf, "sub-subjA_ses-1_acq-pasl_asl.nii.gz"), "x")
        r = self.submit("asl", "--dryRun", "--noCheck")
        run = self.run_dir(r)
        self.assertEqual(self.read(os.path.join(run, "subjects.txt")).split(), ["sub-subjA_ses-1"])
        self.assertIn("--mem=8G", self.read(os.path.join(run, "prep_array.sbatch")))     # slurm.asl defaults
        r = self.submit("asl", "--sessions", "sub-warnC_ses-1", "--dryRun", check=True, rc=1)
        self.assertIn("sub-warnC_ses-1: no perf/*_asl.nii.gz in its BIDS folder: nothing for asl to do", r.stderr)

    def test_stages_and_old_commands(self):
        r = self.submit("stages")
        self.assertRegex(r.stdout.splitlines()[0], r"^STAGE\s+NEEDS\s+WHAT IT DOES")
        self.assertRegex(r.stdout, r"ase\.fit\s+ase\.preprocess\s+ASE fits")
        r = self.submit("preprocess", rc=1)
        self.assertIn("ase.preprocess, ase.fit or ase.sweep", r.stderr)
        r = self.submit("ase.nope", rc=1)
        self.assertIn("unknown command ase.nope", r.stderr)
        self.assertIn("(a stage: unpack, convert, recon, anat, asl, ase.preprocess, ase.fit, validate, ase.sweep; or status", r.stderr)

    def test_mem_time_checked(self):
        r = self.submit("ase.fit", "--sessions", "sub-subjA_ses-1", "--mem", "12GB", rc=1)
        self.assertIn("--mem must be a size", r.stderr)
        r = self.submit("ase.fit", "--sessions", "sub-subjA_ses-1", "--time", "2h", rc=1)
        self.assertIn("--time must be", r.stderr)

    def test_sweep_options_refused(self):
        spec = os.path.join(self.repo, "calibration", "sweeps", "sw.json")
        r = self.submit("ase.sweep", rc=1)
        self.assertIn("sweep needs --spec", r.stderr)
        r = self.submit("ase.sweep", "--spec", spec, "--sessions", "sub-subjA_ses-1", rc=1)
        self.assertIn("not for sweeps", r.stderr)
        r = self.submit("ase.sweep", "--spec", spec, "--", "--sweepDir", "x", rc=1)
        self.assertIn("is set by hemoSubmit.sh", r.stderr)
        r = self.submit("ase.fit", "--spec", spec, rc=1)
        self.assertIn("are for sweeps", r.stderr)
        r = self.submit("ase.fit", "--noWait", rc=1)
        self.assertIn("are for sweeps", r.stderr)
        r = self.submit("ase.fit", "--partition", "basic pubcpu", "--dryRun", rc=1)
        self.assertIn("comma-separated", r.stderr)

    def test_sweep_motion_sets_stage(self):
        spec = os.path.join(self.repo, "calibration", "sweeps", "swm.json")
        r = self.submit("ase.sweep", "--spec", spec)
        run = self.run_dir(r)
        self.assertEqual(self.read(os.path.join(run, "set_subjects.txt")).split(), ["sA", "sB", "sC"])
        self.assertIn("Image sets first: 3 subject(s)", r.stdout)
        sets = self.read(os.path.join(run, "sets.sbatch"))
        self.assertIn("--array=1-3\n", sets)
        self.assertIn("--job-name=hemo_sweep_sets", sets)
        calls = self.read(os.path.join(self.data, "calls.txt"))
        for sub in ("sA", "sB", "sC"):
            self.assertIn(f"--prepSets {sub}", calls)
        jobs = self.read(os.path.join(run, "jobs.txt"))
        setsId = re.search(r"sets=(\d+)", jobs).group(1)
        sb = [l for l in self.read(self.env["FAKE_DB"] + ".calls").splitlines() if "prep_array.sbatch" in l]
        self.assertIn(f"--dependency=afterany:{setsId}", sb[0])                    # the units wait for the sets
        summ = self.read(os.path.join(run, "summary.txt"))
        self.assertIn(f"Image sets (array job {setsId}, 3 subjects): COMPLETED 3", summ)
        r = self.submit("status", os.path.basename(run))
        self.assertIn(f"Image sets, array job {setsId} (3 subjects): COMPLETED 3", r.stdout)
        r = self.submit("ase.sweep", "--spec", spec, "--dryRun")
        self.assertIn("sets.sbatch", r.stdout)
        self.assertIn("--dependency=afterany:<sets array>", r.stdout)

    def test_sweep_no_wait(self):
        spec = os.path.join(self.repo, "calibration", "sweeps", "sw.json")
        sweep = os.path.join(self.data, "sweeps", "sw")
        r = self.submit("ase.sweep", "--spec", spec, "--noWait")
        self.assertIn("Submitted compile job", r.stdout)
        first = self.run_dir(r)
        self.assertNotIn("array=", self.read(os.path.join(first, "jobs.txt")))
        self.assertNotIn("--wait", self.read(self.env["FAKE_DB"] + ".calls"))
        self.assertFalse(os.path.exists(sweep))                            # not planned
        r = self.submit("status", os.path.basename(first))
        self.assertIn("only the build", r.stdout)
        r = self.submit("ase.sweep", "--spec", spec)                            # the build exists now
        self.assertIn("Units: 3", r.stdout)
        self.assertNotIn("Compiling first", r.stdout)

    def test_sweep_compile_fails(self):
        spec = os.path.join(self.repo, "calibration", "sweeps", "sw.json")
        r = self.submit("ase.sweep", "--spec", spec, rc=1, FAKE_COMPILE_FAIL="1")
        self.assertIn("made no build", r.stderr)
        self.assertIn("stub mcc failed", r.stderr)                          # the end of the compile log
        self.assertEqual(len(self.read(self.env["FAKE_DB"] + ".calls").splitlines()), 1)   # nothing else
        self.assertFalse(os.path.exists(os.path.join(self.data, "sweeps", "sw")))

    def test_partitions_and_pending_reasons(self):
        r = self.submit("ase.fit", "--sessions", "sub-subjA_ses-1,sub-warnC_ses-1", "--partition", "basic,pubcpu,rtx8000")
        run = self.run_dir(r)
        for f in ("prep_array.sbatch", "finish.sbatch", "compile.sbatch"):
            self.assertIn("#SBATCH --partition=basic,pubcpu,rtx8000\n", self.read(os.path.join(run, f)))
        self.assertIn("partition basic,pubcpu,rtx8000", r.stdout)
        # as if the run were still going: sub-subjA_ses-1 running on leo, sub-warnC_ses-1 waiting
        self.write("sq.txt", "1|RUNNING|pubcpu|leo|5:01|None\n2|PENDING|basic,pubcpu,rtx8000|(null)|0:00|Priority\n")
        self.write("sq_all.txt", "basic\nbasic,pubcpu\nrtx8000\n")
        r = self.submit("status", os.path.basename(run))
        self.assertRegex(r.stdout, r"running: sub-subjA_ses-1\s+on pubcpu \(leo\), 5:01")
        self.assertIn("pending, waiting for Priority (basic,pubcpu,rtx8000): sub-warnC_ses-1", r.stdout)
        self.assertIn("hemoSubmit.sh move", r.stdout)
        self.assertRegex(r.stdout, r"basic\*\s+up\s+716/720\s+4\s+30\s+2")      # this run's, 2 pending (all users)
        self.assertRegex(r.stdout, r"pubcpu\*\s+up\s+10/48\s+38\s+1\s+1")
        self.assertRegex(r.stdout, r"rtx8000\*\s+up\s+60/160\s+100\s+5\s+1")
        self.assertRegex(self.read(os.path.join(run, "summary.txt")), r"sub-subjA_ses-1\s+done\s+\S+\s+\S+\s+basic\s")

    def test_adaptive_cap(self):
        run = self.run_dir(self.submit("ase.fit", "--sessions", "sub-subjA_ses-1,sub-warnC_ses-1,sub-bad1_ses-1", "--partition", "basic,pubcpu"))
        arr = re.search(r"array=(\d+)", self.read(os.path.join(run, "jobs.txt"))).group(1)
        fin = re.search(r"finish=(\d+)", self.read(os.path.join(run, "jobs.txt"))).group(1)
        db = self.env["FAKE_DB"];  done = self.read(db)
        self.write(db, done.replace(f"{fin}|COMPLETED|", f"{fin}|PENDING|"))      # the run still going
        self.write("sq.txt", "1|RUNNING|basic|n1|1:00|None\n2|PENDING|basic|(null)|0:00|Priority\n3|PENDING|basic|(null)|0:00|Priority\n")
        sc = db + ".scontrol"
        def follow(*extra, **env):
            p = subprocess.Popen([BASH, os.path.join(self.repo, "bin", "hemoSubmit.sh"), "status", run, "--follow",
                                  "--interval", "1", "--keepIdle", "25%", "--minTasks", "1", *extra], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, env=dict(self.env, **env))
            import time; time.sleep(2.2)
            self.write(db, done)                                                # the run ends: the loop stops
            out, err = p.communicate(timeout=20)
            self.write(db, done.replace(f"{fin}|COMPLETED|", f"{fin}|PENDING|"))
            self.assertEqual(err, "")
            return out
        # busy: 42 idle of 768, keep 192 -> 1 running + negative room: the minimum (1)
        out = follow()
        self.assertIn(f"update JobId={arr} ArrayTaskThrottle=1", self.read(sc))
        self.assertIn("Cap: 1 task(s) at once", out)
        self.assertRegex(out, r"if the watcher stops, the caps stay: subjects \d+: 1 at once \(of 3\)")
        self.assertIn("partitions:  basic,pubcpu: 768 CPUs, 42 idle", out)
        self.assertIn("reserve:     192 CPUs kept idle (25%)", out)
        self.assertIn("room:        -150 CPUs above the reserve = -50 task(s) of 3 core(s)", out)
        # idle: 600 + 38 idle of 768 -> room for all 3 (the maximum, the run's tasks)
        self.write("sinfo.txt", "basic|up|120/600/0/720|30\npubcpu|up|10/38/0/48|1\n")
        out = follow(FAKE_SINFO_FILE=os.path.join(self.tmp, "sinfo.txt"))
        self.assertIn(f"update JobId={arr} ArrayTaskThrottle=3", self.read(sc))
        self.assertIn("(was 1)", out)
        # another user's job waiting for resources: raised anyway (SLURM's priorities decide), unless --yield
        self.write(db + ".throttle", "1\n")
        self.write("users.txt", "someoneelse|Resources\nthirdone|Dependency\n")
        users = dict(FAKE_SINFO_FILE=os.path.join(self.tmp, "sinfo.txt"), FAKE_SQ_USERS=os.path.join(self.tmp, "users.txt"))
        out = follow(**users)
        self.assertIn("Cap: 3 task(s)", out)
        self.assertIn("others:      1 job(s) of other users waiting for resources; not yielding", out)   # not the Dependency one
        self.write(db + ".throttle", "1\n")
        out = follow("--yield", **users)
        self.assertIn("Cap: 1 task(s)", out)
        self.assertIn("yielding: the cap is not raised while any wait", out)
        # SLURM's 0 is no cap: read as all tasks, so a busy partition lowers it from there
        self.write(db + ".throttle", "0\n")
        out = follow()
        self.assertIn("(was 3)", out)
        cap = self.read(os.path.join(run, "cap.txt"))
        self.assertIn("cap 3 -> 1", cap)                                   # no cap (0) = all 3 tasks
        self.assertIn("cap 1 -> 3", cap)
        # every task started: nothing to cap, and no update tried (SLURM would refuse it)
        n = len(self.read(sc).splitlines())
        self.write("sq.txt", "1|RUNNING|basic|n1|1:00|None\n2|RUNNING|basic|n2|1:00|None\n3|RUNNING|basic|n3|1:00|None\n")
        out = follow()
        self.assertIn("Cap: not needed now", out)
        self.assertRegex(out, r"if the watcher stops, the caps stay: subjects \d+: 1 at once \(of 3\)")
        self.assertEqual(len(self.read(sc).splitlines()), n)
        # a refused update shows SLURM's message
        self.write("sq.txt", "1|RUNNING|basic|n1|1:00|None\n2|PENDING|basic|(null)|0:00|Priority\n")
        self.write(db + ".throttle", "3\n")
        out = follow(FAKE_SCONTROL_FAIL="1")
        self.assertIn("Cap: could not set ArrayTaskThrottle=1", out)
        self.assertIn("scontrol: slurm_update error: Job is no longer pending execution", out)
        r = self.submit("status", run, "--keepIdle", "25%", rc=1)
        self.assertIn("needs --follow", r.stderr)
        r = self.submit("status", run, "--follow", "--keepIdle", "95%", rc=1)
        self.assertIn("from 0 to 90", r.stderr)

    def test_move(self):
        spec = os.path.join(self.repo, "calibration", "sweeps", "sw.json")
        run = self.run_dir(self.submit("ase.sweep", "--spec", spec))
        arr = re.search(r"array=(\d+)", self.read(os.path.join(run, "jobs.txt"))).group(1)
        # condA running, condB and bad1 waiting
        self.write("sq.txt", "1|RUNNING|basic|node3|1:00|None\n2|PENDING|basic|(null)|0:00|Priority\n"
                             "3|PENDING|basic|(null)|0:00|Resources\n")
        sc = self.env["FAKE_DB"] + ".scontrol"
        r = self.submit("move", "--partition", "basic,pubcpu", "--dryRun")              # the latest run
        self.assertRegex(r.stdout, r"condB\s+task 2\s+pending \(Priority, basic\): would move to basic,pubcpu")
        self.assertIn("Dry run: nothing moved.", r.stdout)
        self.assertFalse(os.path.exists(sc))
        r = self.submit("move", os.path.basename(run), "--only", "bad1", "--partition", "basic,pubcpu")
        self.assertEqual(self.read(sc).split(), [f"update", f"JobId={arr}_3", "Partition=basic,pubcpu"])
        self.assertRegex(r.stdout, r"bad1\s+task 3\s+moved: basic -> basic,pubcpu \(was waiting for Resources\)")
        self.assertRegex(self.read(os.path.join(run, "moves.txt")), r"task 3\tbad1\tbasic -> basic,pubcpu\twaiting for Resources")
        r = self.submit("move", "--partition", "pubcpu")                               # all: only the pending ones
        self.assertEqual(len(self.read(sc).splitlines()), 3)
        self.assertRegex(r.stdout, r"condA\s+task 1\s+RUNNING on basic: left alone")
        self.assertIn("2 task(s) moved", r.stdout)
        r = self.submit("move", "--only", "nope", "--partition", "pubcpu", rc=1)
        self.assertIn("nope is not in this run", r.stderr)
        r = self.submit("move", "--only", "condB", rc=1)
        self.assertIn("move needs --partition", r.stderr)
        r = self.submit("move", "--only", "condB", "--partition", "pubcpu", FAKE_SCONTROL_FAIL="1")
        self.assertIn("scontrol update failed", r.stdout)
        self.assertIn("No task moved.", r.stdout)

    def test_status_follow(self):
        run = self.run_dir(self.submit("ase.fit", "--sessions", "sub-subjA_ses-1"))
        # every job has ended: shown once, then it stops
        r = self.submit("status", os.path.basename(run), "--follow", "--interval", "1")
        self.assertEqual(r.stdout.count("----- "), 1)
        self.assertIn("The run has ended.", r.stdout)
        self.assertEqual(r.stderr, "")                                    # e.g. no unbound variable at exit
        # the final job pending: shown again until it has ended
        fin = re.search(r"finish=(\d+)", self.read(os.path.join(run, "jobs.txt"))).group(1)
        db = self.env["FAKE_DB"]
        done = self.read(db)
        self.write(db, done.replace(f"{fin}|COMPLETED|", f"{fin}|PENDING|"))
        p = subprocess.Popen([BASH, os.path.join(self.repo, "bin", "hemoSubmit.sh"), "status", run,
                              "--follow", "--interval", "1"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, env=self.env)
        import time
        time.sleep(2.5)
        self.assertIsNone(p.poll())                                        # still watching
        self.write(db, done)
        out, err = p.communicate(timeout=20)
        self.assertEqual(err, "")
        self.assertGreaterEqual(out.count("----- "), 3)
        self.assertIn("Final job: PENDING", out)
        self.assertIn("again every 1s until the run has ended", out)
        self.assertTrue(out.rstrip().endswith("The run has ended."))
        r = self.submit("status", run, "--follow", "--interval", "0", rc=1)
        self.assertIn("--interval must be", r.stderr)

    def test_status_sweep_progress_before_summary(self):
        spec = os.path.join(self.repo, "calibration", "sweeps", "sw.json")
        run = self.run_dir(self.submit("ase.sweep", "--spec", spec))
        os.remove(os.path.join(run, "summary.txt"))                        # as while the units run
        self.write("hemo/derivatives/hemostat/sweeps/sw/sweep.log", "[t] Unit 1/1 condA: 2 of 23 fitted\n")
        r = self.submit("status", os.path.basename(run))
        self.assertIn("sweep.log:\n  [t] Unit 1/1 condA: 2 of 23 fitted", r.stdout)
        last = self.read(os.path.join(self.data, "calls.txt")).splitlines()[-1]
        self.assertIn("--status " + os.path.join(self.data, "sweeps", "sw"), last)
        self.assertNotIn("--collect", last)

    def test_build_reused_and_matlab_fallback(self):
        r = self.submit("ase.preprocess", "--sessions", "sub-subjA_ses-1")
        self.assertIn("a compile job builds", r.stdout)
        r = self.submit("ase.preprocess", "--sessions", "sub-subjA_ses-1")
        self.assertIn("MATLAB: compiled build", r.stdout)               # same MATLAB code: no new build
        self.assertEqual(len(self.read(os.path.join(self.data, "slurm", "bin", "builds.txt")).split()), 1)
        self.assertNotIn("compile=", self.read(os.path.join(self.run_dir(r), "jobs.txt")))
        r = self.submit("ase.preprocess", "--sessions", "sub-subjA_ses-1", "--compiled", "no")
        arr = self.read(os.path.join(self.run_dir(r), "prep_array.sbatch"))
        self.assertIn("--license=matlab:1", arr)
        self.assertIn("--array=1-1%5", arr)
        self.assertNotIn("matlabCompiled", self.read(os.path.join(self.data, "calls.txt")).splitlines()[-2])
        r = self.submit("ase.preprocess", "--compiled", "no", "--maxConcurrent", "0", rc=1)
        self.assertIn("needs a --maxConcurrent limit", r.stderr)

    def test_compile_failure_cancels_tasks(self):
        r = self.submit("ase.preprocess", FAKE_COMPILE_FAIL="1")
        run = self.run_dir(r)
        summ = self.read(os.path.join(run, "summary.txt"))
        self.assertRegex(summ, r"Compile job \d+: FAILED \(the tasks did not run")
        self.assertRegex(summ, r"sub-subjA_ses-1\s+ended\s+.*CANCELLED")
        self.assertIn("0 done, 3 failed or ended early", summ)

    def test_killed_task_and_retry(self):
        r = self.submit("ase.preprocess", FAKE_SKIP_TASKS="1")
        run = self.run_dir(r)
        summ = self.read(os.path.join(run, "summary.txt"))
        self.assertRegex(summ, r"sub-subjA_ses-1\s+ended\s+01:00:00\s+7\.9G\s+basic\s+no result: the task ended early \(TIMEOUT\)")
        log = os.path.join(self.data, "logs", "prepASE_failures_" + os.path.basename(run)[:-len("_ase.preprocess")] + ".txt")
        self.assertIn("Failed sub-subjA_ses-1:\n  - the SLURM task ended without a result (state TIMEOUT)", self.read(log))
        r = self.submit("ase.preprocess", "--retry", log)
        self.assertIn("Retry: 1 of 3 sessions completed", r.stdout)
        self.assertEqual(self.read(os.path.join(self.run_dir(r), "subjects.txt")).split(), ["sub-subjA_ses-1", "sub-bad1_ses-1"])

    def test_snapshot_is_committed_code(self):
        p = os.path.join(self.repo, "bin", "asePreProcess.sh")
        self.write("repo/bin/asePreProcess.sh", self.read(p).replace("VERSION 1", "VERSION 2"))
        r = self.submit("ase.preprocess", "--sessions", "sub-subjA_ses-1", "--dryRun")
        self.assertIn("WARNING: the checkout has uncommitted changes", r.stdout)
        run = self.run_dir(r)
        self.assertIn("STUB VERSION 1", self.read(os.path.join(run, "code/bin/asePreProcess.sh")))
        self.assertIn("NOT in this snapshot", self.read(os.path.join(run, "COMMIT")))

    def test_dry_run_submits_nothing(self):
        r = self.submit("ase.preprocess", "--sessions", "sub-subjA_ses-1,sub-warnC_ses-1", "--cpus", "4", "--mail", "NONE", "--dryRun")
        run = self.run_dir(r)
        self.assertIn("Dry run: nothing submitted", r.stdout)
        self.assertFalse(os.path.exists(self.env["FAKE_DB"] + ".calls"))
        self.assertFalse(os.path.exists(os.path.join(run, "jobs.txt")))
        self.assertIn("--cpus-per-task=4", self.read(os.path.join(run, "prep_array.sbatch")))
        self.assertNotIn("--mail-type", self.read(os.path.join(run, "finish.sbatch")))
        r = self.submit("status", os.path.basename(run), rc=1)
        self.assertIn("not submitted", r.stderr)

    def test_no_sbatch_stops_before_the_run_folder(self):
        r = self.submit("ase.preprocess", rc=1, SBATCH="sbatch_that_does_not_exist")
        self.assertIn("submit from the MLSC login node", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.data, "slurm")))
        r = self.submit("ase.preprocess", "--dryRun", SBATCH="sbatch_that_does_not_exist")   # a dry run still works
        self.assertIn("Dry run: nothing submitted", r.stdout)

    def test_options_set_by_submit_refused(self):
        r = self.submit("ase.preprocess", "--", "--singleSubjID", "x", rc=1)
        self.assertIn("is set by hemoSubmit.sh", r.stderr)
        r = self.submit("ase.preprocess", "--mail", "SOMETIMES", rc=1)
        self.assertIn("--mail must be", r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
