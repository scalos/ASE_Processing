function sweepAnchorFigure(M, refWindow, name, file)
% sweepAnchorFigure  Anchor-window figure of one or more motion sweeps (aseSweepCollect; merged sweeps:
% aseSweepAnchorWindows): everything against the anchor window (ms).
%   Row 1, alignment: the paired change against the reference window (%), per subject (grey) and the
%       median (black): repetition mismatch (echo 1, brain and CSF border; echo 2, brain), long-regime
%       residual (brain, inferior third), short-regime residual (brain), sharing one scale; and the
%       median |change| of ROI OEF in percentage points (its own scale).
%   Rows 2-4, contrast read as motion (metricAnchorCoupling): per parameter the slope against dTE, the
%       dTE share and the change across the window; shared scales for the slopes, for the shares, for
%       the translations and for the rotations; the combined spread in voxels on its own.
% M: long table (subject, condition, metric, region, value, paired), with an anchorWindow row per subject
% and condition. Each panel is scaled to the bulk of its group (5th-95th percentile, medians, 0); points
% beyond are triangles at the edge. Plain axes, plot and text at fixed positions (cluster figure rules).
    W = M(M.metric == "anchorWindow", {'subject','condition','value'});
    if isempty(W) || numel(unique(W.value)) < 2, return, end
    C.ink = [11 11 11]/255;  C.ink2 = [82 81 78]/255;  C.subj = [0.70 0.70 0.70];
    % the window of each subject x condition; x = the windows
    keyW = containers.Map();
    for k = 1:height(W), keyW(char(W.subject(k) + "|" + W.condition(k))) = W.value(k); end
    xs = unique(W.value)';  subj = unique(W.subject);
    function Y = grid(metric, region, field, scale)
        % subjects x windows of the metric's field (value or paired)
        Y = nan(numel(subj), numel(xs));
        sel = M(M.metric == metric & M.region == region, :);
        for k = 1:height(sel)
            kk = char(sel.subject(k) + "|" + sel.condition(k));
            if ~isKey(keyW, kk), continue, end
            i = find(subj == sel.subject(k), 1);  j = find(xs == keyW(kk), 1);
            Y(i, j) = scale * sel.(field)(k);
        end
    end
    % ---------- panels: {Y, group, title, y label} ----------
    al = {'repMismatch_e1','brain','rep. mismatch e1, brain'; 'repMismatch_e1','csfBorder','rep. mismatch e1, CSF border'; ...
          'repMismatch_e2','brain','rep. mismatch e2, brain'; 'residualLong','brain','long residual, brain'; ...
          'residualLong','inferior','long residual, inferior third'; 'residualShort','brain','short residual, brain'};
    par = {'dS','dP','dL','pitch','roll','yaw'};  unit = {'mm','mm','mm','deg','deg','deg'};
    nC = 7;  P = cell(4, nC);
    for c = 1:6, P{1, c} = {grid(al{c,1}, al{c,2}, 'paired', 100), 1, al{c,3}, '% vs reference'}; end
    P{1, 7} = {grid("roiAbsDiff_OEF", "roi", 'paired', 100), 2, 'ROI |change| of OEF (median)', 'percentage points'};
    for c = 1:6
        P{2, c} = {grid("couplingSlope_" + par{c}, "subject", 'value', 1), 3, par{c}, [unit{c} '/ms']};
        P{3, c} = {grid("couplingShare_" + par{c}, "subject", 'value', 100), 4, par{c}, '%'};
        g = 5;  if strcmp(unit{c}, 'deg'), g = 6; end
        P{4, c} = {grid("couplingSpread_" + par{c}, "subject", 'value', 1), g, par{c}, unit{c}};
    end
    P{4, 7} = {grid("couplingSpread_vox", "subject", 'value', 1), 7, 'combined (approx.)', 'voxels'};
    % ---------- shared limits per group ----------
    lim = nan(7, 2);
    for g = 1:7
        yy = [];  md = [];
        for r = 1:4, for c = 1:nC
            if isempty(P{r,c}) || P{r,c}{2} ~= g, continue, end
            Y = P{r,c}{1};  yy = [yy; Y(isfinite(Y))]; %#ok<AGROW>
            m_ = median(Y, 1, 'omitnan');  md = [md; m_(isfinite(m_))']; %#ok<AGROW>
        end, end
        if isempty(yy), yy = 0; end
        yl = [min([prctile(yy, 5); md; 0]), max([prctile(yy, 95); md; 0])];
        pad = 0.08 * max(diff(yl), eps);  lim(g, :) = [yl(1) - pad, yl(2) + pad];
    end
    % ---------- draw ----------
    pw = 230;  ph = 165;  gapX = 62;  gapY = 80;  x0 = 165;  top = 125;  nR = 4;
    Wd = x0 + nC*pw + (nC-1)*gapX + 30;  H = top + nR*ph + (nR-1)*gapY + 70;
    f = figure('Visible', 'off', 'Color', 'w', 'Units', 'pixels', 'Position', [0 0 Wd H]);
    f.Renderer = 'painters';
    annotation(f, 'textbox', [0 (H-40)/H 1 36/H], 'String', sprintf(['%s: alignment and contrast read as motion by anchor window ' ...
        '(reference %g ms, dashed); grey: subjects (triangles: beyond the scale), black: median'], name, refWindow), ...
        'Interpreter', 'none', 'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'FontSize', 13, 'Color', C.ink);
    y0top = H - top;
    xl = [min(xs) max(xs)] + [-1 1]*0.04*max(max(xs) - min(xs), 1);
    for r = 1:nR
        for c = 1:nC
            if isempty(P{r,c}), continue, end
            Y = P{r,c}{1};  lo = lim(P{r,c}{2}, 1);  hi = lim(P{r,c}{2}, 2);
            ax = axes(f, 'Units', 'pixels', 'Position', [x0 + (c-1)*(pw + gapX), y0top - r*ph - (r-1)*gapY, pw, ph]);  hold(ax, 'on');
            md = median(Y, 1, 'omitnan');
            Yc = min(max(Y, lo), hi);  Yc(isnan(Y)) = NaN;          % (max / min ignore NaN: keep it missing)
            for i = 1:size(Y, 1)
                ok = isfinite(Yc(i, :));
                if nnz(ok) > 1, plot(ax, xs(ok), Yc(i, ok), '-', 'Color', C.subj, 'LineWidth', 0.5); end
            end
            [ii, jj] = find(Y >= lo & Y <= hi);
            plot(ax, xs(jj), Y(sub2ind(size(Y), ii, jj)), 'o', 'Color', C.subj, 'MarkerSize', 2.5, 'MarkerFaceColor', C.subj);
            [~, jj] = find(Y > hi);  if ~isempty(jj), plot(ax, xs(jj), hi*ones(size(jj)), '^', 'Color', C.ink2, 'MarkerSize', 4, 'MarkerFaceColor', C.subj); end
            [~, jj] = find(Y < lo);  if ~isempty(jj), plot(ax, xs(jj), lo*ones(size(jj)), 'v', 'Color', C.ink2, 'MarkerSize', 4, 'MarkerFaceColor', C.subj); end
            ok = isfinite(md);
            plot(ax, xs(ok), md(ok), '-o', 'Color', C.ink, 'LineWidth', 2, 'MarkerSize', 4, 'MarkerFaceColor', C.ink);
            set(ax, 'XLim', xl, 'YLim', [lo hi], 'XTick', xs, 'TickDir', 'out', 'Box', 'off', 'FontSize', 8.5, ...
                'XColor', C.ink2, 'YColor', C.ink2);
            plot(ax, xl, [0 0], '-', 'Color', C.ink2, 'LineWidth', 0.5);
            plot(ax, refWindow*[1 1], [lo hi], '--', 'Color', C.ink2, 'LineWidth', 0.8);
            if r == nR || (r == 1 && c == 7), xlabel(ax, 'anchor window (ms)'); end
            ylabel(ax, P{r,c}{4});
            if r <= 2 || c == 7
                text(ax, 0.5, 1.04, P{r,c}{3}, 'Units', 'normalized', 'HorizontalAlignment', 'center', ...
                    'VerticalAlignment', 'bottom', 'FontSize', 10.5, 'Color', C.ink, 'Interpreter', 'none', 'Clipping', 'off');
            end
        end
    end
    lax = axes(f, 'Units', 'pixels', 'Position', [0 0 x0 y0top], 'XLim', [0 x0], 'YLim', [0 y0top], 'Visible', 'off');
    rl = {'alignment', 'coupling: slope per ms of dTE', 'coupling: dTE share (%)', 'coupling: change across the window'};
    for r = 1:nR
        text(lax, 30, y0top - (r-1)*(ph + gapY) - ph/2, rl{r}, 'Rotation', 90, 'HorizontalAlignment', 'center', ...
            'FontSize', 10, 'Color', C.ink, 'Interpreter', 'none');
    end
    print(f, file, '-dpng', '-r200');  close(f);
end
