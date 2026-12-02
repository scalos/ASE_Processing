function R = aseMotionDecide(opts)
% aseMotionDecide  Motion decision from anchor-frame transforms (asePreProcess.sh stage 7,
% motionMode=anchors; also used by motionReport). See docs/motion-correction-plan.md.
%
%   R = aseMotionDecide('hdrFile',h, 'baseFile',b, 'maskFile',m, 'anchorMatFile',am, ...
%                       'anchorParFile',ap, <settings>, <outputs>)
%
% Inputs (files from the session):
%   hdrFile       ase_hdr.json (frame layout, dTE per frame)
%   baseFile      ase_base.nii.gz (the reference; its grid gives voxel sizes)
%   baseFrame     the echo-1 frame ase_base was made from (0-based; recorded, and labels the reference)
%   maskFile      brain mask on the ASE grid (ase_brain_mask.nii.gz, or a 3dAutomask of the base)
%   anchorMatFile 3dvolreg -1Dmatrix_save of the anchor frames (DICOM xyz, base -> frame)
%   anchorParFile 3dvolreg -dfile of the anchor frames (n roll pitch yaw dS dL dP rmsold rmsnew)
%   anchors       0-based anchor frames as registered (checked against the header; optional)
% Settings (voxels = displacement components / voxel size): anchorMaxDTE, threshLow, jumpThresh,
%   jumpAction, threshHigh, highAction, repDropFrac, applyInterp (recorded only); jumpRule
%   ('displacement' | 'parameters'), jumpTransMM, jumpRotRad (used by jumpRule = 'parameters')
% Outputs, each written only if a file name is given: outMat (per-frame matrices), outPar
%   (per-frame parameters), outUse (one 0/1 per frame), outDecision (json; with sigA, sigB,
%   reason, maskLabel, volregOpts recorded as given)
%
% Method: anchors = sweep frames with dTE <= anchorMaxDTE. Other frames' matrices are interpolated
% linearly in acquisition order (12 entries); before the first anchor the first is used, after the
% last anchor (incl. the z-shim block) the last is held. D(frame) = max over mask voxels x of
% |(T x - x) ./ voxel size|; J(anchor k) = same for T_k x - T_{k-1} x. Jump rule 'parameters' (as
% An's lab, cal_motion_frame_by_thresholds, applied between anchors): dT(k) = largest |change| of
% dS, dL, dP (mm), dR(k) = largest |change| of roll, pitch, yaw (rad); a jump when dT > jumpTransMM
% or dR > jumpRotRad. Decision: max D < threshLow -> 'none' (nothing flagged). Otherwise 'correct';
% frames strictly between anchors k-1 and k with a jump (J(k) > jumpThresh, or the parameter rule)
% are in motion; frames with D > threshHigh are high; each is excluded or kept
% per jumpAction / highAction; a repetition with more than repDropFrac of its sweep frames
% excluded is dropped whole.
%
% R: anchors, D (per frame), J (per anchor), metric, metric_mm, worstFrame, decision, applied,
%    flags (jump/high/rep, nFrames x 1), use, excluded lists, matInterp, parInterp, settings, ...
    arguments
        opts.hdrFile (1,:) char
        opts.baseFile (1,:) char
        opts.maskFile (1,:) char
        opts.anchorMatFile (1,:) char
        opts.anchorParFile (1,:) char
        opts.anchors double = []
        opts.baseFrame (1,1) double {mustBeInteger, mustBeNonnegative} = 0
        opts.anchorMaxDTE (1,1) double {mustBeNonnegative} = 8
        opts.threshLow (1,1) double {mustBeNonnegative} = 0.3
        opts.jumpThresh (1,1) double {mustBeNonnegative} = 0.5
        opts.jumpAction (1,:) char {mustBeMember(opts.jumpAction, {'correct','exclude'})} = 'exclude'
        opts.jumpRule (1,:) char {mustBeMember(opts.jumpRule, {'displacement','parameters'})} = 'displacement'
        opts.jumpTransMM (1,1) double {mustBeNonnegative} = 2
        opts.jumpRotRad (1,1) double {mustBeNonnegative} = 0.04
        opts.threshHigh (1,1) double {mustBeNonnegative} = 1.0
        opts.highAction (1,:) char {mustBeMember(opts.highAction, {'correct','exclude'})} = 'exclude'
        opts.repDropFrac (1,1) double {mustBeNonnegative} = 0.5
        opts.applyInterp (1,:) char = 'wsinc5'
        opts.volregOpts (1,:) char = ''
        opts.maskLabel (1,:) char = ''
        opts.sigA (1,:) char = ''
        opts.sigB (1,:) char = ''
        opts.reason (1,:) char = ''
        opts.schema (1,1) double = 1
        opts.outMat (1,:) char = ''
        opts.outPar (1,:) char = ''
        opts.outUse (1,:) char = ''
        opts.outDecision (1,:) char = ''
    end

    % ---------- frames and anchors ----------
    [dTE, ~, ~, info] = readASEHeader(opts.hdrFile);
    nF = numel(dTE);
    sw = (1:info.nSweep*info.nReps)';                       % sweep frames (1-based)
    an = sw(dTE(sw) <= opts.anchorMaxDTE);                  % 1-based anchors
    assert(~isempty(an), 'No sweep frame has dTE <= %g ms.', opts.anchorMaxDTE);
    if ~isempty(opts.anchors)
        assert(isequal(an(:)-1, opts.anchors(:)), ...
            'Anchors registered (%s) differ from the header''s (%s).', mat2str(opts.anchors(:)'), mat2str(an(:)'-1));
    end
    Ma = readRows(opts.anchorMatFile, 12);
    Pa = readRows(opts.anchorParFile, 7);  Pa = Pa(:, 2:7);
    assert(size(Ma,1) == numel(an) && size(Pa,1) == numel(an), ...
        'Expected %d anchor rows in %s / %s, found %d / %d.', numel(an), opts.anchorMatFile, opts.anchorParFile, size(Ma,1), size(Pa,1));

    % ---------- brain mask: DICOM (RAI) coordinates and voxel sizes ----------
    ii = niftiinfo(opts.baseFile);  A = niftiAffine(ii.raw);
    mask = niftiread(opts.maskFile) > 0;
    assert(isequal(size(mask), ii.ImageSize(1:3)), 'Mask %s is not on the grid of %s.', opts.maskFile, opts.baseFile);
    assert(any(mask(:)), 'Mask %s is empty.', opts.maskFile);
    [i1, i2, i3] = ind2sub(size(mask), find(mask));
    ras = A * [[i1 i2 i3] - 1, ones(numel(i1),1)]';
    X = [diag([-1 -1 1]) * ras(1:3,:); ones(1, numel(i1))];        % 4 x nV, DICOM mm
    toVox = A(1:3,1:3) \ diag([-1 -1 1]);                          % DICOM displacement -> voxels
    vox = sqrt(sum(A(1:3,1:3).^2));

    % ---------- interpolation ----------
    Mi = interpRows(Ma, an, nF);  Pi = interpRows(Pa, an, nF);

    % ---------- displacement from the base frame (every frame) and jumps between anchors ----------
    D = zeros(nF,1);  Dmm = zeros(nF,1);
    for f = 1:nF
        T = reshape(Mi(f,:), 4, 3)';  d = T*X - X(1:3,:);
        D(f) = sqrt(max(sum((toVox*d).^2, 1)));  Dmm(f) = sqrt(max(sum(d.^2, 1)));
    end
    J = zeros(numel(an),1);
    for k = 2:numel(an)
        T = reshape(Ma(k,:) - Ma(k-1,:), 4, 3)';
        J(k) = sqrt(max(sum((toVox*(T*X)).^2, 1)));
    end
    % per-parameter changes between consecutive anchors (3dvolreg: roll pitch yaw in degrees, dS dL dP in mm)
    dT = zeros(numel(an),1);  dR = zeros(numel(an),1);
    for k = 2:numel(an)
        dP = abs(Pa(k,:) - Pa(k-1,:));
        dR(k) = max(dP(1:3)) * pi/180;  dT(k) = max(dP(4:6));
    end
    if strcmp(opts.jumpRule, 'parameters')
        jumpScore = max(dT / opts.jumpTransMM, dR / opts.jumpRotRad);   % > 1: a jump
        isJump = dT > opts.jumpTransMM | dR > opts.jumpRotRad;
    else
        jumpScore = J / opts.jumpThresh;
        isJump = J > opts.jumpThresh;
    end
    isJump(1) = false;
    [metric, wi] = max(D(an));  worst = an(wi);

    % ---------- decision and flags ----------
    flagJump = false(nF,1);  flagHigh = false(nF,1);  flagRep = false(nF,1);
    use = true(nF,1);  repDropped = [];
    if metric < opts.threshLow
        decision = 'none';
    else
        decision = 'correct';
        for k = 2:numel(an)
            if isJump(k), flagJump(an(k-1)+1 : an(k)-1) = true; end
        end
        flagHigh = D > opts.threshHigh;
        use = ~((flagJump & strcmp(opts.jumpAction,'exclude')) | (flagHigh & strcmp(opts.highAction,'exclude')));
        for r = 1:info.nReps
            fr = info.repInds(r,:);
            if nnz(~use(fr)) / numel(fr) > opts.repDropFrac
                repDropped(end+1) = r; %#ok<AGROW>
                flagRep(fr(use(fr))) = true;
                use(fr) = false;
            end
        end
    end
    applied = 'none';  if strcmp(decision, 'correct'), applied = opts.applyInterp; end

    s = rmfield(opts, {'hdrFile','baseFile','maskFile','anchorMatFile','anchorParFile','anchors', ...
                       'maskLabel','sigA','sigB','reason','schema','outMat','outPar','outUse','outDecision','volregOpts'});
    R = struct('decision', decision, 'applied', applied, 'metric', metric, 'metric_mm', max(Dmm), ...
        'worstFrame', worst-1, 'anchors', an-1, 'D', D, 'D_mm', Dmm, 'J', J, ...
        'jumpTrans_mm', dT, 'jumpRot_rad', dR, 'jumpScore', jumpScore, 'isJump', isJump, ...
        'flagJump', flagJump, 'flagHigh', flagHigh, 'flagRep', flagRep, 'use', use, ...
        'repDropped', repDropped, 'excluded', find(~use)-1, 'nFrames', nF, 'dTE', dTE, ...
        'zShimInds', info.zShimInds(:), 'nSweep', info.nSweep, 'nReps', info.nReps, ...
        'matInterp', Mi, 'parInterp', Pi, 'voxel_mm', vox, 'nMaskVoxels', nnz(mask), ...
        'maskFile', opts.maskFile, 'maskLabel', opts.maskLabel, 'baseFrame', opts.baseFrame, 'settings', s);

    % ---------- outputs ----------
    if ~isempty(opts.outMat)
        writeRows(opts.outMat, Mi, strtrim(repmat('%.9g ', 1, 12)), ['# per-frame echo-1 transforms (DICOM, base -> frame): anchors from ' ...
            '3dvolreg, others interpolated (aseMotionDecide.m)']);
    end
    if ~isempty(opts.outPar)
        writeRows(opts.outPar, [(0:nF-1)' Pi], ['%d' repmat(' %.6f', 1, 6)], ...
            '# frame roll pitch yaw dS dL dP: anchors from 3dvolreg, others interpolated (aseMotionDecide.m)');
    end
    if ~isempty(opts.outUse)
        writeRows(opts.outUse, double(use), '%d', '');
    end
    if ~isempty(opts.outDecision)
        J0 = struct('schema', opts.schema, 'created', char(datetime('now','Format','yyyyMMdd_HHmmss')), ...
            'motionMode', 'anchors', 'decision', decision, 'applied', applied, 'reason', opts.reason, ...
            'metric_vox', round(metric,4), 'metric_mm', round(max(Dmm),4), 'worstFrame', worst-1, ...
            'anchorFrames', an'-1, 'anchorDisplacement_vox', round(D(an)',4), 'anchorJump_vox', round(J',4), ...
            'anchorJumpTrans_mm', round(dT',4), 'anchorJumpRot_rad', round(dR',6), 'jumpAnchors', an(isJump)'-1, ...
            'frameDisplacement_vox', round(D',4), 'zShimFrames', info.zShimInds(:)'-1, ...
            'jumpFrames', find(flagJump)'-1, 'highFrames', find(flagHigh)'-1, ...
            'repetitionsDropped', repDropped, 'excludedFrames', find(~use)'-1, 'nExcluded', nnz(~use), ...
            'nFrames', nF, 'baseFrame', opts.baseFrame, 'brainMask', opts.maskLabel, 'nMaskVoxels', nnz(mask), 'voxel_mm', round(vox,6), ...
            'settings', struct('anchorMaxDTE_ms', opts.anchorMaxDTE, 'threshLow', opts.threshLow, ...
                'jumpRule', opts.jumpRule, 'jumpThresh', opts.jumpThresh, 'jumpTransMM', opts.jumpTransMM, ...
                'jumpRotRad', opts.jumpRotRad, 'jumpAction', opts.jumpAction, 'threshHigh', opts.threshHigh, ...
                'highAction', opts.highAction, 'repDropFrac', opts.repDropFrac, 'applyInterp', opts.applyInterp, ...
                'volregOpts', opts.volregOpts), ...
            'sigA', opts.sigA, 'sigB', opts.sigB);
        txt = jsonencode(J0, 'PrettyPrint', true);
        % jsonencode writes scalars for 1-element arrays and drops empty ones to []: keep lists as lists
        for f = {'anchorFrames','anchorDisplacement_vox','anchorJump_vox','anchorJumpTrans_mm','anchorJumpRot_rad','jumpAnchors', ...
                 'frameDisplacement_vox','zShimFrames','jumpFrames','highFrames', ...
                 'repetitionsDropped','excludedFrames'}
            v = J0.(f{1});
            if isscalar(v), txt = regexprep(txt, ['("' f{1} '":\s*)([-0-9.eE]+)'], '$1[$2]'); end
        end
        fid = fopen(opts.outDecision, 'w');  assert(fid > 0, 'Cannot write %s', opts.outDecision);
        fprintf(fid, '%s\n', txt);  fclose(fid);
    end
end

function M = readRows(f, nMin)
    t = regexprep(fileread(f), '#[^\n]*', '');
    L = strtrim(splitlines(t));  L = L(~cellfun(@isempty, L));
    M = zeros(numel(L), nMin);
    for k = 1:numel(L)
        v = sscanf(L{k}, '%f')';
        assert(numel(v) >= nMin, '%s: a row has %d values, expected at least %d.', f, numel(v), nMin);
        M(k,:) = v(1:nMin);
    end
end

function Mi = interpRows(Ma, an, nF)
    % linear in acquisition order between anchors; first anchor before, last anchor after
    f = (1:nF)';
    if isscalar(an), Mi = repmat(Ma, nF, 1); return, end
    Mi = interp1(an, Ma, f, 'linear');
    Mi(f < an(1), :) = repmat(Ma(1,:), nnz(f < an(1)), 1);
    Mi(f > an(end), :) = repmat(Ma(end,:), nnz(f > an(end)), 1);
end

function writeRows(f, M, fmt, header)
    fid = fopen(f, 'w');  assert(fid > 0, 'Cannot write %s', f);
    if ~isempty(header), fprintf(fid, '%s\n', header); end
    fprintf(fid, [fmt '\n'], M');
    fclose(fid);
end
