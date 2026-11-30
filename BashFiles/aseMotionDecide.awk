# aseMotionDecide.awk: motion decision from anchor-frame transforms (asePreProcess.sh stage 7,
# motionMode=anchors). See docs/motion-correction-plan.md.
#
# Run with no input files (everything happens in BEGIN):
#   awk -f aseMotionDecide.awk -v nF=98 -v anchors=0,5,... -v nReps=2 -v nSweep=45 \
#       -v vx=1.71875 -v vy=1.71875 -v vz=4.8 \
#       -v low=0.3 -v jumpT=0.5 -v jumpAct=exclude -v highT=1 -v highAct=exclude -v repDrop=0.5 \
#       -v matFile=<anchor matrices> -v parFile=<anchor 3dvolreg -dfile> -v xyzFile=<mask xyz> \
#       -v outMat=<per-frame matrices> -v outPar=<per-frame parameters> -v outUse=<frame use>
#
# anchors : 0-based frame indices of the anchor frames, ascending (one matrix row each in matFile)
# matFile : 3dvolreg -1Dmatrix_save output (DICOM xyz, 12 numbers per row, base -> frame)
# parFile : 3dvolreg -dfile output (n roll pitch yaw dS dL dP rmsold rmsnew)
# xyzFile : 3dmaskdump -xyz -noijk output (x y z value) of the brain mask, DICOM (RAI) mm
# vx vy vz: voxel size (mm) along the DICOM x, y, z axes
#
# Transforms for the other frames are interpolated linearly (all 12 entries) in acquisition order;
# frames before the first anchor take the first anchor's transform, frames after the last anchor
# (including the z-shim block) hold the last one.
# Displacement of a transform T: max over mask voxels x of |(T x - x) ./ [vx vy vz]| (voxels).
# D = displacement from frame 0 (the base); J = displacement between consecutive anchors.
# Rules: max D < low -> decision "none" (no correction, no exclusion). Otherwise "correct", and
#   frames strictly between two anchors with J > jumpT are "in motion" (jumpAct),
#   frames with D > highT are "high" (highAct); a repetition whose excluded fraction exceeds
#   repDrop is dropped whole.
# Writes outMat, outPar, outUse (one 0/1 per frame) and prints key=value results on stdout.

function die(msg) { print "aseMotionDecide: " msg > "/dev/stderr"; exit 1 }

# max over mask voxels of the voxel-normalised length of T*[x;1] - minusI*x, T in the global T[1..12]
function maxdisp(minusI,    i, dx, dy, dz, d, m) {
	m = 0
	for (i = 1; i <= nV; i++) {
		dx = (T[1]*X[i] + T[2]*Y[i] + T[3]*Z[i]  + T[4]  - minusI*X[i]) / vx
		dy = (T[5]*X[i] + T[6]*Y[i] + T[7]*Z[i]  + T[8]  - minusI*Y[i]) / vy
		dz = (T[9]*X[i] + T[10]*Y[i] + T[11]*Z[i] + T[12] - minusI*Z[i]) / vz
		d = dx*dx + dy*dy + dz*dz
		if (d > m) m = d
	}
	return sqrt(m)
}

function csvAdd(s, v) { return (s == "" ? v : s "," v) }

BEGIN {
	nA = split(anchors, A, ",")
	if (nA < 1) die("no anchor frames")
	for (k = 1; k <= nA; k++) { A[k] += 0; if (k > 1 && A[k] <= A[k-1]) die("anchors must be ascending") }
	if (A[nA] >= nF) die("anchor frame beyond the last frame")

	k = 0
	while ((getline line < matFile) > 0) {
		if (line ~ /^[ \t]*#/ || line ~ /^[ \t]*$/) continue
		n = split(line, v, " "); if (n < 12) die("matrix row with fewer than 12 numbers in " matFile)
		k++; for (j = 1; j <= 12; j++) M[k, j] = v[j] + 0
	}
	close(matFile)
	if (k != nA) die("expected " nA " matrices in " matFile ", found " k)

	k = 0
	while ((getline line < parFile) > 0) {
		if (line ~ /^[ \t]*#/ || line ~ /^[ \t]*$/) continue
		n = split(line, v, " "); if (n < 7) die("parameter row with fewer than 7 columns in " parFile)
		k++; for (j = 1; j <= 6; j++) P[k, j] = v[j+1] + 0
	}
	close(parFile)
	if (k != nA) die("expected " nA " parameter rows in " parFile ", found " k)

	nV = 0
	while ((getline line < xyzFile) > 0) {
		n = split(line, v, " "); if (n < 3) continue
		nV++; X[nV] = v[1] + 0; Y[nV] = v[2] + 0; Z[nV] = v[3] + 0
	}
	close(xyzFile)
	if (nV == 0) die("empty brain mask (" xyzFile ")")

	# ---- interpolation: bracketing anchors and weight per frame ----
	k = 1
	for (f = 0; f < nF; f++) {
		if (f <= A[1])       { lo[f] = 1;  hi[f] = 1;  w[f] = 0 }
		else if (f >= A[nA]) { lo[f] = nA; hi[f] = nA; w[f] = 0 }
		else {
			while (A[k+1] <= f) k++
			lo[f] = k; hi[f] = k + 1; w[f] = (f - A[k]) / (A[k+1] - A[k])
		}
		isAnchor[f] = 0
	}
	for (k = 1; k <= nA; k++) isAnchor[A[k]] = k

	printf "# per-frame echo-1 transforms (DICOM, base -> frame): anchors from 3dvolreg, others interpolated (aseMotionDecide.awk)\n" > outMat
	printf "# frame roll pitch yaw dS dL dP: anchors from 3dvolreg, others interpolated (aseMotionDecide.awk)\n" > outPar
	for (f = 0; f < nF; f++) {
		row = ""
		for (j = 1; j <= 12; j++) row = row sprintf(" %.9g", (1 - w[f]) * M[lo[f], j] + w[f] * M[hi[f], j])
		print substr(row, 2) > outMat
		row = sprintf("%d", f)
		for (j = 1; j <= 6; j++) row = row sprintf(" %.6f", (1 - w[f]) * P[lo[f], j] + w[f] * P[hi[f], j])
		print row > outPar
	}
	close(outMat); close(outPar)

	# ---- D at the anchors, J between consecutive anchors ----
	metric = -1; worst = A[1]
	for (k = 1; k <= nA; k++) {
		for (j = 1; j <= 12; j++) T[j] = M[k, j]
		Da[k] = maxdisp(1)
		if (Da[k] > metric) { metric = Da[k]; worst = A[k] }
		if (k > 1) {
			for (j = 1; j <= 12; j++) T[j] = M[k, j] - M[k-1, j]
			Ja[k] = maxdisp(0)
		} else Ja[k] = 0
	}
	decision = (metric < low) ? "none" : "correct"

	# ---- per-frame flags (only when the run is corrected) ----
	for (f = 0; f < nF; f++) { jumpF[f] = 0; highF[f] = 0; repF[f] = 0; use[f] = 1 }
	if (decision == "correct") {
		for (k = 2; k <= nA; k++)
			if (Ja[k] > jumpT)
				for (f = A[k-1] + 1; f < A[k]; f++) jumpF[f] = 1
		for (f = 0; f < nF; f++) {
			if (isAnchor[f])        Df = Da[isAnchor[f]]
			else if (lo[f] == hi[f]) Df = Da[lo[f]]
			else if (Da[lo[f]] > highT || Da[hi[f]] > highT) {
				# between anchors the displacement is at most the larger anchor's, so it is only
				# computed exactly where one of them is above highT
				for (j = 1; j <= 12; j++) T[j] = (1 - w[f]) * M[lo[f], j] + w[f] * M[hi[f], j]
				Df = maxdisp(1)
			} else Df = -1
			if (Df > highT) highF[f] = 1
		}
		for (f = 0; f < nF; f++)
			if ((jumpF[f] && jumpAct == "exclude") || (highF[f] && highAct == "exclude")) use[f] = 0
		for (r = 0; r < nReps; r++) {
			cnt = 0
			for (f = r*nSweep; f < (r+1)*nSweep; f++) if (!use[f]) cnt++
			if (nSweep > 0 && cnt / nSweep > repDrop) {
				repDropped = csvAdd(repDropped, r + 1)
				for (f = r*nSweep; f < (r+1)*nSweep; f++) if (use[f]) { use[f] = 0; repF[f] = 1 }
			}
		}
	}

	nEx = 0
	for (f = 0; f < nF; f++) {
		print use[f] > outUse
		if (jumpF[f]) jumpL = csvAdd(jumpL, f)
		if (highF[f]) highL = csvAdd(highL, f)
		if (repF[f])  repL  = csvAdd(repL, f)
		if (!use[f]) { exL = csvAdd(exL, f); nEx++ }
	}
	close(outUse)
	for (k = 1; k <= nA; k++) { dL = csvAdd(dL, sprintf("%.4f", Da[k])); jL = csvAdd(jL, sprintf("%.4f", Ja[k])) }

	print "decision=" decision
	printf "metric=%.4f\n", metric
	print "worstFrame=" worst
	print "nMaskVoxels=" nV
	print "anchorD=" dL
	print "anchorJ=" jL
	print "jumpFrames=" jumpL
	print "highFrames=" highL
	print "repDropped=" repDropped
	print "repDropFrames=" repL
	print "excluded=" exL
	print "nExcluded=" nEx
}
