function regimeEdgesFigure(sensDir, outDir, opts)
% regimeEdgesFigure  Figures of a regime-boundary sensitivity sweep (s2b-edges-*): the fitted values
% against the two boundaries set directly (fit option tauRegimeEdges = [L U] ms: short |tau| <= L,
% long |tau| >= U), read from aseSweepSensitivity's values.csv.
%
%   regimeEdgesFigure('<sweepDir>/sensitivity', '<outDir>')
%
% StO2_max and tCrit_buffer only place these two boundaries, so every pair of them is a point of the
% (L, U) plane. The figures mark the reference (the sweep's), An Lab's fixed split (15 / 30 ms) and
% the path the current rule takes as StO2_max moves (t_crit = 1.5 t_c, t_c proportional to
% 1/(1 - StO2_max), boundaries t_crit - buffer(1) and t_crit + buffer(2), on the integer-ms tau grid).
%
% Writes:
%   regime_edges_map_roi.png, regime_edges_map_vox.png   (A) median change against the reference over
%       (L, U), per region (rows) and parameter (columns), with the marks
%   regime_edges_window.png   (B) moving the whole window: the change along the StO2_max path
%   regime_edges_bounds.png   (C) at each point of that path, the change per ms of moving one
%       boundary alone (L or U; central difference over the neighbouring grid points)
%
% opts.tCrit0     t_crit (ms, 1.5 t_c) at StO2_max 0.6 (default 18.009: the cohort's B0)
% opts.buffer     tCrit_buffer of the path (default [3 12])
% opts.stO2       StO2_max values of the path (default 0.40:0.05:0.75; points off the grid are left out)
% opts.anLab      An Lab's [L U] (default [15 30])
% opts.regions    regions (rows; default WM, GM, BS)
% opts.subtitle   text under the title (default: number of subjects)
    arguments
        sensDir (1,:) char
        outDir (1,:) char = ''
        opts.tCrit0 (1,1) double = 18.009
        opts.buffer (1,2) double = [3 12]
        opts.stO2 (1,:) double = 0.40:0.05:0.75
        opts.anLab (1,2) double = [15 30]
        opts.regions (1,:) string = ["WM" "GM" "BS"]
        opts.subtitle (1,:) char = ''
    end
    if isempty(outDir), outDir = sensDir; end
    global TAU LEQ GEQ  %#ok<GVMIS>
    TAU = char(964);  LEQ = char(8804);  GEQ = char(8805);
    if ~isfolder(outDir), mkdir(outDir); end
    T = readtable(fullfile(sensDir, 'values.csv'), 'TextType', 'string');
    assert(all(ismember(["short" "long"], string(T.Properties.VariableNames))), ...
        'values.csv has no short / long axes: not a regime-boundary sweep.');
    params = ["OEF" "R2P" "vCBV" "R2"];
    units  = ["OEF (points)" "R2' (1/s)" "vCBV (points)" "R2 (1/s)"];
    scale  = [100 1 100 1];
    regs = opts.regions;
    Lv = unique(T.short)';  Uv = unique(T.long)';
    nSubj = numel(unique(T.subject));
    sub = opts.subtitle;
    if isempty(sub), sub = sprintf('median over %d subject(s)', nSubj); end
    refCond = strtrim(fileread(fullfile(sensDir, 'reference.txt')));
    r0 = T(T.condition == refCond, :);  ref = [r0.short(1) r0.long(1)];

    % median over subjects of the change (D) and of the value (V): (L, U, region, param, summary)
    sums = ["roi" "vox"];
    D = nan(numel(Lv), numel(Uv), numel(regs), numel(params), 2);  V = D;
    for i = 1:numel(Lv), for j = 1:numel(Uv), for r = 1:numel(regs), for p = 1:numel(params), for m = 1:2
        k = T.short == Lv(i) & T.long == Uv(j) & T.region == regs(r) & T.param == params(p) & T.summary == sums(m);
        if any(k)
            D(i,j,r,p,m) = median(T.diff(k), 'omitnan') * scale(p);
            V(i,j,r,p,m) = median(T.value(k), 'omitnan') * scale(p);
        end
    end, end, end, end, end

    % the StO2_max path on the integer-ms tau grid (short |tau| <= t - b1, long |tau| > t + b2)
    tc = opts.tCrit0 * 0.4 ./ (1 - opts.stO2);
    pathLU = [floor(tc - opts.buffer(1) + 1e-9); floor(tc + opts.buffer(2) + 1e-9) + 1]';
    onGrid = ismember(pathLU(:,1), Lv) & ismember(pathLU(:,2), Uv);
    path = struct('y', opts.stO2(onGrid), 'LU', pathLU(onGrid, :));
    path.x = 1:numel(path.y);                             % line figures: one evenly spaced column per window

    for m = 1:2
        drawMaps(D(:,:,:,:,m), V(:,:,:,:,m), Lv, Uv, ref, path, opts.anLab, regs, units, sums(m), sub, ...
            fullfile(outDir, sprintf('regime_edges_map_%s.png', sums(m))));
    end
    drawWindow(D, Lv, Uv, path, ref, regs, units, sub, fullfile(outDir, 'regime_edges_window.png'));
    drawBounds(D, Lv, Uv, path, ref, regs, units, sub, fullfile(outDir, 'regime_edges_bounds.png'));
    fprintf('Wrote the regime-boundary figures in %s\n', outDir);
end

% ---------------------------------------------------------------------------------------------------
function C = colors()
    C.ink = [11 11 11]/255;  C.ink2 = [82 81 78]/255;  C.grid = [0.88 0.88 0.87];
    C.s1 = hex('#257de0');  C.s2 = hex('#f47230');  C.s3 = hex('#00b894');
end
function c = hex(h), c = sscanf(h(2:end), '%2x')'/255; end

function f = newFigure(W, H, titleText, sub)
    C = colors();
    f = figure('Visible', 'off', 'Color', 'w', 'Units', 'pixels', 'Position', [0 0 W H]);
    f.Renderer = 'painters';  set(f, 'DefaultTextInterpreter', 'none');
    ax = axes(f, 'Units', 'pixels', 'Position', [0 0 W H], 'XLim', [0 W], 'YLim', [0 H], 'Visible', 'off');
    text(ax, 24, H - 22, titleText, 'FontSize', 13, 'FontWeight', 'bold', 'Color', C.ink, 'VerticalAlignment', 'middle');
    text(ax, 24, H - 44, sub, 'FontSize', 10, 'Color', C.ink2, 'VerticalAlignment', 'middle');
end

function labels(f, W, H, rowNames, colNames, x0, top, pw, ph, gapX, gapY, hdr)
    C = colors();
    ax = axes(f, 'Units', 'pixels', 'Position', [0 0 W H], 'XLim', [0 W], 'YLim', [0 H], 'Visible', 'off');
    for c = 1:numel(colNames)
        text(ax, x0 + (c-1)*(pw + gapX) + pw/2, H - top + hdr, colNames(c), 'HorizontalAlignment', 'center', ...
            'FontSize', 11, 'FontWeight', 'bold', 'Color', C.ink);
    end
    for r = 1:numel(rowNames)
        text(ax, x0 - 58, H - top - (r-1)*(ph + gapY) - ph/2, rowNames(r), 'HorizontalAlignment', 'right', ...
            'FontSize', 11, 'FontWeight', 'bold', 'Color', C.ink);
    end
end

function m = divergingMap(n)
    lo = hex('#257de0');  hi = hex('#e5484d');  mid = [0.97 0.97 0.96];
    t = linspace(-1, 1, n)';
    m = (t < 0) .* (mid + (-t) .* (lo - mid)) + (t >= 0) .* (mid + t .* (hi - mid));
end

function s = fmtFor(L), s = sprintf('%%.%df', max(0, 1 - floor(log10(max(L, eps))))); end

% ---------------------------------------------------------------------------------------------------
function drawMaps(D, V, Lv, Uv, ref, path, anLab, regs, units, summary, sub, file)
    % (A) per region and parameter: median change against the reference over (L, U)
    C = colors();
    nR = numel(regs);  nP = numel(units);
    cellPx = 28;  pw = cellPx*numel(Lv);  ph = cellPx*numel(Uv);
    gapX = 95;  gapY = 56;  x0 = 120;  top = 150;
    W = x0 + nP*pw + (nP-1)*gapX + 40;  H = top + nR*ph + (nR-1)*gapY + 150;
    lab = "ROI fit (region-averaged signal)";  if summary == "vox", lab = "voxel median"; end
    f = newFigure(W, H, sprintf('Regime boundaries: change against [%g, %g] ms, %s', ref(1), ref(2), lab), ...
        sprintf('%s; colour: median change (OEF, vCBV in percentage points; R2'', R2 in 1/s), one scale per parameter; numbers right of each panel: StO2_max of the path points', sub));
    cmap = divergingMap(129);
    for p = 1:nP
        M = D(:,:,:,p);  Lim = max([abs(M(isfinite(M))); eps]);  fmt = fmtFor(Lim);
        for r = 1:nR
            Z = D(:,:,r,p)';                                  % rows: U, columns: L
            ax = axes(f, 'Units', 'pixels', 'Position', [x0 + (p-1)*(pw + gapX), H - top - r*ph - (r-1)*gapY, pw, ph]);
            hold(ax, 'on');
            img = ones([size(Z) 3]);
            for i = 1:size(Z,1), for j = 1:size(Z,2)
                if isfinite(Z(i,j)), img(i,j,:) = cmap(round((Z(i,j)/Lim + 1)/2*(size(cmap,1)-1)) + 1, :); end
            end, end
            image(ax, 'XData', Lv, 'YData', Uv, 'CData', img);
            for i = 1:size(Z,1), for j = 1:size(Z,2)          % grid points without a value
                if ~isfinite(Z(i,j)), plot(ax, Lv(j), Uv(i), 'x', 'Color', [0.6 0.6 0.6], 'MarkerSize', 6); end
            end, end
            % the StO2_max path, the reference and An Lab's split
            plot(ax, path.LU(:,1), path.LU(:,2), '-', 'Color', C.ink, 'LineWidth', 1.2);
            plot(ax, path.LU(:,1), path.LU(:,2), 'o', 'MarkerSize', 4.5, 'MarkerFaceColor', 'w', 'MarkerEdgeColor', C.ink, 'LineWidth', 1);
            plot(ax, ref(1) + [-1 1 1 -1 -1], ref(2) + [-1 -1 1 1 -1], '-', 'Color', C.ink, 'LineWidth', 1.8);
            plot(ax, anLab(1), anLab(2), 'd', 'MarkerSize', 7, 'MarkerFaceColor', C.s3, 'MarkerEdgeColor', C.ink, 'LineWidth', 0.8);
            for k = 1:numel(path.y)                           % StO2_max of each path point, right of the panel
                text(ax, Lv(end) + 1.4, path.LU(k,2), sprintf('%.2f', path.y(k)), 'FontSize', 7, 'Color', C.ink2, ...
                    'VerticalAlignment', 'middle');
                plot(ax, [path.LU(k,1) Lv(end)+1], path.LU(k,2)*[1 1], ':', 'Color', [C.ink2 0.35], 'LineWidth', 0.6);
            end
            set(ax, 'XLim', [Lv(1)-1 Lv(end)+1], 'YLim', [Uv(1)-1 Uv(end)+1], 'YDir', 'normal', 'TickDir', 'out', ...
                'XTick', Lv, 'YTick', Uv, 'FontSize', 8, 'XColor', C.ink2, 'YColor', C.ink2, 'Box', 'on', 'Layer', 'top');
            if r == nR, xlabel(ax, ['L: short regime ' sym('TAU') ' ' sym('LEQ') ' L (ms)'], 'Interpreter', 'none'); end
            if p == 1, ylabel(ax, ['U: long regime ' sym('TAU') ' ' sym('GEQ') ' U (ms)'], 'Interpreter', 'none'); end
            rv = V(Lv == ref(1), Uv == ref(2), r, p);
            text(ax, Lv(1)-1, Uv(end)+1.35, sprintf('reference %s', fmtVal(rv)), 'FontSize', 8, 'Color', C.ink2, ...
                'VerticalAlignment', 'bottom');
        end
        cax = axes(f, 'Units', 'pixels', 'Position', [x0 + (p-1)*(pw + gapX), H - top + 44, pw, 9]);
        image(cax, 'XData', [-Lim Lim], 'YData', [0 1], 'CData', reshape(cmap, 1, [], 3));
        set(cax, 'XLim', [-Lim Lim], 'YLim', [0 1], 'YTick', [], 'TickDir', 'out', 'FontSize', 8, 'XColor', C.ink2, 'Box', 'off');
    end
    labels(f, W, H, regs, units, x0, top, pw, ph, gapX, gapY, 78);
    % key and reading guide
    kax = axes(f, 'Units', 'pixels', 'Position', [0 0 W 120], 'XLim', [0 W], 'YLim', [0 120], 'Visible', 'off');  hold(kax, 'on');
    y = 92;  x = x0;
    plot(kax, x + [-7 7 7 -7 -7], y + [-7 -7 7 7 -7], '-', 'Color', C.ink, 'LineWidth', 1.8);
    text(kax, x + 14, y, sprintf('reference [%g, %g]: the current rule (t_crit 18.0 ms, buffer [3, 12]) in 20 of 23 subjects', ref(1), ref(2)), ...
        'FontSize', 9, 'Color', C.ink, 'VerticalAlignment', 'middle');
    y = 68;
    plot(kax, x + [-10 10], [y y], '-', 'Color', C.ink, 'LineWidth', 1.2);
    plot(kax, x, y, 'o', 'MarkerSize', 4.5, 'MarkerFaceColor', 'w', 'MarkerEdgeColor', C.ink);
    text(kax, x + 14, y, 'the current rule as StO2_max moves (buffer [3, 12]; StO2_max right of each panel): moving the whole window', ...
        'FontSize', 9, 'Color', C.ink, 'VerticalAlignment', 'middle');
    y = 44;
    plot(kax, x, y, 'd', 'MarkerSize', 7, 'MarkerFaceColor', C.s3, 'MarkerEdgeColor', C.ink);
    text(kax, x + 14, y, sprintf('An Lab: fixed [%g, %g] ms (between grid points on an odd-valued grid)', anLab(1), anLab(2)), ...
        'FontSize', 9, 'Color', C.ink, 'VerticalAlignment', 'middle');
    text(kax, x - 8, 18, ['Reading: along a row, only the short-regime boundary L moves; along a column, only the long-regime ' ...
        'boundary U; the frames between L and U are left out of both fits. Echo 2''s ' sym('TAU') ' starts at 32 ms, so L moves echo-1 frames only. Values: summary.csv'], ...
        'FontSize', 9, 'Color', C.ink2, 'VerticalAlignment', 'middle');
    print(f, file, '-dpng', '-r200');  close(f);
end

function t = fmtVal(v)
    if ~isfinite(v), t = 'n/a'; elseif abs(v) >= 10, t = sprintf('%.1f', v); else, t = sprintf('%.2f', v); end
end

% ---------------------------------------------------------------------------------------------------
function drawWindow(D, Lv, Uv, path, ref, regs, units, sub, file)
    % (B) the change along the StO2_max path: ROI fit and voxel median
    C = colors();
    nR = numel(regs);  nP = numel(units);
    pw = 230;  ph = 150;  gapX = 70;  gapY = 78;  x0 = 120;  top = 120;
    W = x0 + nP*pw + (nP-1)*gapX + 40;  H = top + nR*ph + (nR-1)*gapY + 150;
    f = newFigure(W, H, 'Moving the whole window: change along the StO2_max path (buffer [3, 12])', ...
        sprintf('%s; x: StO2_max, i.e. the window [L, U] in ms below the axis; change against [%g, %g] (OEF, vCBV in percentage points)', sub, ref(1), ref(2)));
    k = arrayfun(@(i) find(Lv == path.LU(i,1)), 1:numel(path.y));  q = arrayfun(@(i) find(Uv == path.LU(i,2)), 1:numel(path.y));
    for p = 1:nP
        lim = 0;
        for r = 1:nR, for m = 1:2
            y = arrayfun(@(i) D(k(i), q(i), r, p, m), 1:numel(path.y));  lim = max([lim abs(y)]);
        end, end
        lim = max(lim*1.15, eps);
        for r = 1:nR
            ax = axes(f, 'Units', 'pixels', 'Position', [x0 + (p-1)*(pw + gapX), H - top - r*ph - (r-1)*gapY, pw, ph]);  hold(ax, 'on');
            plot(ax, [0.6 numel(path.x)+0.4], [0 0], '-', 'Color', C.grid, 'LineWidth', 1);
            cols = {C.s1, C.s2};
            for m = 1:2
                y = arrayfun(@(i) D(k(i), q(i), r, p, m), 1:numel(path.y));
                plot(ax, path.x, y, '-', 'Color', cols{m}, 'LineWidth', 2);
                plot(ax, path.x, y, 'o', 'MarkerSize', 5, 'MarkerFaceColor', cols{m}, 'MarkerEdgeColor', 'w', 'LineWidth', 1);
            end
            pathAxis(ax, path, ref, -lim, lim, r == nR);
        end
    end
    labels(f, W, H, regs, units, x0, top, pw, ph, gapX, gapY, 18);
    keyLine(f, W, x0, 40, {C.s1, C.s2}, {'ROI fit (region-averaged signal)', 'voxel median'}, {'-', '-'});
    keyBand(f, W, x0 + 560, 40, sprintf('grey band: the reference [%g, %g]', ref(1), ref(2)));
    print(f, file, '-dpng', '-r200');  close(f);
end

function drawBounds(D, Lv, Uv, path, ref, regs, units, sub, file)
    % (C) at each point of the path: change per ms of moving L alone and U alone (central difference
    % over the neighbouring grid points; one-sided at the grid's edge); ROI fit solid, voxel median dashed
    C = colors();
    nR = numel(regs);  nP = numel(units);
    pw = 230;  ph = 150;  gapX = 70;  gapY = 78;  x0 = 120;  top = 120;
    W = x0 + nP*pw + (nP-1)*gapX + 40;  H = top + nR*ph + (nR-1)*gapY + 170;
    f = newFigure(W, H, 'Boundary sensitivity along the window''s path: change per ms of one boundary', ...
        sprintf('%s; at each StO2_max, the slope when only L (short-regime end) or only U (long-regime start) moves, from the neighbouring grid points', sub));
    n = numel(path.y);
    for p = 1:nP
        S = nan(n, 2, 2, nR);                                 % point, boundary (L, U), summary, region
        for r = 1:nR, for m = 1:2, for i = 1:n
            a = find(Lv == path.LU(i,1));  b = find(Uv == path.LU(i,2));
            S(i,1,m,r) = slope1(D(:, b, r, p, m), Lv, a);
            S(i,2,m,r) = slope1(D(a, :, r, p, m), Uv, b);
        end, end, end
        lim = max([abs(S(isfinite(S))); eps]) * 1.15;
        for r = 1:nR
            ax = axes(f, 'Units', 'pixels', 'Position', [x0 + (p-1)*(pw + gapX), H - top - r*ph - (r-1)*gapY, pw, ph]);  hold(ax, 'on');
            plot(ax, [0.6 numel(path.x)+0.4], [0 0], '-', 'Color', C.grid, 'LineWidth', 1);
            cols = {C.s1, C.s2};  sty = {'-', '--'};
            for e = 1:2, for m = 1:2
                y = S(:, e, m, r)';
                plot(ax, path.x, y, sty{m}, 'Color', cols{e}, 'LineWidth', 2 - 0.6*(m == 2));
                plot(ax, path.x, y, 'o', 'MarkerSize', 4.5, 'MarkerFaceColor', cols{e}, 'MarkerEdgeColor', 'w');
            end, end
            pathAxis(ax, path, ref, -lim, lim, r == nR);
        end
    end
    labels(f, W, H, regs, units + " per ms", x0, top, pw, ph, gapX, gapY, 18);
    keyLine(f, W, x0, 56, {C.s1, C.s2, C.ink2, C.ink2}, {'moving L (short-regime end)', 'moving U (long-regime start)', ...
        'ROI fit', 'voxel median'}, {'-', '-', '-', '--'});
    keyBand(f, W, x0 + 900, 56, sprintf('grey band: the reference [%g, %g]', ref(1), ref(2)));
    print(f, file, '-dpng', '-r200');  close(f);
end

function s = slope1(y, x, i)
    % slope of y(x) at index i: central difference, one-sided at an edge; NaN if not available
    y = y(:)';  lo = max(i-1, 1);  hi = min(i+1, numel(x));
    if hi == lo || ~isfinite(y(lo)) || ~isfinite(y(hi)), s = NaN; return, end
    s = (y(hi) - y(lo)) / (x(hi) - x(lo));
end

function keyLine(f, W, x0, y, cols, names, styles)
    C = colors();
    ax = axes(f, 'Units', 'pixels', 'Position', [0 0 W y + 30], 'XLim', [0 W], 'YLim', [0 y + 30], 'Visible', 'off');  hold(ax, 'on');
    x = x0;
    for i = 1:numel(names)
        plot(ax, x + [0 26], [y y], styles{i}, 'Color', cols{i}, 'LineWidth', 2);
        text(ax, x + 32, y, names{i}, 'FontSize', 9, 'Color', C.ink, 'VerticalAlignment', 'middle');
        x = x + 50 + 6.2*numel(names{i});
    end
end

function pathAxis(ax, path, ref, y0, y1, isBottom)
    % x axis of the path figures: StO2_max ticks, the window [L, U] as text under them, the reference
    % point marked by a vertical band; the axis title under the bottom row only
    C = colors();
    xl = [0.6 numel(path.x) + 0.4];
    k = find(path.LU(:,1) == ref(1) & path.LU(:,2) == ref(2), 1);
    if ~isempty(k)
        patch(ax, path.x(k) + [-0.25 0.25 0.25 -0.25], [y0 y0 y1 y1], C.grid, 'EdgeColor', 'none', 'FaceAlpha', 0.6);
        uistack(findobj(ax, 'Type', 'patch'), 'bottom');
    end
    set(ax, 'XLim', xl, 'YLim', [y0 y1], 'TickDir', 'out', 'FontSize', 8, 'XColor', C.ink2, 'YColor', C.ink2, ...
        'Box', 'off', 'XTick', path.x, 'XTickLabel', compose('%.2f', path.y), 'XTickLabelRotation', 0);
    ax.YGrid = 'on';  ax.GridColor = C.grid;  ax.GridAlpha = 1;
    for i = 1:numel(path.y)
        text(ax, path.x(i), y0 - 0.17*(y1 - y0), sprintf('[%d, %d]', path.LU(i,1), path.LU(i,2)), 'FontSize', 7.5, ...
            'Color', C.ink2, 'HorizontalAlignment', 'center', 'VerticalAlignment', 'top', 'Clipping', 'off');
    end
    if isBottom
        text(ax, mean(xl), y0 - 0.34*(y1 - y0), 'StO2_max  (window [L, U], ms)', 'FontSize', 9, 'Color', C.ink, ...
            'HorizontalAlignment', 'center', 'VerticalAlignment', 'top', 'Clipping', 'off');
    end
end

function c = sym(name)
    global TAU LEQ GEQ  %#ok<GVMIS>
    switch name, case 'TAU', c = TAU; case 'LEQ', c = LEQ; otherwise, c = GEQ; end
end

function keyBand(f, W, x, y, label)
    C = colors();
    ax = axes(f, 'Units', 'pixels', 'Position', [0 0 W y + 30], 'XLim', [0 W], 'YLim', [0 y + 30], 'Visible', 'off');  hold(ax, 'on');
    patch(ax, x + [0 14 14 0], y + [-8 -8 8 8], C.grid, 'EdgeColor', 'none');
    text(ax, x + 20, y, label, 'FontSize', 9, 'Color', C.ink, 'VerticalAlignment', 'middle');
end
