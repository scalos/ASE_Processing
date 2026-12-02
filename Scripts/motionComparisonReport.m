function [P, Q] = motionComparisonReport(sweepDir, opts)
% motionComparisonReport  Per-subject comparison of motion conditions from a motion sweep (e.g.
% calibration/sweeps/pi-motion-3subj.json), for a meeting: tables, one figure and the motion reports.
%
%   [P, Q] = motionComparisonReport('<allSubjDir>/sweeps/pi-motion-3subj')
%
% Run after aseSweep.sh --collect (it reads <sweep>/metrics/metrics.csv). Writes <sweep>/report/:
%   parameters.csv   OEF, R2, R2', vCBV per subject, condition and region (WM, GM, BS):
%                    source "roiFit" (fit of the region's averaged signal: ROI rows WM / GM / BS of
%                    the run's ROI table, from the anat_fs_wmgmbs segmentation) and "voxelMedian"
%                    (median of the maps over voxels at least half covered by the region);
%                    value, change and % change against the reference condition
%   fitQuality.csv   residuals on the common frame set (brain, CSF border, inferior third),
%                    repetition mismatch per echo, Gz echo agreement, frames excluded, corrected,
%                    repetitions dropped; value and change against the reference (sweepMetricInfo)
%   regions.txt      the label codes of WM, GM and BS
%   motion_comparison.png  per subject (columns): % change of OEF, R2, R2', vCBV (ROI fits, WM / GM /
%                    BS) and of the fit-quality metrics, against the reference
%   motion_<subject>_<condition>.png  the motion report of each subject under each condition
    arguments
        sweepDir (1,:) char
        opts.reference (1,:) char = ''
        opts.aseSubjDir (1,:) char = 'session_ase'
        opts.fitsSubdir (1,:) char = 'fits'
        opts.motionReports (1,1) logical = true
    end
    here = fileparts(mfilename('fullpath'));  repo = fileparts(here);
    addpath(fullfile(repo, 'CoreMatFiles'), fullfile(repo, 'CoreMatFiles', 'sweepMetrics'), fullfile(repo, 'Aux_Mat_Functions'));
    if ~startsWith(sweepDir, filesep), sweepDir = fullfile(pwd, sweepDir); end
    sweepDir = regexprep(sweepDir, '[/\\]+$', '');
    allSubjDir = fileparts(fileparts(sweepDir));
    out = fullfile(sweepDir, 'report');  if ~isfolder(out), mkdir(out); end

    % ---------- plan, reference, subjects ----------
    L = splitlines(strtrim(fileread(fullfile(sweepDir, 'plan.tsv'))));  L = L(2:end);
    conds = strings(numel(L),1);  tags = conds;
    for k = 1:numel(L), p = split(string(L{k}), sprintf('\t')); conds(k) = p(1); tags(k) = p(2); end
    ref = string(opts.reference);
    rf = fullfile(sweepDir, 'metrics', 'reference.txt');
    if ref == "" && isfile(rf), ref = string(strtrim(fileread(rf))); end
    if ref == "", ref = conds(1); end
    subj = strings(0,1);
    for k = 1:numel(conds)
        f = fullfile(sweepDir, 'units', conds(k) + ".subjects");
        if isfile(f), S0 = strtrim(splitlines(fileread(f))); subj = [subj; string(S0(strlength(S0) > 0))]; end %#ok<AGROW>
    end
    subj = unique(subj, 'stable');
    M = readtable(fullfile(sweepDir, 'metrics', 'metrics.csv'), 'TextType', 'string');
    subj = subj(ismember(subj, M.subject));            % subjects with metrics
    assert(~isempty(subj), 'No subject of the sweep has metrics: run aseSweep.sh --collect first.');

    % ---------- parameters: ROI fits (WM / GM / BS rows) and voxel medians ----------
    params = ["OEF","R2","R2P","vCBV"];  regs = ["WM","GM","BS"];  vreg = ["wm","gm","bs"];
    rows = {};
    for s = subj'
        for k = 1:numel(conds)
            d = latestRun(fullfile(allSubjDir, s, opts.aseSubjDir, opts.fitsSubdir), tags(k));
            T = table();
            if d ~= "" && isfile(fullfile(d, 'ase_fit_results_ROI_Stats.csv'))
                T = readtable(fullfile(d, 'ase_fit_results_ROI_Stats.csv'), 'TextType', 'string');
            end
            for r = 1:numel(regs)
                for p = params
                    v = NaN;
                    if ~isempty(T) && any(T.Row == regs(r)), v = T.(p)(T.Row == regs(r)); end
                    rows(end+1,:) = {s, conds(k), regs(r), p, "roiFit", v}; %#ok<AGROW>
                    w = M.value(M.subject == s & M.condition == conds(k) & M.metric == p & M.region == vreg(r));
                    if isempty(w), w = NaN; end
                    rows(end+1,:) = {s, conds(k), regs(r), p, "voxelMedian", w(1)}; %#ok<AGROW>
                end
            end
        end
    end
    P = cell2table(rows, 'VariableNames', {'subject','condition','region','parameter','source','value'});
    R0 = P(P.condition == ref, {'subject','region','parameter','source','value'});
    R0.Properties.VariableNames{'value'} = 'refValue';
    P = outerjoin(P, R0, 'Keys', {'subject','region','parameter','source'}, 'MergeKeys', true, 'Type', 'left');
    P.change = P.value - P.refValue;  P.pctChange = 100 * (P.value ./ P.refValue - 1);
    P = orderRows(P, subj, conds, {'source','region','parameter'});
    writetable(P, fullfile(out, 'parameters.csv'));

    % ---------- fit quality and motion ----------
    qm = ["residualLong","brain"; "residualLong","csfBorder"; "residualLong","inferior"; "residualShort","brain"; ...
          "repMismatch_e1","brain"; "repMismatch_e2","brain"; "gzEchoDiff","brain"; ...
          "nExcluded","subject"; "corrected","subject"; "repsDropped","subject"];
    sel = false(height(M),1);
    for i = 1:size(qm,1), sel = sel | (M.metric == qm(i,1) & M.region == qm(i,2)); end
    Q = M(sel & ismember(M.subject, subj), {'subject','condition','metric','region','value','paired','compare'});
    Q = orderRows(Q, subj, conds, {'metric','region'});
    writetable(Q, fullfile(out, 'fitQuality.csv'));

    % ---------- region codes ----------
    fid = fopen(fullfile(out, 'regions.txt'), 'w');
    fprintf(fid, ['Regions (FreeSurfer aparc+aseg labels; also calibration/luts/README.md)\n' ...
        'WM: 2, 41 (Left/Right-Cerebral-White-Matter)\n' ...
        'GM: cortex 3, 42 and 1000-2999 (aparc); deep GM 10, 11, 12, 13, 17, 18, 26, 28 (Left-Thalamus, -Caudate,\n' ...
        '    -Putamen, -Pallidum, -Hippocampus, -Amygdala, -Accumbens-area, -VentralDC) and 49, 50, 51, 52, 53, 54, 58, 60 (right)\n' ...
        'BS: 16 (Brain-Stem)\n' ...
        'roiFit: fit of the region''s averaged signal (segmentation anat_fs_wmgmbs_ase, codes 60001-60003;\n' ...
        '        ROI membership minOverlapFrac 0.25, weighted by occupancy)\n' ...
        'voxelMedian: median of the parameter maps over ASE voxels at least half covered by the region\n' ...
        'Reference condition: %s\n'], ref);
    fclose(fid);

    % ---------- printed summary ----------
    fprintf('\nReference: %s.  ROI fits (fit of the region''s averaged signal); change vs %s in brackets\n', ref, ref);
    for s = subj'
        fprintf('\n%s\n%-8s %-4s', s, 'cond', 'reg');
        fprintf(' %22s', params);  fprintf('\n');
        for c = conds'
            for r = regs
                fprintf('%-8s %-4s', c, r);
                for p = params
                    x = P(P.subject == s & P.condition == c & P.region == r & P.parameter == p & P.source == "roiFit", :);
                    if c == ref, fprintf(' %22.4g', x.value);
                    else, fprintf(' %10.4g (%+8.2f%%)', x.value, x.pctChange); end
                end
                fprintf('\n');
            end
        end
        for i = 1:size(qm,1)
            x = Q(Q.subject == s & Q.metric == qm(i,1) & Q.region == qm(i,2), :);
            if isempty(x), continue, end
            fprintf('  %-28s', qm(i,1) + " (" + qm(i,2) + ")");
            for c = conds'
                y = x(x.condition == c, :);  if isempty(y), continue, end
                if y.compare(1) == "relative" && c ~= ref, fprintf('  %s %.4g (%+.1f%%)', c, y.value(1), 100*y.paired(1));
                else, fprintf('  %s %.4g', c, y.value(1)); end
            end
            fprintf('\n');
        end
    end

    % ---------- figure ----------
    drawComparison(P, M, subj, conds, ref, allSubjDir, opts.aseSubjDir, tags, fullfile(out, 'motion_comparison.png'));
    fprintf('\nWrote %s (parameters.csv, fitQuality.csv, regions.txt, motion_comparison.png)\n', out);

    % ---------- motion report per subject and condition ----------
    if opts.motionReports
        for s = subj'
            sd = fullfile(allSubjDir, s, opts.aseSubjDir);
            for k = 1:numel(conds)
                try
                    R = conditionDecision(sd, fullfile(sweepDir, 'units', conds(k) + ".motion"));
                    motionReport(char(sd), 'decision', R, 'outFile', char(fullfile(out, "motion_" + s + "_" + conds(k) + ".png")));
                catch ME
                    fprintf('motion report %s %s: %s\n', s, conds(k), ME.message);
                end
            end
        end
    end
end

%% ---------------------------------------------------------------------------------------------
function d = latestRun(fitsDir, tag)
    d = "";
    x = dir(fullfile(fitsDir, "*_" + tag));
    x = x([x.isdir] & arrayfun(@(y) isfile(fullfile(y.folder, y.name, 'config_resolved.json')), x));
    if isempty(x), return, end
    [~, o] = sort(string({x.name}));  d = string(fullfile(x(o(end)).folder, x(o(end)).name));
end

function T = orderRows(T, subj, conds, keys)
    [~, so] = ismember(T.subject, subj);  [~, co] = ismember(T.condition, conds);
    T = addvars(T, so, co, 'NewVariableNames', {'so','co'});
    T = sortrows(T, [{'so','co'}, keys]);
    T = removevars(T, {'so','co'});
end

function R = conditionDecision(sd, motionFile)
    % the condition's decision, recomputed from the session's anchors (as aseSweepMotionDecide)
    K = struct();
    L = strtrim(splitlines(fileread(motionFile)));
    for i = 1:numel(L)
        if isempty(L{i}), continue, end
        p = strsplit(L{i}, '=');  K.(p{1}) = strjoin(p(2:end), '=');
    end
    n = @(k) str2double(K.(k));
    F = @(f) char(fullfile(sd, f));
    J = jsondecode(fileread(F('ase_motion_decision.json')));
    R = aseMotionDecide('hdrFile', F('ase_hdr.json'), 'baseFile', F('ase_base.nii.gz'), 'maskFile', F(J.brainMask), ...
        'maskLabel', char(J.brainMask), 'anchorMatFile', F('ase_e1_mc_anchor_mat.aff12.1D'), ...
        'anchorParFile', F('ase_e1_mc_anchor.1D'), 'anchors', J.anchorFrames(:)', 'anchorMaxDTE', J.settings.anchorMaxDTE_ms, ...
        'threshLow', n('motionThreshLow'), 'jumpRule', K.motionJumpRule, 'jumpThresh', n('motionJumpThresh'), ...
        'jumpTransMM', n('motionJumpTransMM'), 'jumpRotRad', n('motionJumpRotRad'), 'jumpAction', K.motionJumpAction, ...
        'threshHigh', n('motionThreshHigh'), 'highAction', K.motionHighAction, 'repDropFrac', n('motionRepDropFrac'), ...
        'applyInterp', K.motionApplyInterp);
end

function drawComparison(P, M, subj, conds, ref, allSubjDir, aseSubjDir, tags, file)
    % columns: subjects; rows: OEF, R2, R2', vCBV (ROI fits, % change vs reference, WM / GM / BS) and
    % fit quality (% change). Bars for each non-reference condition. Plain axes, patch and text only.
    others = conds(conds ~= ref);  nO = numel(others);  nS = numel(subj);
    col = [42 120 214; 230 120 30; 0 150 115; 148 103 189] / 255;
    C.ink = [11 11 11]/255;  C.ink2 = [82 81 78]/255;  C.grid = [0.88 0.88 0.87];
    rowsDef = {"OEF", "OEF"; "R2", "R2 (1/s)"; "R2P", "R2' (1/s)"; "vCBV", "vCBV"; "quality", "fit quality"};
    qList = ["residualLong","brain","long resid."; "residualShort","brain","short resid."; "repMismatch_e1","brain","rep. mismatch"];
    pw = 430;  ph = 190;  gx = 70;  gy = 95;  left = 110;  top = 185;  bot = 70;
    W = left + nS*pw + (nS-1)*gx + 40;  H = top + 5*ph + 4*gy + bot;
    f = figure('Visible', 'off', 'Color', 'w', 'Units', 'pixels', 'Position', [0 0 W H]);
    f.Renderer = 'painters';
    annotation(f, 'textbox', [0 (H-45)/H 1 40/H], 'String', sprintf('Motion correction: %% change against %s, per subject', ref), ...
        'Interpreter', 'none', 'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'FontSize', 15, 'Color', C.ink);
    % key (hand-drawn)
    kax = axes(f, 'Units', 'pixels', 'Position', [left H-100 W-left-40 40], 'XLim', [0 W-left-40], 'YLim', [0 2], 'Visible', 'off');
    hold(kax, 'on');  x = 0;
    for o = 1:nO
        patch(kax, x + [0 16 16 0], [1.2 1.2 1.8 1.8], col(o,:), 'EdgeColor', 'none');
        text(kax, x + 22, 1.5, char(others(o)), 'FontSize', 11, 'Color', C.ink, 'VerticalAlignment', 'middle', 'Interpreter', 'none');
        x = x + 40 + 9*strlength(others(o));
    end
    text(kax, 0, 0.5, 'Rows 1-4: ROI fits of WM / GM / BS. Reference values in brackets.', ...
        'FontSize', 10, 'Color', C.ink2, 'VerticalAlignment', 'middle');
    for si = 1:nS
        s = subj(si);
        x0 = left + (si-1)*(pw + gx);
        % column title: motion of the subject
        J = []; jf = fullfile(allSubjDir, s, aseSubjDir, "ase_motion_decision.json");
        if isfile(jf), J = jsondecode(fileread(jf)); end
        ttl = char(s);
        if ~isempty(J)
            ttl = sprintf('%s\nlargest displacement %.2f vox, largest jump %.2f vox', s, J.metric_vox, max([J.anchorJump_vox(:); 0]));
        end
        exc = strings(0,1);
        for o = others'
            jf = sweepSessionFile(fullfile(allSubjDir, s, aseSubjDir), char("ase_motion_decision_" + tags(conds == o) + ".json"));
            if ~isempty(jf), Jo = jsondecode(fileread(jf)); exc(end+1) = sprintf('%s: %d excluded', o, Jo.nExcluded); end %#ok<AGROW>
        end
        if ~isempty(exc), ttl = sprintf('%s\n%s', ttl, strjoin(exc, ', ')); end
        tax = axes(f, 'Units', 'pixels', 'Position', [x0 H-top+5 pw 50], 'XLim', [0 1], 'YLim', [0 1], 'Visible', 'off');
        text(tax, 0.5, 0.5, ttl, 'HorizontalAlignment', 'center', 'VerticalAlignment', 'middle', 'FontSize', 11, ...
            'Color', C.ink, 'Interpreter', 'none');
        for ri = 1:size(rowsDef, 1)
            y0 = H - top - ri*ph - (ri-1)*gy;
            ax = axes(f, 'Units', 'pixels', 'Position', [x0 y0 pw ph]);  hold(ax, 'on');
            if rowsDef{ri,1} == "quality"
                groups = qList(:,3);  nG = size(qList,1);  V = nan(nG, nO);  refTxt = strings(nG,1);
                for g = 1:nG
                    for o = 1:nO
                        v = M.paired(M.subject == s & M.condition == others(o) & M.metric == qList(g,1) & M.region == qList(g,2));
                        if ~isempty(v), V(g,o) = 100*v(1); end
                    end
                    rv = M.value(M.subject == s & M.condition == ref & M.metric == qList(g,1) & M.region == qList(g,2));
                    if ~isempty(rv), refTxt(g) = sprintf('%.3g', rv(1)); end
                end
            else
                groups = ["WM","GM","BS"];  nG = 3;  V = nan(nG, nO);  refTxt = strings(nG,1);
                for g = 1:nG
                    sel = P.subject == s & P.region == groups(g) & P.parameter == rowsDef{ri,1} & P.source == "roiFit";
                    for o = 1:nO
                        v = P.pctChange(sel & P.condition == others(o));  if ~isempty(v), V(g,o) = v(1); end
                    end
                    rv = P.value(sel & P.condition == ref);  if ~isempty(rv), refTxt(g) = sprintf('%.3g', rv(1)); end
                end
            end
            m = max(abs(V(:)), [], 'omitnan');  if isempty(m) || ~isfinite(m) || m == 0, m = 1; end
            yl = 1.35 * m * [-1 1];
            set(ax, 'XLim', [0.4 nG+0.6], 'YLim', yl);
            for t = ax.YTick, plot(ax, [0.4 nG+0.6], [t t], '-', 'Color', C.grid, 'LineWidth', 0.5); end
            plot(ax, [0.4 nG+0.6], [0 0], '-', 'Color', C.ink2, 'LineWidth', 0.75);
            bw = 0.7 / nO;
            for g = 1:nG
                for o = 1:nO
                    if ~isfinite(V(g,o)), continue, end
                    xc = g - 0.35 + (o - 0.5)*bw;
                    patch(ax, xc + bw*[-0.42 0.42 0.42 -0.42], [0 0 V(g,o) V(g,o)], col(o,:), 'EdgeColor', 'none');
                    va = 'bottom';  if V(g,o) < 0, va = 'top'; end
                    fm = '%+.1f';  if abs(V(g,o)) < 1, fm = '%+.2f'; end
                    text(ax, xc, V(g,o), sprintf(fm, V(g,o)), 'HorizontalAlignment', 'center', ...
                        'VerticalAlignment', va, 'FontSize', 8.5, 'Color', C.ink);
                end
                text(ax, g, yl(1), sprintf('%s\n(%s)', groups(g), refTxt(g)), 'HorizontalAlignment', 'center', ...
                    'VerticalAlignment', 'top', 'FontSize', 9.5, 'Color', C.ink, 'Clipping', 'off', 'Interpreter', 'none');
            end
            set(ax, 'XTick', [], 'TickDir', 'out', 'Box', 'off', 'FontSize', 9, 'XColor', 'none', 'YColor', C.ink2, 'Layer', 'top');
            if si == 1, ylabel(ax, {rowsDef{ri,2}, '% change'}, 'Interpreter', 'none'); end
        end
    end
    exportgraphics(f, file, 'Resolution', 300);  close(f);
end
