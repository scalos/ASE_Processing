function R = motionReport(sessDir, opts)
% motionReport  Per-subject motion figure (docs/motion-correction-plan.md).
%
%   motionReport(sessDir)                       sessDir = <subjID>/session_ase
%   motionReport(sessDir, 'showFullReg', true)  also show every frame registered (contrast-affected)
%   motionReport(sessDir, 'decision', R)        draw a decision just made by aseMotionDecide
%                                               (asePreProcess.sh stage 7 does this)
%
% The numbers always come from aseMotionDecide, so the figure shows exactly what the pipeline
% decided:
%   - with 'decision' given, that result is drawn;
%   - else, if the session has motionMode=anchors outputs (ase_motion_decision.json and the anchor
%     matrices), the decision is recomputed from them with the recorded settings (same result);
%   - else (e.g. a session processed with motionMode=echo1), the anchors are registered here
%     (3dvolreg, in opts.workDir) and decided with the settings in opts.
% showFullReg: also register every echo-1 frame (about 2 min) and draw it in grey, to show how much
% of the per-frame estimate is ASE contrast. The result is saved in the session
% (ase_e1_mc_full_mat.aff12.1D, ase_e1_mc_full.1D) and reused.
% After correction (decision 'correct'): the corrected anchor frames (ase_e1_proc) are registered to
% the base again and drawn in green: what motion is left at the anchors (close to zero by
% construction: it checks that the correction was applied, plus the resampling floor). With
% showFullReg, every corrected frame is registered too and drawn next to the grey points: both
% read some contrast as motion, so the gap between them is what the correction changed at every
% frame. Saved in the session (ase_e1_mc_after*.1D) and reused while newer than ase_e1_proc.
%
% Panels: displacement from the base frame (thresholds; high frames marked), jumps between consecutive
% anchors (jump threshold; in-motion intervals shaded), frame use (one cell per frame), the six
% motion parameters, the displacement map at the largest-motion frame, and the decision.
% Needs AFNI only when it has to register (no session outputs, or showFullReg without saved files).
    arguments
        sessDir (1,:) char
        opts.decision struct = struct([])
        opts.outFile (1,:) char = ''
        opts.showFullReg (1,1) logical = false
        opts.workDir (1,:) char = ''
        % settings used only when the session has no motionMode=anchors outputs
        opts.anchorMaxDTE (1,1) double = 8
        opts.threshLow (1,1) double = 0.3
        opts.jumpThresh (1,1) double = 0.5
        opts.jumpAction (1,:) char = 'exclude'
        opts.jumpRule (1,:) char = 'displacement'
        opts.jumpTransMM (1,1) double = 2
        opts.jumpRotRad (1,1) double = 0.04
        opts.threshHigh (1,1) double = 1.0
        opts.highAction (1,:) char = 'exclude'
        opts.repDropFrac (1,1) double = 0.5
        % file names, session-relative (empty: from the settings)
        opts.hdrFileName (1,:) char = ''
        opts.baseName (1,:) char = ''
        opts.rawNii (1,:) char = ''
        opts.dicomHdrName (1,:) char = ''
        opts.volregOpts (1,:) char = '-Fourier -twopass -twodup'
        opts.decisionName (1,:) char = ''
        opts.anchorMatName (1,:) char = ''
        opts.anchorParName (1,:) char = ''
        opts.maskName (1,:) char = ''
        opts.fullMatName (1,:) char = ''
        opts.fullParName (1,:) char = ''
        opts.procName (1,:) char = ''
        opts.afterMatName (1,:) char = ''
        opts.afterParName (1,:) char = ''
        opts.afterFullMatName (1,:) char = ''
        opts.afterFullParName (1,:) char = ''
    end
    % names not given: from the settings (hemoSessionName)
    if isempty(opts.hdrFileName), opts.hdrFileName = hemoSessionName('hdrFileName'); end
    if isempty(opts.baseName), opts.baseName = hemoSessionName('baseName'); end
    if isempty(opts.rawNii), opts.rawNii = hemoSessionName('rawNii'); end
    if isempty(opts.dicomHdrName), opts.dicomHdrName = hemoSessionName('pattern_dicomHdr'); end
    if isempty(opts.decisionName), opts.decisionName = hemoSessionName('motionDecisionName'); end
    if isempty(opts.anchorMatName), opts.anchorMatName = hemoSessionName('motionAnchorMatName'); end
    if isempty(opts.anchorParName), opts.anchorParName = hemoSessionName('motionAnchorParName'); end
    if isempty(opts.maskName), opts.maskName = hemoSessionName('brainMaskName'); end
    if isempty(opts.fullMatName), opts.fullMatName = hemoSessionName('motionFullMatName'); end
    if isempty(opts.fullParName), opts.fullParName = hemoSessionName('motionFullParName'); end
    if isempty(opts.afterMatName), opts.afterMatName = hemoSessionName('motionAfterMatName'); end
    if isempty(opts.afterParName), opts.afterParName = hemoSessionName('motionAfterParName'); end
    if isempty(opts.afterFullMatName), opts.afterFullMatName = hemoSessionName('motionAfterFullMatName'); end
    if isempty(opts.afterFullParName), opts.afterFullParName = hemoSessionName('motionAfterFullParName'); end
    if isempty(opts.procName), opts.procName = strrep(hemoSessionName('aseProcName'), '%ECHO%', '1'); end
    F = @(f) fullfile(sessDir, f);
    h = jsondecode(fileread(F(opts.hdrFileName)));
    subj = '';  if isfield(h, 'subject'), subj = h.subject; end
    if isempty(opts.outFile), opts.outFile = F(hemoSessionName('motionReportName')); end
    if isempty(opts.workDir), opts.workDir = fullfile(tempdir, ['motionReport_' subj]); end
    e = h.echos;  if iscell(e), e = e{1}; else, e = e(1); end
    raw = F(strrep(opts.rawNii, '%SERIES%', e.series));
    TR = NaN;
    js = F(strrep(opts.dicomHdrName, '%SERIES%', e.series));
    if isfile(js), d = jsondecode(fileread(js)); if isfield(d, 'RepetitionTime'), TR = d.RepetitionTime; end, end

    % ---------- the decision ----------
    if ~isempty(opts.decision)
        R = opts.decision;
    else
        R = decideHere(sessDir, opts);
    end

    % ---------- optional: every frame registered (for the grey comparison) ----------
    full = struct('D', [], 'P', []);
    if opts.showFullReg
        fm = F(opts.fullMatName);  fp = F(opts.fullParName);
        if ~isfile(fm) || ~isfile(fp)
            fprintf('[%s] registering every echo-1 frame for the report (%s)\n', subj, opts.fullMatName);
            afni('3dvolreg %s -base %s -dfile %s -1Dmatrix_save %s -prefix NULL %s', opts.volregOpts, ...
                q(F(opts.baseName)), q(fp), q(fm), q(raw));
        end
        Mf = readRows(fm, 12);  Pf = readRows(fp, 7);
        assert(size(Mf,1) == R.nFrames, '%s has %d rows, expected %d.', fm, size(Mf,1), R.nFrames);
        full.D = dispPerFrame(Mf, R.maskFile, F(opts.baseName));
        full.P = Pf(:, 2:7);
    end

    % ---------- after correction: corrected frames registered to the base again ----------
    after = struct('Da', [], 'Df', []);
    proc = F(opts.procName);
    if strcmp(R.decision, 'correct') && isfile(proc)
        after.Da = afterReg(F(opts.afterMatName), F(opts.afterParName), proc, R.anchors, opts.volregOpts, ...
            F(opts.baseName), R.maskFile, subj, 'anchor');
        if opts.showFullReg
            after.Df = afterReg(F(opts.afterFullMatName), F(opts.afterFullParName), proc, [], opts.volregOpts, ...
                F(opts.baseName), R.maskFile, subj, 'every');
            assert(numel(after.Df) == R.nFrames, '%s: %d rows, expected %d.', opts.afterFullMatName, numel(after.Df), R.nFrames);
        end
    end

    % ---------- displacement map at the worst frame ----------
    base = double(niftiread(F(opts.baseName)));  ii = niftiinfo(F(opts.baseName));  A = niftiAffine(ii.raw);
    mask = niftiread(R.maskFile) > 0;
    [~, dv] = dispPerFrame(R.matInterp(R.worstFrame+1,:), R.maskFile, F(opts.baseName));
    dMap = nan(size(mask));  dMap(mask) = dv;

    drawFigure(R, full, after, dMap, base, mask, A, TR, subj, opts.outFile);
end

%% ===================== the decision when none was passed in =====================
function R = decideHere(sessDir, opts)
    F = @(f) fullfile(sessDir, f);
    W = opts.workDir;  if ~isfolder(W), mkdir(W); end
    dec = F(opts.decisionName);
    haveAnchors = isfile(dec) && isfile(F(opts.anchorMatName)) && isfile(F(opts.anchorParName));
    if haveAnchors
        J = jsondecode(fileread(dec));  s = J.settings;
        cfg = {'anchorMaxDTE', s.anchorMaxDTE_ms, 'threshLow', s.threshLow, 'jumpThresh', s.jumpThresh, ...
               'jumpAction', s.jumpAction, 'threshHigh', s.threshHigh, 'highAction', s.highAction, ...
               'repDropFrac', s.repDropFrac, 'applyInterp', s.applyInterp};
        if isfield(s, 'jumpRule')                          % decision schema >= 2
            cfg = [cfg, {'jumpRule', s.jumpRule, 'jumpTransMM', s.jumpTransMM, 'jumpRotRad', s.jumpRotRad}];
        end
        am = F(opts.anchorMatName);  ap = F(opts.anchorParName);
        [mask, label] = pickMask(sessDir, opts, J.brainMask);
        bf = baseFrameOf(sessDir);  if isfield(J, 'baseFrame'), bf = J.baseFrame; end
    else
        cfg = {'anchorMaxDTE', opts.anchorMaxDTE, 'threshLow', opts.threshLow, 'jumpThresh', opts.jumpThresh, ...
               'jumpAction', opts.jumpAction, 'threshHigh', opts.threshHigh, 'highAction', opts.highAction, ...
               'repDropFrac', opts.repDropFrac, 'jumpRule', opts.jumpRule, 'jumpTransMM', opts.jumpTransMM, ...
               'jumpRotRad', opts.jumpRotRad};
        [dTE, ~, ~, info] = readASEHeader(F(opts.hdrFileName));
        sw = 1:info.nSweep*info.nReps;  an = sw(dTE(sw) <= opts.anchorMaxDTE) - 1;
        h = jsondecode(fileread(F(opts.hdrFileName)));  e = h.echos;  if iscell(e), e = e{1}; else, e = e(1); end
        am = fullfile(W, 'anchor_mat.aff12.1D');  ap = fullfile(W, 'anchor.1D');
        fprintf('No %s in %s: registering %d anchor frames in %s\n', opts.decisionName, sessDir, numel(an), W);
        afni('3dvolreg %s -base %s -dfile %s -1Dmatrix_save %s -prefix NULL "%s[%s]"', opts.volregOpts, ...
            q(F(opts.baseName)), q(ap), q(am), F(strrep(opts.rawNii, '%SERIES%', e.series)), strjoin(string(an), ','));
        [mask, label] = pickMask(sessDir, opts, '');
        bf = baseFrameOf(sessDir);
    end
    R = aseMotionDecide('hdrFile', F(opts.hdrFileName), 'baseFile', F(opts.baseName), 'maskFile', mask, ...
        'maskLabel', label, 'anchorMatFile', am, 'anchorParFile', ap, 'baseFrame', bf, cfg{:});
end

function b = baseFrameOf(sessDir)
    % the frame ase_base was made from, as asePreProcess.sh recorded it (before that: always frame 0)
    b = 0;  f = fullfile(sessDir, [regexprep(opts.baseName, '\.nii(\.gz)?$', '') '_settings.txt']);
    if isfile(f)
        t = regexp(fileread(f), 'frame=(\d+)', 'tokens', 'once');
        if ~isempty(t), b = str2double(t{1}); end
    end
end

function D = afterReg(matF, parF, proc, frames, volregOpts, baseF, maskFile, subj, what)
    % displacement left after correction: the corrected frames (all, or the 0-based list) registered
    % to the base again; reused while newer than the corrected images
    p = dir(proc);  m = dir(matF);
    if isempty(m) || m.datenum < p.datenum || ~isfile(parF)
        fprintf('[%s] registering %s corrected frame to the base for the report (%s)\n', subj, what, matF);
        src = q(proc);
        if ~isempty(frames), src = sprintf('"%s[%s]"', proc, strjoin(string(frames(:)'), ',')); end
        afni('3dvolreg %s -base %s -dfile %s -1Dmatrix_save %s -prefix NULL %s', volregOpts, ...
            q(baseF), q(parF), q(matF), src);
    end
    M = readRows(matF, 12);
    if ~isempty(frames), assert(size(M,1) == numel(frames), '%s: %d rows, expected %d anchors.', matF, size(M,1), numel(frames)); end
    D = dispPerFrame(M, maskFile, baseF);
end

function [mask, label] = pickMask(sessDir, opts, recorded)
    % the session's brain mask if present (and not recorded as an automask), else 3dAutomask of the base
    m = fullfile(sessDir, opts.maskName);
    if isfile(m) && ~startsWith(recorded, '3dAutomask')
        mask = m;  label = opts.maskName;
    else
        mask = fullfile(opts.workDir, 'automask.nii.gz');
        if ~isfile(mask), afni('3dAutomask -prefix %s %s', q(mask), q(fullfile(sessDir, opts.baseName))); end
        label = ['3dAutomask of ' opts.baseName];
    end
end

%% ===================== figure =====================
function drawFigure(R, full, after, dMap, base, mask, A, TR, subj, file)
    C.int = [42 120 214]/255;  C.full = [150 149 145]/255;  C.ink = [11 11 11]/255;  C.ink2 = [82 81 78]/255;
    C.shade = [0.95 0.95 0.94];  C.jump = [230 159 0]/255;  C.high = [214 69 65]/255;  C.rep = [0.45 0.45 0.45];
    C.after = [0 158 115]/255;  C.afterFull = [128 205 175]/255;
    nF = R.nFrames;  fr = (0:nF-1)';  an = R.anchors(:);  zs = R.zShimInds(:);  s = R.settings;
    hasFull = ~isempty(full.D);  hasAfter = ~isempty(after.Da);  hasAfterFull = ~isempty(after.Df);
    bf = 0;  if isfield(R, 'baseFrame'), bf = R.baseFrame; end
    f = figure('Visible','off','Color','w','Units','pixels','Position',[0 0 1700 1650]);
    f.Renderer = 'painters';        % same output with or without a display (software OpenGL clips markers/labels)
    rowPos = {[0.01 0.555 0.98 0.415], [0.01 0.30 0.98 0.24], [0.01 0.01 0.98 0.275]};
    xt = 0:10:nF-1;

    % ===== row 1: displacement, jumps, frame use =====
    % Fixed positions (figure units) and plain-text threshold labels in a right margin: on the
    % cluster (Linux, no display) yyaxis labels and automatic layout rendered clipped.
    L = 0.065;  W = 0.80;                              % plot area; threshold labels to its right
    pos = struct('D', [L 0.812 W 0.104], 'Dkey', [L 0.918 W 0.050], 'J', [L 0.714 W 0.076], 'flag', [L 0.672 W 0.030], ...
                 'act', [L 0.630 W 0.030], 'leg', [L 0.552 W 0.034]);
    inMotion = intervals(R.flagJump);                 % [first last] frame runs (0-based)

    % --- displacement from the base frame ---
    ax = axes(f, 'Position', pos.D);  hold(ax, 'on');
    yTop = max([R.D; s.threshHigh*1.15; full.D; after.Da; after.Df]);  yl = [0 1.08*yTop];
    zband(ax, zs, yl, C);  runBands(ax, inMotion, yl, C.jump);
    for t = [s.threshLow s.threshHigh]
        plot(ax, [-1 nF], [t t], '--', 'Color', C.ink2, 'LineWidth', 0.75, 'HandleVisibility', 'off');
    end
    if hasFull
        plot(ax, fr, full.D, 'o', 'Color', C.full, 'MarkerSize', 4, 'LineWidth', 1, ...
            'DisplayName', 'every frame registered (contrast partly read as motion)');
    end
    if hasAfterFull
        plot(ax, fr, after.Df, '.', 'Color', C.afterFull, 'MarkerSize', 11, 'HandleVisibility', 'off');
    end
    plot(ax, fr, R.D, '-', 'Color', C.int, 'LineWidth', 2, ...
        'DisplayName', sprintf('anchors (dTE \\leq %g ms) + interpolation', s.anchorMaxDTE));
    plot(ax, fr(an+1), R.D(an+1), 'o', 'MarkerFaceColor', C.int, 'MarkerEdgeColor', 'w', ...
        'MarkerSize', 8, 'LineWidth', 1.5, 'DisplayName', 'anchor frames');
    if any(R.flagHigh)
        plot(ax, fr(R.flagHigh), R.D(R.flagHigh), 'o', 'MarkerEdgeColor', C.high, 'MarkerSize', 9, ...
            'LineWidth', 1.5, 'DisplayName', sprintf('high motion (> %.2g voxels from the base)', s.threshHigh));
    end
    if hasAfter
        plot(ax, fr(an+1), after.Da, '-s', 'Color', C.after, 'MarkerFaceColor', C.after, 'MarkerEdgeColor', 'w', ...
            'MarkerSize', 7, 'LineWidth', 1.5, 'HandleVisibility', 'off');
    end
    plot(ax, [bf bf], yl, ':', 'Color', C.ink2, 'LineWidth', 1, 'HandleVisibility', 'off');
    text(ax, bf + 0.6, yl(2), 'base', 'Color', C.ink2, 'FontSize', 9, 'HorizontalAlignment', 'left', ...
        'VerticalAlignment', 'top');
    xlim(ax, [-1 nF]);  ylim(ax, yl);  ylabel(ax, {'displacement from the', sprintf('base, frame %d (voxels)', bf)});  styleAx(ax, C);
    xticks(ax, xt);  ax.XTickLabel = [];
    % title and key above the plot, drawn by hand (MATLAB legends did not render on the cluster)
    kax = axes(f, 'Position', pos.Dkey);
    keys = {};                                         % row 1: the estimate; row 2: after correction
    if hasFull
        keys{end+1} = {'line', {'o', 'Color', C.full, 'MarkerSize', 4, 'LineWidth', 1}, false, ...
            'every frame registered (contrast partly read as motion)'};
    end
    keys{end+1} = {'line', {'-', 'Color', C.int, 'LineWidth', 2}, true, ...
        sprintf('anchors (dTE \\leq %g ms) + interpolation', s.anchorMaxDTE)};
    keys{end+1} = {'line', {'o', 'MarkerFaceColor', C.int, 'MarkerEdgeColor', 'w', 'MarkerSize', 8, 'LineWidth', 1.5}, ...
        false, 'anchor frames'};
    if any(R.flagHigh)
        keys{end+1} = {'line', {'o', 'Color', C.high, 'MarkerSize', 9, 'LineWidth', 1.5}, false, ...
            sprintf('high motion (> %.2g voxels from the base)', s.threshHigh)};
    end
    if hasAfter
        k2 = {};
        k2{end+1} = {'line', {'-s', 'Color', C.after, 'MarkerFaceColor', C.after, 'MarkerEdgeColor', 'w', ...
            'MarkerSize', 7, 'LineWidth', 1.5}, true, 'after correction: corrected anchors registered to the base again'};
        if hasAfterFull
            k2{end+1} = {'line', {'.', 'Color', C.afterFull, 'MarkerSize', 13}, false, ...
                'after correction: every corrected frame registered'};
        end
        keyGrid(kax, 0.5, keys, 10, C);
        keyGrid(kax, 0.14, k2, 10, C);
    else
        keyGrid(kax, 0.5, keys, 10, C);
        if strcmp(R.decision, 'none'), why = 'no correction applied (decision: none), so nothing to compare after it';
        else, why = 'after correction: not shown (no corrected images found)'; end
        text(kax, 0.5, 0.14, why, 'HorizontalAlignment', 'center', 'VerticalAlignment', 'middle', ...
            'FontSize', 10, 'Color', C.ink2);
    end
    text(kax, 0.5, 0.88, 'Largest displacement of any brain voxel (shaded grey: z-shim block; amber: in motion)', ...
        'HorizontalAlignment', 'center', 'VerticalAlignment', 'middle', 'FontSize', 11, 'Color', C.ink);
    threshLabels(ax, nF, [s.threshLow s.threshHigh], ...
        {sprintf('no correction below %.2g', s.threshLow), sprintf('high above %.2g (%s)', s.threshHigh, s.highAction)}, C);

    % --- jumps between consecutive anchors ---
    ax = axes(f, 'Position', pos.J);  hold(ax, 'on');
    % displacement rule: J (voxels) against jumpThresh; parameters rule (An's lab): the larger of
    % translation / jumpTransMM and rotation / jumpRotRad against 1
    byPar = strcmp(s.jumpRule, 'parameters');
    if byPar, jv = R.jumpScore;  jt = 1;  else, jv = R.J;  jt = s.jumpThresh; end
    yl = [0 1.15*max([jv; jt])];
    zband(ax, zs, yl, C);  runBands(ax, inMotion, yl, C.jump);
    for k = 2:numel(an)
        c = C.int;  if R.isJump(k), c = C.jump; end
        x0 = an(k-1) + 0.6;  x1 = an(k) - 0.6;
        patch(ax, [x0 x1 x1 x0], [0 0 jv(k) jv(k)], c, 'EdgeColor', 'none', 'HandleVisibility', 'off');
        if byPar && R.isJump(k)                            % which limit was exceeded
            lim = 'rot';  if R.jumpTrans_mm(k)/s.jumpTransMM >= R.jumpRot_rad(k)/s.jumpRotRad, lim = 'trans'; end
            text(ax, (x0+x1)/2, jv(k), lim, 'HorizontalAlignment', 'center', 'VerticalAlignment', 'bottom', ...
                'FontSize', 8, 'Color', C.ink2);
        end
    end
    plot(ax, [-1 nF], jt*[1 1], '--', 'Color', C.ink2, 'LineWidth', 0.75, 'HandleVisibility', 'off');
    xlim(ax, [-1 nF]);  ylim(ax, yl);  styleAx(ax, C);
    if byPar
        ylabel(ax, {'jump / limit', sprintf('(%.3g mm, %.3g rad)', s.jumpTransMM, s.jumpRotRad)});
        ttl = 'Largest parameter change between consecutive anchors, as a fraction of its limit';
        tl = sprintf('in motion above 1 (%s)', s.jumpAction);
    else
        ylabel(ax, {'jump between', 'anchors (voxels)'});
        ttl = 'Displacement between consecutive anchors';
        tl = sprintf('in motion above %.2g (%s)', s.jumpThresh, s.jumpAction);
    end
    xticks(ax, xt);  ax.XTickLabel = [];
    note = '';  if strcmp(R.decision, 'none'), note = ' (applied only when the run is corrected)'; end
    title(ax, [ttl note], 'FontWeight', 'normal', 'Color', C.ink, 'FontSize', 10);
    threshLabels(ax, nF, jt, {tl}, C);

    % --- flag (possible issue with the frame) and action (what was done with it) ---
    % flags: in motion (jump between its anchors) and/or high (displacement from the base)
    flagCat = 1 + R.flagJump + 2*R.flagHigh;                      % 1 none, 2 in motion, 3 high, 4 both
    flagCols = {[0.95 0.95 0.94], C.jump, C.high, [140 40 36]/255};
    flagNames = {'flag: none', 'flag: in motion', 'flag: high motion', 'flag: in motion and high'};
    % action: no correction (decision 'none'), corrected, excluded, excluded with its repetition
    if strcmp(R.decision, 'none'), actCat = ones(nF,1); else, actCat = 2*ones(nF,1); end
    actCat(~R.use) = 3;  actCat(R.flagRep) = 4;
    actCols = {[0.85 0.85 0.84], C.int, [0.18 0.18 0.18], [0.55 0.55 0.55]};
    actNames = {'action: not corrected', 'action: corrected', 'action: excluded', 'action: excluded (repetition dropped)'};
    strips = {flagCat, flagCols, 'flag', pos.flag; actCat, actCols, 'action', pos.act};
    for r = 1:2
        ax = axes(f, 'Position', strips{r,4});  hold(ax, 'on');
        cats = strips{r,1};  cols = strips{r,2};
        for k = 1:nF
            patch(ax, k-1 + [-0.45 0.45 0.45 -0.45], [0 0 1 1], cols{cats(k)}, 'EdgeColor', 'none', 'HandleVisibility', 'off');
        end
        xlim(ax, [-1 nF]);  ylim(ax, [0 1]);  styleAx(ax, C);  ax.YTick = [];  ax.YGrid = 'off';
        % row name as plain text left of the strip (a horizontal ylabel was dropped on the cluster)
        text(ax, -0.01, 0.5, strips{r,3}, 'Units', 'normalized', 'HorizontalAlignment', 'right', ...
            'VerticalAlignment', 'middle', 'FontSize', 11, 'Color', C.ink, 'Clipping', 'off');
        xticks(ax, xt);
        if r == 1, ax.XTickLabel = []; end
    end
    if isnan(TR)
        xlabel(ax, 'acquired frame');
    else
        xticklabels(ax, arrayfun(@(x) sprintf('%d\\newline\\color[rgb]{0.5,0.5,0.5}%.0f s', x, x*TR), xt, 'UniformOutput', false));
        set(ax, 'TickLabelInterpreter', 'tex');
        xlabel(ax, sprintf('acquired frame  /  \\color[rgb]{0.5,0.5,0.5}acquisition time (s, TR %.1f s)', TR));
    end
    % one key for both strips (flags on the first row, actions on the second), drawn by hand
    lax = axes(f, 'Position', pos.leg);
    keys = cell(2, 4);
    for k = 1:4
        keys{1,k} = {'patch', flagCols{k}, false, flagNames{k}};
        keys{2,k} = {'patch', actCols{k}, false, actNames{k}};
    end
    keyGrid(lax, [0.75 0.25], keys, 9.5, C);

    % ===== row 2: six parameters (rotations share one y range, translations another) =====
    t2 = tiledlayout(f, 1, 6, 'TileSpacing', 'compact', 'Padding', 'tight', 'OuterPosition', rowPos{2});
    pn = {'roll (°)','pitch (°)','yaw (°)','dS (mm)','dL (mm)','dP (mm)'};
    sw = setdiff((1:nF)', zs);
    grp = {1:3, 4:6};  ylG = zeros(2,2);
    for g = 1:2
        v = reshape(R.parInterp(:,grp{g}),[],1);
        if hasFull, v = [v; reshape(full.P(sw,grp{g}),[],1)]; end      %#ok<AGROW> z-shim clipped (arrows)
        pad = 0.08*max(range(v), 0.05);  ylG(g,:) = [min(v)-pad max(v)+pad];
    end
    for p = 1:6
        yl = ylG(1 + (p > 3), :);
        ax = nexttile(t2);  hold(ax, 'on');
        zband(ax, zs, yl, C);
        if hasFull
            plot(ax, fr, full.P(:,p), '.', 'Color', C.full, 'MarkerSize', 8);
            hi = zs(full.P(zs,p) > yl(2));  lo = zs(full.P(zs,p) < yl(1));
            plot(ax, fr(hi), repmat(yl(2), size(hi)), '^', 'Color', C.full, 'MarkerSize', 4, 'MarkerFaceColor', C.full);
            plot(ax, fr(lo), repmat(yl(1), size(lo)), 'v', 'Color', C.full, 'MarkerSize', 4, 'MarkerFaceColor', C.full);
        end
        plot(ax, fr, R.parInterp(:,p), '-', 'Color', C.int, 'LineWidth', 2);
        plot(ax, fr(an+1), R.parInterp(an+1,p), 'o', 'MarkerFaceColor', C.int, 'MarkerEdgeColor', 'w', 'MarkerSize', 6);
        xlim(ax, [-1 nF]);  ylim(ax, yl);  title(ax, pn{p}, 'FontWeight', 'normal', 'Color', C.ink);
        xlabel(ax, 'frame');  styleAx(ax, C);
    end

    % ===== row 3: displacement map (three planes) and the decision =====
    tB = tiledlayout(f, 1, 6, 'TileSpacing', 'compact', 'Padding', 'tight', 'OuterPosition', rowPos{3});
    t3 = tiledlayout(tB, 1, 3, 'TileSpacing', 'compact', 'Padding', 'tight');
    t3.Layout.Tile = 1;  t3.Layout.TileSpan = [1 4];
    cmapD = interp1(linspace(0,1,6), [40 11 84; 101 21 110; 159 42 99; 212 72 66; 245 125 21; 250 193 39]/255, ...
        linspace(0,1,256));
    cmax = max(dMap(:), [], 'omitnan');
    [P, side] = threePlanes(dMap, base, mask, A);
    pnames = {'axial', 'coronal', 'sagittal'};
    gMax = prctile(base(mask), 99);
    for k = 1:3
        ax = nexttile(t3);  pl = P(k);
        g = min(max(pl.base / gMax, 0), 1);
        rgb = repmat(g, 1, 1, 3) * 0.9;
        idx = max(1, min(256, round(pl.d / cmax * 255) + 1));
        cm = reshape(cmapD(idx(:), :), [size(idx) 3]);
        m = repmat(pl.mask, 1, 1, 3);  rgb(m) = cm(m);
        image(ax, 'XData', pl.x, 'YData', pl.y, 'CData', rgb);  hold(ax, 'on');
        set(ax, 'XLim', pl.cen(1) + [-1 1]*side/2, 'YLim', pl.cen(2) + [-1 1]*side/2, 'YDir', 'reverse', ...
            'Color', 'k', 'XTick', [], 'YTick', [], 'XColor', 'none', 'YColor', 'none', 'DataAspectRatio', [1 1 1]);
        xline(ax, pl.cx, '-', 'Color', [0.75 0.75 0.75], 'LineWidth', 0.75);
        yline(ax, pl.cy, '-', 'Color', [0.75 0.75 0.75], 'LineWidth', 0.75);
        text(ax, 0.03, 0.04, pl.lab{1}, 'Units', 'normalized', 'Color', 'w', 'FontSize', 11, 'VerticalAlignment', 'bottom');
        text(ax, 0.97, 0.04, pl.lab{2}, 'Units', 'normalized', 'Color', 'w', 'FontSize', 11, ...
            'VerticalAlignment', 'bottom', 'HorizontalAlignment', 'right');
        text(ax, 0.03, 0.96, pnames{k}, 'Units', 'normalized', 'Color', 'w', 'FontSize', 10, 'VerticalAlignment', 'top');
    end
    colormap(ax, cmapD);  clim(ax, [0 cmax]);
    cb = colorbar(ax, 'eastoutside');  cb.Label.String = 'displacement (voxels)';  cb.Color = C.ink2;
    title(t3, sprintf('Displacement at the largest-motion frame (%d, dTE %g ms)', R.worstFrame, R.dTE(R.worstFrame+1)), ...
        'FontSize', 11, 'Color', C.ink);

    ax = nexttile(tB, 5, [1 2]);
    set(ax, 'Box', 'on', 'XTick', [], 'YTick', [], 'XColor', C.ink2, 'YColor', C.ink2, 'LineWidth', 1, ...
        'XLim', [0 1], 'YLim', [0 1]);
    nJ = nnz(R.flagJump);  nH = nnz(R.flagHigh);  nEx = nnz(~R.use);
    if strcmp(R.decision, 'none')
        head = 'NO CORRECTION';  sub = 'Motion is below the lower threshold; all frames used.';
    elseif nEx == 0
        head = 'CORRECT';  sub = 'Anchor-interpolated transforms applied to both echoes.';
    else
        head = 'CORRECT, FRAMES EXCLUDED';  sub = sprintf('Transforms applied; %d of %d frames excluded.', nEx, nF);
    end
    gap = max(diff(an));  if isempty(gap), gap = NaN; end
    grey = '\color[rgb]{0.32,0.32,0.31}';
    rep = 'none';  if ~isempty(R.repDropped), rep = strjoin(string(R.repDropped), ', '); end
    if strcmp(s.jumpRule, 'parameters')
        jumpLine = sprintf('In motion:  > %.3g mm or %.3g rad  \\rightarrow  %s  (%d frames)', ...
            s.jumpTransMM, s.jumpRotRad, s.jumpAction, nJ);
    else
        jumpLine = sprintf('In motion:  jump > %.2g voxels  \\rightarrow  %s  (%d frames)', s.jumpThresh, s.jumpAction, nJ);
    end
    L = {sprintf('\\bf%s\\rm', head), sub, '', ...
        sprintf('Max displacement:  \\bf%.2f voxels\\rm  (frame %d);  %.2f mm', R.metric, R.worstFrame, R.metric_mm), ...
        sprintf('Voxel:  %.2f \\times %.2f \\times %.2f mm', R.voxel_mm), '', ...
        sprintf('No correction below:  %.2g voxels', s.threshLow), ...
        jumpLine, ...
        sprintf('High motion:  > %.2g voxels  \\rightarrow  %s  (%d frames)', s.threshHigh, s.highAction, nH), ...
        sprintf('Repetition dropped (> %.0f%% of it excluded):  %s', 100*s.repDropFrac, rep), '', ...
        sprintf('Anchors:  dTE \\leq %g ms,  %d frames,  largest gap %d frames%s', s.anchorMaxDTE, numel(an), gap, tsec(gap, TR)), ...
        sprintf('Brain mask:  %s', strrep(R.maskLabel, '_', '\_'))};
    if hasFull
        L{end+1} = sprintf('%sEvery frame registered (comparison only, not used): largest %.2f vox', grey, max(full.D(sw)));
        L{end+1} = sprintf('%s    over sweep frames %d-%d, %.2f vox over z-shim frames %d-%d', grey, ...
            sw(1)-1, sw(end)-1, max(full.D(zs)), zs(1)-1, zs(end)-1);
    end
    text(ax, 0.04, 0.95, L, 'Units', 'normalized', 'VerticalAlignment', 'top', 'FontSize', 10.5, 'Color', C.ink, ...
        'Interpreter', 'tex');

    annotation(f, 'textbox', [0 0.972 1 0.026], 'String', sprintf('Motion: %s', subj), ...
        'Interpreter', 'none', 'EdgeColor', 'none', 'HorizontalAlignment', 'center', ...
        'VerticalAlignment', 'middle', 'FontSize', 15, 'Color', C.ink);
    exportgraphics(f, file, 'Resolution', 200);  close(f);
    fprintf('wrote %s\n', file);
end

function runs = intervals(flag)
    % [first last] (0-based) of each run of true values
    d = diff([0; flag(:); 0]);  runs = [find(d == 1) find(d == -1) - 1] - 1;
end

function runBands(ax, runs, yl, c)
    for k = 1:size(runs,1)
        patch(ax, [runs(k,1)-0.5 runs(k,2)+0.5 runs(k,2)+0.5 runs(k,1)-0.5], [yl(1) yl(1) yl(2) yl(2)], ...
            0.82 + 0.18*c, 'EdgeColor', 'none', 'HandleVisibility', 'off');   % 18% tint, opaque (painters)
    end
end

function s = tsec(n, TR)
    if isnan(TR) || isnan(n), s = ''; else, s = sprintf(' (%.0f s)', n*TR); end
end

function zband(ax, zs, yl, C)
    patch(ax, [zs(1)-1.5 zs(end)-0.5 zs(end)-0.5 zs(1)-1.5], [yl(1) yl(1) yl(2) yl(2)], C.shade, ...
        'EdgeColor', 'none', 'HandleVisibility', 'off');
end

function keyGrid(ax, ys, items, fs, C)
    % Hand-drawn key: items is a rows x columns cell, one row per entry of ys (axes units 0-1);
    % each item {'patch', color, ~, label} or {'line', plot args, isLine, label}; empty = none.
    % Column widths come from the label lengths (not measured text extents, which were wrong on
    % the cluster), sized for the widest font seen (Linux); the whole key is centred.
    set(ax, 'XLim', [0 1], 'YLim', [0 1], 'Color', 'none', 'XColor', 'none', 'YColor', 'none', ...
        'XTick', [], 'YTick', []);
    hold(ax, 'on');
    if isvector(items) && numel(ys) == 1, items = reshape(items, 1, []); end
    [nr, nc] = size(items);  wS = 0.016;  gap = 0.005;  sep = 0.022;  h = 0.28 / nr;
    axPx = ax.Position(3) * ax.Parent.Position(3);              % axes width in figure pixels
    charW = 0.75 * fs / axPx;                                     % generous average character width
    nch = zeros(nr, nc);
    for r = 1:nr
        for c = 1:nc
            if ~isempty(items{r,c}), nch(r,c) = numel(regexprep(items{r,c}{4}, '\\[a-z]+', 'x')); end
        end
    end
    colW = wS + gap + charW * max(nch, [], 1);
    x = max(0, (1 - sum(colW) - sep*(nc - 1)) / 2);
    for c = 1:nc
        for r = 1:nr
            it = items{r,c};
            if isempty(it), continue; end
            if strcmp(it{1}, 'patch')
                patch(ax, x + [0 wS wS 0], ys(r) + h*[-1 -1 1 1], it{2}, 'EdgeColor', 'none');
            elseif it{3}
                plot(ax, x + [0 wS], ys(r)*[1 1], it{2}{:});
            else
                plot(ax, x + wS/2, ys(r), it{2}{:});
            end
            text(ax, x + wS + gap, ys(r), it{4}, 'FontSize', fs, 'Color', C.ink, ...
                'VerticalAlignment', 'middle', 'Interpreter', 'tex', 'Clipping', 'off');
        end
        x = x + colW(c) + sep;
    end
end

function threshLabels(ax, nF, y, str, C)
    % threshold names just right of the plot (text, not a second y axis)
    for k = 1:numel(y)
        text(ax, nF + 0.008*(nF+1), y(k), str{k}, 'Color', C.ink2, 'FontSize', 10, ...
            'HorizontalAlignment', 'left', 'VerticalAlignment', 'middle', 'Clipping', 'off');
    end
end

function styleAx(ax, C)
    set(ax, 'Box', 'off', 'TickDir', 'out', 'XColor', C.ink2, 'YColor', C.ink2, 'FontSize', 10, ...
        'YGrid', 'on', 'GridColor', [0.85 0.85 0.85], 'GridAlpha', 1);
end

function [P, side] = threePlanes(dMap, base, mask, A)
    % axial, coronal and sagittal slices through the mask centroid, with mm coordinates (so the
    % 4.8 mm slices are drawn at the right aspect) and the crosshair position of the other planes
    [~, ax] = max(abs(A(1:3,1:3)), [], 2);
    vs = sqrt(sum(A(1:3,1:3).^2));  vs = vs([ax(2) ax(1) ax(3)]);   % display dims (A->P, R->L, I->S)
    [dMap, base, mask] = deal(toDisplay(dMap, A), toDisplay(base, A), toDisplay(mask, A));
    dMap(~mask) = 0;
    [r, c, s] = ind2sub(size(mask), find(mask));  ctr = round(mean([r c s]));
    n = size(mask);  sI = n(3):-1:1;                                  % superior at the top
    yS = @(k) (n(3) - k + 1) * vs(3);                                 % display y (mm) of slice k
    sl = {@(V) V(:, :, ctr(3)), ...                                   % axial: A at top, R on left
          @(V) squeeze(V(ctr(1), :, sI))', ...                        % coronal: S at top, R on left
          @(V) squeeze(V(:, ctr(2), sI))'};                           % sagittal: S at top, A on left
    xs = {[1 n(2)]*vs(2), [1 n(2)]*vs(2), [1 n(1)]*vs(1)};
    ys = {[1 n(1)]*vs(1), [1 n(3)]*vs(3), [1 n(3)]*vs(3)};
    cx = [ctr(2)*vs(2), ctr(2)*vs(2), ctr(1)*vs(1)];                  % sagittal / sagittal / coronal cut
    cy = [ctr(1)*vs(1), yS(ctr(3)), yS(ctr(3))];                      % coronal / axial / axial cut
    lab = {{'R','L'}, {'R','L'}, {'A','P'}};
    ext = [range(r)*vs(1), range(c)*vs(2), range(s)*vs(3)];  side = 1.2 * max(ext);
    cen = {[mean(c)*vs(2), mean(r)*vs(1)], [mean(c)*vs(2), yS(mean(s))], [mean(r)*vs(1), yS(mean(s))]};
    for k = 3:-1:1
        P(k) = struct('d', sl{k}(dMap), 'base', sl{k}(base), 'mask', logical(sl{k}(mask)), ...
            'x', xs{k}, 'y', ys{k}, 'cen', cen{k}, 'cx', cx(k), 'cy', cy(k), 'lab', {lab{k}});
    end
end

function V = toDisplay(V, A)
    % permute/flip so dims are (anterior->posterior, right->left, inferior->superior)
    [~, ax] = max(abs(A(1:3,1:3)), [], 2);    % world axis r -> voxel dim ax(r)
    V = permute(V, [ax(2) ax(1) ax(3)]);
    if A(2, ax(2)) > 0, V = flip(V, 1); end    % anterior at the top
    if A(1, ax(1)) > 0, V = flip(V, 2); end    % patient right on the left
    if A(3, ax(3)) < 0, V = flip(V, 3); end
end

%% ===================== transforms and files =====================
function [D, dv] = dispPerFrame(M, maskFile, baseFile)
    % voxel-normalised displacement, max over the mask, per matrix row (as aseMotionDecide);
    % dv = per-voxel values of the last row
    ii = niftiinfo(baseFile);  A = niftiAffine(ii.raw);
    mask = niftiread(maskFile) > 0;
    [i1, i2, i3] = ind2sub(size(mask), find(mask));
    ras = A * [[i1 i2 i3] - 1, ones(numel(i1),1)]';
    X = [diag([-1 -1 1]) * ras(1:3,:); ones(1, numel(i1))];
    toVox = A(1:3,1:3) \ diag([-1 -1 1]);
    D = zeros(size(M,1), 1);
    for k = 1:size(M,1)
        T = reshape(M(k,:), 4, 3)';  dv = sqrt(sum((toVox*(T*X - X(1:3,:))).^2, 1))';  D(k) = max(dv);
    end
end

function M = readRows(f, nMin)
    t = regexprep(fileread(f), '#[^\n]*', '');
    L = strtrim(splitlines(t));  L = L(~cellfun(@isempty, L));
    M = zeros(numel(L), nMin);
    for k = 1:numel(L)
        v = sscanf(L{k}, '%f')';  M(k,:) = v(1:nMin);
    end
end

function s = q(p), s = ['"' p '"']; end

function afni(fmt, varargin)
    cmd = sprintf(fmt, varargin{:});
    [st, out] = system(['export PATH="$HOME/abin:$PATH"; export AFNI_NIFTI_TYPE_WARN=NO; ' cmd]);
    if st ~= 0, error('AFNI command failed:\n%s\n%s', cmd, out); end
end
