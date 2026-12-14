function T = motionCohortReport(allSubjDir, opts)
% motionCohortReport  Motion across a cohort, from each subject's ase_motion_decision.json
% (asePreProcess.sh stage 7, motionMode=anchors). See docs/motion-correction-plan.md.
%
%   T = motionCohortReport(allSubjDir)               subjects from <allSubjDir>/datalist_ase
%   T = motionCohortReport(allSubjDir, 'subjects', {'id1','id2'}, 'outFile', 'motion_cohort.png')
%
% Writes <outFile> (default <allSubjDir>/motion_cohort.png) and a table with one row per subject
% (<outFile> with .csv; also returned):
%   - per subject, sorted by motion: the largest displacement from the base frame and the largest jump
%     between consecutive anchors, against the thresholds, coloured by the decision. With the
%     parameters jump rule (An's lab) jumps are still drawn in voxels, the voxel jump threshold is
%     not drawn, and subjects with a jump over the mm / rad limits are filled;
%   - per subject and frame: displacement from the base frame (heatmap), excluded frames marked;
%   - calibration curves: the share of subjects corrected for any motionThreshLow, and the share
%     of sweep frames flagged for any jump / high threshold, at the current settings marked;
%   - a summary (decisions, excluded frames, dropped repetitions, subjects without a decision
%     file, whether every subject was decided with the same settings).
% Thresholds drawn are the most common settings in the cohort (opts can override them).
    arguments
        allSubjDir (1,:) char
        opts.dataList (1,:) char = 'datalist_ase'
        opts.subjects cell = {}
        opts.aseSubjDir (1,:) char = 'session_ase'
        opts.decisionName (1,:) char = ''                  % session-relative; empty: from the settings
        opts.outFile (1,:) char = ''
        opts.threshLow double = []
        opts.jumpThresh double = []
        opts.threshHigh double = []
    end
    if isempty(opts.decisionName), opts.decisionName = aseSessionName('motionDecisionName'); end
    if isempty(opts.outFile), opts.outFile = fullfile(allSubjDir, 'motion_cohort.png'); end
    subj = opts.subjects;
    if isempty(subj)
        L = splitlines(fileread(fullfile(allSubjDir, opts.dataList)));
        L = strtrim(L(~startsWith(strtrim(L), '#') & strlength(strtrim(L)) > 0));
        subj = cellfun(@(l) strtok(l), L, 'UniformOutput', false);
    end
    subj = subj(:);

    % ---------- read the decisions ----------
    n = numel(subj);  have = false(n,1);  S = cell(n,1);
    for k = 1:n
        f = fullfile(allSubjDir, subj{k}, opts.aseSubjDir, opts.decisionName);
        if isfile(f), S{k} = jsondecode(fileread(f)); have(k) = true; end
    end
    missing = subj(~have);
    subj = subj(have);  S = S(have);  n = numel(subj);
    assert(n > 0, 'No %s found for any subject in %s.', opts.decisionName, allSubjDir);

    metric = cellfun(@(s) s.metric_vox, S);
    metricMM = nanIfMissing(S, 'metric_mm');
    maxJump = cellfun(@(s) max([s.anchorJump_vox(:); 0]), S);
    maxTrans = cellfun(@(s) maxField(s, 'anchorJumpTrans_mm'), S);    % NaN for decision schema 1
    maxRot = cellfun(@(s) maxField(s, 'anchorJumpRot_rad'), S);
    rule = cellfun(@(s) string(getSetting(s.settings, 'jumpRule', 'displacement')), S);
    nJumpAnch = cellfun(@(s) numel(getSetting(s, 'jumpAnchors', [])), S);
    decision = cellfun(@(s) s.decision, S, 'UniformOutput', false);
    nEx = cellfun(@(s) s.nExcluded, S);
    nF = cellfun(@(s) s.nFrames, S);
    repDrop = cellfun(@(s) strjoin(string(s.repetitionsDropped(:)'), ' '), S);
    worst = cellfun(@(s) s.worstFrame, S);
    mask = cellfun(@(s) string(s.brainMask), S);
    setKey = cellfun(@(s) string(sprintf('low %g, jump %s (%s), high %g (%s), drop %g, anchors dTE<=%g', ...
        s.settings.threshLow, jumpText(s.settings), s.settings.jumpAction, s.settings.threshHigh, ...
        s.settings.highAction, s.settings.repDropFrac, s.settings.anchorMaxDTE_ms)), S);
    [keys, ~, ki] = unique(setKey);  [~, common] = max(accumarray(ki, 1));
    s0 = S{find(ki == common, 1)}.settings;
    tLow = pick(opts.threshLow, s0.threshLow);  tJump = pick(opts.jumpThresh, s0.jumpThresh);
    tHigh = pick(opts.threshHigh, s0.threshHigh);

    cat = ones(n,1);                                       % 1 not corrected, 2 corrected, 3 + excluded
    cat(strcmp(decision, 'correct')) = 2;  cat(strcmp(decision, 'correct') & nEx > 0) = 3;
    T = table(string(subj), string(decision), metric, metricMM, maxJump, maxTrans, maxRot, rule, nJumpAnch, ...
        worst, nEx, nF, repDrop, mask, setKey, ...
        'VariableNames', {'subject','decision','maxDisplacement_vox','maxDisplacement_mm','maxJump_vox', ...
                          'maxJumpTrans_mm','maxJumpRot_rad','jumpRule','nJumpAnchors', ...
                          'worstFrame','nExcluded','nFrames','repetitionsDropped','brainMask','settings'});
    T = sortrows(T, 'maxDisplacement_vox', 'descend');
    writetable(T, regexprep(opts.outFile, '\.png$', '') + ".csv");

    % ---------- per-frame displacement matrix (sorted like T) ----------
    [~, ord] = sort(metric, 'descend');
    nFmax = max(nF);  Dm = nan(n, nFmax);  Ex = false(n, nFmax);  zsAll = [];  approx = false;
    for r = 1:n
        s = S{ord(r)};
        if isfield(s, 'frameDisplacement_vox')
            d = s.frameDisplacement_vox(:)';
        else                                               % older decision files: anchors only
            d = interp1(s.anchorFrames(:), s.anchorDisplacement_vox(:), 0:s.nFrames-1, 'linear', 'extrap');
            approx = true;
        end
        Dm(r, 1:numel(d)) = d;
        Ex(r, s.excludedFrames(:)' + 1) = true;
        if isfield(s, 'zShimFrames'), zsAll = union(zsAll, s.zShimFrames(:)'); end
    end

    drawCohort(T, cat(ord), Dm, Ex, zsAll, S(ord), tLow, tJump, tHigh, s0, keys, missing, approx, ...
        allSubjDir, opts.outFile);
end

%% ===================== figure =====================
function drawCohort(T, cat, Dm, Ex, zs, S, tLow, tJump, tHigh, s0, keys, missing, approx, root, file)
    C.ink = [11 11 11]/255;  C.ink2 = [82 81 78]/255;  C.int = [42 120 214]/255;
    C.jump = [230 159 0]/255;  C.high = [214 69 65]/255;  C.none = [0.72 0.72 0.71];
    catCols = {C.none, C.int, C.high};
    catNames = {'not corrected', 'corrected', 'corrected, frames excluded'};
    n = height(T);  nF = size(Dm, 2);
    % heights in pixels: title, per-subject rows (with axis labels and legends), calibration row.
    % The two layouts must not overlap: a new layout deletes any layout it overlaps.
    rowsPx = max(320, min(1400, 16*n));  topPx = rowsPx + 170;  botPx = 560;  titlePx = 50;  gapPx = 40;
    H = titlePx + topPx + gapPx + botPx + 15;
    f = figure('Visible','off','Color','w','Units','pixels','Position',[0 0 1700 H]);
    f.Renderer = 'painters';        % same output with or without a display
    tTop = tiledlayout(f, 1, 7, 'TileSpacing', 'compact', 'Padding', 'tight', ...
        'OuterPosition', [0.01 (15 + botPx + gapPx)/H 0.98 topPx/H]);
    fs = max(6, min(10, 700 / n));
    y = (1:n)';

    % --- per subject: largest displacement and largest jump against the thresholds ---
    ax = nexttile(tTop, [1 3]);  hold(ax, 'on');
    xm = 1.1 * max([T.maxDisplacement_vox; T.maxJump_vox; tHigh; tLow]);
    for t = [tLow tHigh]
        plot(ax, [t t], [0.5 n+0.5], '--', 'Color', C.ink2, 'LineWidth', 0.75, 'HandleVisibility', 'off');
    end
    byPar = strcmp(getSetting(s0, 'jumpRule', 'displacement'), 'parameters');
    if ~byPar
        plot(ax, [tJump tJump], [0.5 n+0.5], ':', 'Color', C.jump, 'LineWidth', 1.25, 'HandleVisibility', 'off');
    end
    for r = 1:n
        plot(ax, [T.maxJump_vox(r) T.maxDisplacement_vox(r)], [r r], '-', 'Color', [0.85 0.85 0.84], 'HandleVisibility', 'off');
    end
    plot(ax, T.maxJump_vox, y, 'd', 'MarkerEdgeColor', C.jump, 'MarkerFaceColor', 'w', 'MarkerSize', 6, ...
        'LineWidth', 1.25, 'DisplayName', 'largest jump between anchors');
    if byPar                                            % over the mm / rad limits: filled
        m = T.nJumpAnchors > 0;
        plot(ax, T.maxJump_vox(m), y(m), 'd', 'MarkerEdgeColor', C.jump, 'MarkerFaceColor', C.jump, 'MarkerSize', 6, ...
            'LineWidth', 1.25, 'DisplayName', sprintf('jump over %s (filled)', jumpText(s0)));
    end
    for c = 1:3
        m = cat == c;
        plot(ax, T.maxDisplacement_vox(m), y(m), 'o', 'MarkerFaceColor', catCols{c}, 'MarkerEdgeColor', 'w', ...
            'MarkerSize', 8, 'LineWidth', 1, 'DisplayName', ['largest displacement: ' catNames{c}]);
    end
    set(ax, 'YDir', 'reverse', 'YTick', y, 'YTickLabel', T.subject, 'TickLabelInterpreter', 'none', 'FontSize', 10);
    ax.YAxis.FontSize = fs;
    xlim(ax, [0 xm]);  ylim(ax, [0.5 n+0.5]);  styleAx(ax, C);  ax.XGrid = 'on';  ax.YGrid = 'off';
    xlabel(ax, 'voxels (displacement components / voxel size)');
    legend(ax, 'Location', 'southoutside', 'NumColumns', 2, 'Box', 'off', 'FontSize', 9);
    if byPar
        ttl = sprintf('Per subject (sorted): thresholds low %.2g, high %.2g (dashed); jumps over %s filled', tLow, tHigh, jumpText(s0));
    else
        ttl = sprintf('Per subject (sorted): thresholds low %.2g, high %.2g (dashed), jump %.2g (dotted)', tLow, tHigh, tJump);
    end
    title(ax, ttl, 'FontWeight', 'normal', 'Color', C.ink, 'FontSize', 10);

    % --- per subject and frame: displacement from the base frame ---
    ax = nexttile(tTop, [1 4]);  hold(ax, 'on');
    cmapD = interp1(linspace(0,1,6), [40 11 84; 101 21 110; 159 42 99; 212 72 66; 245 125 21; 250 193 39]/255, ...
        linspace(0,1,256));
    cmax = max([tHigh; prctile(Dm(:), 99)]);
    imagesc(ax, 0:nF-1, y, Dm);  colormap(ax, cmapD);  clim(ax, [0 cmax]);
    set(ax, 'Color', [1 1 1]);
    [ri, fi] = find(Ex);
    plot(ax, fi-1, ri, 'x', 'Color', 'w', 'MarkerSize', max(3, fs-3), 'LineWidth', 1, 'HandleVisibility', 'off');
    plot(ax, NaN, NaN, 'x', 'Color', C.ink, 'MarkerSize', 8, 'LineWidth', 1.25, 'DisplayName', 'excluded frame (white crosses)');
    if ~isempty(zs)
        plot(ax, [min(zs)-0.5 max(zs)+0.5], [0.5 0.5] - 0.012*n, '-', 'Color', C.ink2, 'LineWidth', 3, 'Clipping', 'off', ...
            'HandleVisibility', 'off');
        text(ax, mean(zs), 0.5 - 0.03*n, 'z-shim', 'HorizontalAlignment', 'center', 'Color', C.ink2, 'FontSize', 9);
    end
    set(ax, 'YDir', 'reverse', 'YTick', [], 'FontSize', 10);
    xlim(ax, [-0.5 nF-0.5]);  ylim(ax, [0.5 n+0.5]);  styleAx(ax, C);  ax.YGrid = 'off';
    xlabel(ax, 'acquired frame');
    cb = colorbar(ax, 'eastoutside');  cb.Label.String = 'displacement from the base frame (voxels)';  cb.Color = C.ink2;
    if any(Ex(:)), legend(ax, 'Location', 'southoutside', 'Box', 'off', 'FontSize', 9, 'TextColor', C.ink); end
    ttl = 'Displacement per frame (rows as on the left)';
    if approx, ttl = [ttl '; some subjects: anchors only, interpolated']; end
    title(ax, ttl, 'FontWeight', 'normal', 'Color', C.ink, 'FontSize', 10);

    % ===== bottom: calibration curves and summary =====
    tB = tiledlayout(f, 1, 3, 'TileSpacing', 'compact', 'Padding', 'tight', 'OuterPosition', [0.01 15/H 0.98 botPx/H]);

    % --- share of subjects corrected for any threshLow ---
    ax = nexttile(tB);  hold(ax, 'on');
    t = linspace(0, 1.1*max([T.maxDisplacement_vox; tLow; tHigh]), 400);
    pc = arrayfun(@(x) 100*mean(T.maxDisplacement_vox >= x), t);
    pj = arrayfun(@(x) 100*mean(T.maxJump_vox > x), t);
    stairs(ax, t, pc, '-', 'Color', C.int, 'LineWidth', 2, 'DisplayName', 'largest displacement \geq t (low: corrected; high: has high frames)');
    stairs(ax, t, pj, '-', 'Color', C.jump, 'LineWidth', 2, 'DisplayName', 'largest jump between anchors > t (has in-motion frames)');
    xlim(ax, t([1 end]));  ylim(ax, [0 112]);  styleAx(ax, C);
    vl(ax, tLow, sprintf('low %.2g: %d of %d corrected', tLow, nnz(T.maxDisplacement_vox >= tLow), n), C, 0.99);
    vl(ax, tHigh, sprintf('high %.2g: %d of %d', tHigh, nnz(T.maxDisplacement_vox > tHigh), n), C, 0.93);
    if ~byPar, vl(ax, tJump, sprintf('jump %.2g: %d of %d', tJump, nnz(T.maxJump_vox > tJump), n), C, 0.87); end
    xlabel(ax, 'threshold (voxels)');  ylabel(ax, '% of subjects');
    legend(ax, 'Location', 'southoutside', 'Box', 'off', 'FontSize', 9);
    title(ax, 'Subjects above a threshold', 'FontWeight', 'normal', 'Color', C.ink, 'FontSize', 10);

    % --- share of sweep frames flagged for any jump / high threshold ---
    ax = nexttile(tB);  hold(ax, 'on');
    [Jf, Df, nSw] = frameMeasures(S);
    t = linspace(0, 1.1*max([Jf; Df; tJump; tHigh]), 400);
    pj = arrayfun(@(x) 100*sum(Jf > x)/nSw, t);
    pd = arrayfun(@(x) 100*sum(Df > x)/nSw, t);
    plot(ax, t, pj, '-', 'Color', C.jump, 'LineWidth', 2, 'DisplayName', 'in motion (jump between its anchors > t)');
    plot(ax, t, pd, '-', 'Color', C.high, 'LineWidth', 2, 'DisplayName', 'high (displacement from the base frame > t)');
    xlim(ax, t([1 end]));  ylim(ax, [0 max([pj pd 1])*1.15]);  styleAx(ax, C);
    if ~byPar, vl(ax, tJump, sprintf('jump %.2g: %.1f%%', tJump, 100*sum(Jf > tJump)/nSw), C, 0.99); end
    vl(ax, tHigh, sprintf('high %.2g: %.1f%%', tHigh, 100*sum(Df > tHigh)/nSw), C, 0.93);
    xlabel(ax, 'threshold (voxels)');  ylabel(ax, '% of sweep frames, all subjects');
    legend(ax, 'Location', 'southoutside', 'Box', 'off', 'FontSize', 9);
    title(ax, 'Frames flagged (before the run-level rule and repetition dropping)', 'FontWeight', 'normal', ...
        'Color', C.ink, 'FontSize', 10);

    % --- summary ---
    ax = nexttile(tB);
    set(ax, 'Box', 'on', 'XTick', [], 'YTick', [], 'XColor', C.ink2, 'YColor', C.ink2, 'XLim', [0 1], 'YLim', [0 1]);
    nCorr = nnz(T.decision == "correct");  nExS = nnz(T.nExcluded > 0);
    nRep = nnz(strlength(T.repetitionsDropped) > 0);
    L = {sprintf('\\bf%d subjects\\rm with a motion decision', n), '', ...
        sprintf('Not corrected:  %d', n - nCorr), ...
        sprintf('Corrected:  %d  (%d with frames excluded)', nCorr, nExS), ...
        sprintf('Frames excluded:  %d of %d  (%.1f%%)', sum(T.nExcluded), sum(T.nFrames), 100*sum(T.nExcluded)/sum(T.nFrames)), ...
        sprintf('Subjects with a repetition dropped:  %d', nRep), '', ...
        sprintf('Largest displacement: median %.2f, max %.2f voxels', median(T.maxDisplacement_vox), max(T.maxDisplacement_vox)), ...
        sprintf('Largest jump: median %.2f, max %.2f voxels', median(T.maxJump_vox), max(T.maxJump_vox))};
    if any(isfinite(T.maxJumpTrans_mm))
        tm = getSetting(s0, 'jumpTransMM', 2);  tr = getSetting(s0, 'jumpRotRad', 0.04);
        L{end+1} = sprintf('Largest change between anchors: %.2f mm, %.3f rad', max(T.maxJumpTrans_mm), max(T.maxJumpRot_rad));
        L{end+1} = sprintf('  subjects over %g mm or %g rad:  %d', tm, tr, nnz(T.maxJumpTrans_mm > tm | T.maxJumpRot_rad > tr));
    end
    L{end+1} = '';
    if isscalar(keys)
        L{end+1} = 'Settings: the same for every subject';
    else
        L{end+1} = sprintf('\\color[rgb]{0.84,0.27,0.25}Settings differ: %d combinations (see the csv)', numel(keys));
    end
    L{end+1} = sprintf('  low %g;  jump %s (%s);  high %g (%s)', s0.threshLow, jumpText(s0), s0.jumpAction, s0.threshHigh, s0.highAction);
    L{end+1} = sprintf('  repetition dropped above %g;  anchors dTE \\leq %g ms', s0.repDropFrac, s0.anchorMaxDTE_ms);
    if ~isempty(missing)
        L{end+1} = '';
        L{end+1} = sprintf('\\color[rgb]{0.84,0.27,0.25}No decision file (%d):', numel(missing));
        L{end+1} = ['\color[rgb]{0.84,0.27,0.25}  ' strjoin(strrep(missing(1:min(end,12))', '_', '\_'), ', ') ...
            repmat(', ...', 1, numel(missing) > 12)];
    end
    text(ax, 0.04, 0.95, L, 'Units', 'normalized', 'VerticalAlignment', 'top', 'FontSize', 10.5, 'Color', C.ink, ...
        'Interpreter', 'tex');

    [~, name] = fileparts(regexprep(root, '[/\\]+$', ''));
    annotation(f, 'textbox', [0 1 - titlePx/H 1 titlePx/H], 'String', sprintf('Motion across the cohort: %s (%d subjects)', name, n), ...
        'Interpreter', 'none', 'EdgeColor', 'none', 'HorizontalAlignment', 'center', ...
        'VerticalAlignment', 'middle', 'FontSize', 14, 'Color', C.ink);
    exportgraphics(f, file, 'Resolution', 150);  close(f);
    fprintf('wrote %s\n', file);
end

function [Jf, Df, nSw] = frameMeasures(S)
    % per sweep frame of every subject: the jump of the anchor interval it lies in (0 for anchors
    % and frames outside an interval) and its displacement from the base frame
    Jf = [];  Df = [];  nSw = 0;
    for k = 1:numel(S)
        s = S{k};  a = s.anchorFrames(:);  j = s.anchorJump_vox(:);
        zs = [];  if isfield(s, 'zShimFrames'), zs = s.zShimFrames(:); end
        sw = setdiff(0:s.nFrames-1, zs);  nSw = nSw + numel(sw);
        jf = zeros(numel(sw), 1);
        for i = 2:numel(a)
            jf(sw > a(i-1) & sw < a(i)) = j(i);
        end
        if isfield(s, 'frameDisplacement_vox'), d = s.frameDisplacement_vox(sw+1); d = d(:);
        else, d = interp1(a, s.anchorDisplacement_vox(:), sw(:), 'linear', 'extrap'); end
        Jf = [Jf; jf]; Df = [Df; d]; %#ok<AGROW>
    end
end

function vl(ax, x, label, C, frac)
    % vertical threshold line with its label near the top of the current y range
    yl = ax.YLim;
    plot(ax, [x x], yl, '--', 'Color', C.ink2, 'LineWidth', 0.75, 'HandleVisibility', 'off');
    text(ax, x, yl(1) + frac*diff(yl), [' ' label], 'Color', C.ink2, 'FontSize', 9, 'VerticalAlignment', 'top');
    ax.YLim = yl;
end

function v = nanIfMissing(S, f)
    v = nan(numel(S),1);
    for k = 1:numel(S), if isfield(S{k}, f), v(k) = S{k}.(f); end, end
end

function v = pick(a, b), if isempty(a), v = b; else, v = a; end, end

function v = getSetting(s, f, default)
    if isfield(s, f), v = s.(f); else, v = default; end
end

function v = maxField(s, f)
    % largest value of an anchor list, NaN if the decision file predates it
    if isfield(s, f), v = max([s.(f)(:); 0]); else, v = NaN; end
end

function t = jumpText(s)
    % the jump threshold as text: voxels, or the mm / rad limits of the parameters rule
    if strcmp(getSetting(s, 'jumpRule', 'displacement'), 'parameters')
        t = sprintf('%g mm / %g rad', getSetting(s, 'jumpTransMM', 2), getSetting(s, 'jumpRotRad', 0.04));
    else
        t = sprintf('%g', s.jumpThresh);
    end
end

function styleAx(ax, C)
    set(ax, 'Box', 'off', 'TickDir', 'out', 'XColor', C.ink2, 'YColor', C.ink2, ...
        'YGrid', 'on', 'GridColor', [0.85 0.85 0.85], 'GridAlpha', 1);
end
