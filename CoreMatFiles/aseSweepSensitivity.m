function S = aseSweepSensitivity(sweep, opts)
% aseSweepSensitivity  How a sensitivity sweep's settings move the fitted values
% (docs/calibration-sweep-plan.md, sensitivity sweeps; planned by aseSweepPlan with "analysis":
% "sensitivity" and "axes"; aseSweep.sh --collect calls it for such sweeps).
%
%   S = aseSweepSensitivity('<allSubjDir>/sweeps/<name>')
%
% Reads each subject's latest completed run of every condition: its ROI table only (no images), so a
% sweep can write just the tables (fit writeOpts ["stats"]). Regions: WM, GM, BS (the WM / GM / BS
% segmentation's rows) and the cortical lobes (frontal, parietal, temporal, occipital, cingulate,
% insula: the aparc parcels of both hemispheres, as FreeSurfer groups them; a lobe's value is the
% nVox-weighted mean of its parcels' values). Parameters OEF, R2P, vCBV, R2; summaries: the ROI fit
% (the region's averaged signal fitted) and the voxel median (_med columns; roiVoxelMedians).
%
% Writes, in <sweepDir>/sensitivity/ (opts.outDir):
%   values.csv   subject, condition, the axis values, region, param, summary, value, and the paired
%                change against the reference condition (diff, rel)
%   summary.csv  per condition, region, param and summary: n, median value, median paired change
%                (diff; rel, with p25 / p75), sdRef (between-subject SD at the reference), shiftSD
%                (median diff / sdRef: the change in units of the cohort's spread), nFiniteOEF (ROIs
%                with a finite OEF, median over subjects)
%   slopes.csv   per axis, region, param and summary: the median over subjects of the local slope at
%                the reference along that axis (other axes at the reference), per unit and in % of
%                the reference value per unit
%   sensitivity_main.png, sensitivity_lobes.png (one axis: change vs the setting, ROI fit and voxel
%   median; two axes: heatmaps per summary, sensitivity_<summary>_<regions>.png, and the slices
%   through the reference, sensitivity_slices.png). Figures show absolute changes, in each
%   parameter's units, with the reference value (median over subjects) in every panel.
% opts: outDir, aseSubjDir, fitsSubdir, figure (true), verbose (true).
    arguments
        sweep (1,:) char
        opts.outDir (1,:) char = ''
        opts.aseSubjDir (1,:) char = 'session_ase'
        opts.fitsSubdir (1,:) char = 'fits'
        opts.figure (1,1) logical = true
        opts.verbose (1,1) logical = true
    end
    sweepDir = regexprep(sweep, '[/\\]+$', '');
    if ~startsWith(sweepDir, filesep), sweepDir = fullfile(pwd, sweepDir); end
    allSubjDir = fileparts(fileparts(sweepDir));
    env = readEnv(fullfile(sweepDir, 'sweep.env'));
    assert(isfield(env, 'analysis') && strcmp(env.analysis, 'sensitivity'), '%s is not a sensitivity sweep.', sweepDir);
    ref = env.reference;
    if isempty(opts.outDir), opts.outDir = fullfile(sweepDir, 'sensitivity'); end
    if ~isfolder(opts.outDir), mkdir(opts.outDir); end
    say = @(varargin) opts.verbose && fprintf(varargin{:});

    % ---------- the grid ----------
    A = readtable(fullfile(sweepDir, 'axes.tsv'), 'FileType', 'text', 'Delimiter', '\t', 'TextType', 'string', ...
        'VariableNamingRule', 'preserve');
    conds = A.condition;  axNames = A.Properties.VariableNames(2:end);  X = A{:, 2:end};
    nC = numel(conds);  nA = numel(axNames);
    iRef = find(conds == ref, 1);
    assert(~isempty(iRef), 'Reference condition %s is not in %s.', ref, fullfile(sweepDir, 'axes.tsv'));
    P = readPlan(fullfile(sweepDir, 'plan.tsv'));
    tags = strings(nC, 1);
    for c = 1:nC, tags(c) = string(P.tag{strcmp(P.cond, conds(c))}); end
    subj = strings(0, 1);
    for c = 1:nC
        f = fullfile(sweepDir, 'units', conds(c) + ".subjects");
        if isfile(f), L = strtrim(splitlines(fileread(f))); subj = [subj; string(L(strlength(L) > 0))]; end %#ok<AGROW>
    end
    subj = unique(subj, 'stable');  nS = numel(subj);

    % ---------- regions, parameters ----------
    R = regionDefs();  nR = size(R, 1);
    params = {'OEF', 'R2P', 'vCBV', 'R2'};  nP = numel(params);
    sums = {'roi', 'vox'};  sumCol = {'', '_med'};
    V = nan(nS, nC, nR, nP, 2);  nFin = nan(nS, nC);
    say('Sensitivity sweep %s: %d condition(s) on %d axis(es), %d subject(s); reference %s\n', env.name, nC, nA, nS, ref);
    for s = 1:nS
        sd = fullfile(allSubjDir, subj(s), opts.aseSubjDir, opts.fitsSubdir);
        for c = 1:nC
            T = roiTable(sd, tags(c));
            if isempty(T), continue, end
            names = string(T.Properties.RowNames);
            w = T.nVox;  w(~isfinite(w)) = 0;
            if ismember('OEF', T.Properties.VariableNames), nFin(s, c) = nnz(isfinite(T.OEF)); end
            for r = 1:nR
                rows = R{r, 2}(names);
                if ~any(rows), continue, end
                for p = 1:nP
                    for m = 1:2
                        col = [params{p} sumCol{m}];
                        if ~ismember(col, T.Properties.VariableNames), continue, end
                        x = T.(col)(rows);  ww = w(rows);  ok = isfinite(x) & ww > 0;
                        if any(ok), V(s, c, r, p, m) = sum(x(ok) .* ww(ok)) / sum(ww(ok)); end
                    end
                end
            end
        end
    end
    assert(any(isfinite(V(:))), 'No ROI tables found for sweep %s.', sweepDir);
    Vref = V(:, iRef, :, :, :);
    D = V - Vref;  Rl = V ./ Vref - 1;

    % ---------- tables ----------
    [s_, c_, r_, p_, m_] = ndgrid(1:nS, 1:nC, 1:nR, 1:nP, 1:2);
    keep = isfinite(V(:));
    Tv = table(subj(s_(keep)), conds(c_(keep)), string(R(r_(keep), 1)), string(params(p_(keep)))', ...
        string(sums(m_(keep)))', V(keep), D(keep), Rl(keep), 'VariableNames', ...
        {'subject','condition','region','param','summary','value','diff','rel'});
    for a = 1:nA, Tv.(axNames{a}) = X(c_(keep), a); end
    Tv = movevars(Tv, axNames, 'After', 'condition');
    writetable(Tv, fullfile(opts.outDir, 'values.csv'));
    q = @(x, p) pct(x, p);
    rows = {};
    for c = 1:nC, for r = 1:nR, for p = 1:nP, for m = 1:2
        v = V(:, c, r, p, m);  d = D(:, c, r, p, m);  rl = Rl(:, c, r, p, m);
        if ~any(isfinite(v)), continue, end
        sdRef = std(Vref(:, 1, r, p, m), 'omitnan');
        rows(end+1, :) = {conds(c), R{r,1}, params{p}, sums{m}, nnz(isfinite(v)), q(v,50), q(d,50), q(rl,50), ...
            q(rl,25), q(rl,75), sdRef, q(d,50) / sdRef, q(nFin(:, c), 50)}; %#ok<AGROW>
    end, end, end, end
    Ts = cell2table(rows, 'VariableNames', {'condition','region','param','summary','n','medianValue','medianDiff', ...
        'medianRel','relP25','relP75','sdRef','shiftSD','nFiniteOEF'});
    Ts.condition = string(Ts.condition);
    for a = 1:nA, Ts.(axNames{a}) = X(arrayfun(@(k) find(conds == Ts.condition(k), 1), (1:height(Ts))'), a); end
    Ts = movevars(Ts, axNames, 'After', 'condition');
    writetable(Ts, fullfile(opts.outDir, 'summary.csv'));
    Tsl = slopes(V, X, iRef, axNames, R, params, sums);
    writetable(Tsl, fullfile(opts.outDir, 'slopes.csv'));
    writeText(fullfile(opts.outDir, 'reference.txt'), sprintf('%s\n', ref));
    say('Wrote %s (values.csv, summary.csv, slopes.csv)\n', opts.outDir);

    S = struct('values', Tv, 'summary', Ts, 'slopes', Tsl);
    if ~opts.figure, return, end
    main = 1:3;  lobes = 4:nR;
    % figures: OEF and vCBV in % (their changes in percentage points), R2' and R2 in 1/s
    sc = ones(1, 1, 1, nP);  sc(ismember(params, {'OEF','vCBV'})) = 100;
    V = V .* sc;  D = D .* sc;
    if nA == 1
        drawLines(V, D, X(:,1), axNames{1}, iRef, R, params, main, subj, env.name, ref, fullfile(opts.outDir, 'sensitivity_main.png'));
        drawLines(V, D, X(:,1), axNames{1}, iRef, R, params, lobes, subj, env.name, ref, fullfile(opts.outDir, 'sensitivity_lobes.png'));
    elseif nA == 2
        for m = 1:2
            drawHeat(D(:,:,:,:,m), V(:,:,:,:,m), X, axNames, iRef, R, params, main, sums{m}, env.name, ref, ...
                fullfile(opts.outDir, sprintf('sensitivity_%s_main.png', sums{m})));
            drawHeat(D(:,:,:,:,m), V(:,:,:,:,m), X, axNames, iRef, R, params, lobes, sums{m}, env.name, ref, ...
                fullfile(opts.outDir, sprintf('sensitivity_%s_lobes.png', sums{m})));
        end
        drawSlices(V, D, X, axNames, iRef, R, params, main, subj, env.name, ref, fullfile(opts.outDir, 'sensitivity_slices.png'));
    else
        say('More than two axes: tables only (no figure).\n');
    end
    say('Wrote the figures in %s\n', opts.outDir);
end

%% ===================== regions =====================
function R = regionDefs()
    % name, and a function of the ROI table's row names giving the rows that make the region
    lobe = {
        'frontal',   {'superiorfrontal','rostralmiddlefrontal','caudalmiddlefrontal','parsopercularis', ...
                      'parstriangularis','parsorbitalis','lateralorbitofrontal','medialorbitofrontal', ...
                      'precentral','paracentral','frontalpole'}
        'parietal',  {'superiorparietal','inferiorparietal','supramarginal','postcentral','precuneus'}
        'temporal',  {'superiortemporal','middletemporal','inferiortemporal','bankssts','fusiform', ...
                      'transversetemporal','entorhinal','temporalpole','parahippocampal'}
        'occipital', {'lateraloccipital','lingual','cuneus','pericalcarine'}
        'cingulate', {'rostralanteriorcingulate','caudalanteriorcingulate','posteriorcingulate','isthmuscingulate'}
        'insula',    {'insula'}};
    R = {'WM', @(n) n == "WM";  'GM', @(n) n == "GM";  'BS', @(n) n == "BS"};
    for k = 1:size(lobe, 1)
        parc = string(lobe{k, 2});
        R(end+1, :) = {lobe{k, 1}, @(n) ismember(n, ["ctx-lh-" + parc, "ctx-rh-" + parc])}; %#ok<AGROW>
    end
end

function T = roiTable(sd, tag)
    % the ROI table of the latest completed run tagged tag (empty if none)
    T = [];
    d = dir(fullfile(sd, "*_" + tag));
    d = d([d.isdir]);
    d = d(arrayfun(@(x) isfile(fullfile(x.folder, x.name, 'config_resolved.json')), d));
    if isempty(d), return, end
    [~, o] = sort(string({d.name}));  run = fullfile(d(o(end)).folder, d(o(end)).name);
    f = dir(fullfile(run, '*_ROI_Stats.csv'));
    if isempty(f), return, end
    T = readtable(fullfile(f(1).folder, f(1).name), 'ReadRowNames', true, 'VariableNamingRule', 'preserve');
end

%% ===================== slopes =====================
function T = slopes(V, X, iRef, axNames, R, params, sums)
    % local slope at the reference along each axis (the other axes at the reference): central
    % difference between the neighbouring values, one-sided at an edge; per subject, then the median
    rows = {};
    for a = 1:numel(axNames)
        oth = setdiff(1:numel(axNames), a);
        line = find(all(abs(X(:, oth) - X(iRef, oth)) < 1e-9, 2));
        [xs, o] = sort(X(line, a));  line = line(o);
        k = find(line == iRef);
        lo = line(max(k-1, 1));  hi = line(min(k+1, numel(line)));
        if lo == hi, continue, end
        dx = X(hi, a) - X(lo, a);
        for r = 1:size(R, 1), for p = 1:numel(params), for m = 1:2
            sl = (V(:, hi, r, p, m) - V(:, lo, r, p, m)) / dx;
            ref = V(:, iRef, r, p, m);
            if ~any(isfinite(sl)), continue, end
            rows(end+1, :) = {axNames{a}, R{r,1}, params{p}, sums{m}, pct(sl, 50), pct(100 * sl ./ ref, 50), ...
                X(lo, a), X(hi, a)}; %#ok<AGROW>
        end, end, end
        if isempty(xs), continue, end
    end
    T = cell2table(rows, 'VariableNames', {'axis','region','param','summary','slope','slopePctOfRef','from','to'});
end

%% ===================== figures =====================
function C = colors()
    C.ink = [11 11 11]/255;  C.ink2 = [82 81 78]/255;  C.grid = [0.88 0.88 0.87];
    C.roi = [0.13 0.33 0.62];  C.vox = [0.85 0.45 0.10];
end

function [f, H, W] = newFigure(W, H, titleText)
    C = colors();
    f = figure('Visible', 'off', 'Color', 'w', 'Units', 'pixels', 'Position', [0 0 W H]);
    f.Renderer = 'painters';
    annotation(f, 'textbox', [0 (H-38)/H 1 34/H], 'String', titleText, 'Interpreter', 'none', ...
        'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'FontSize', 13, 'Color', C.ink);
end

function labelsRowsCols(f, rowNames, colNames, x0, y0top, pw, ph, gapX, gapY, W, hdr)
    % row and column labels as text in their own axes, at fixed positions; column headers hdr px above
    % the panels (default 12)
    if nargin < 11, hdr = 12; end
    C = colors();
    ax = axes(f, 'Units', 'pixels', 'Position', [0 0 W y0top + hdr + 20], 'XLim', [0 W], 'YLim', [0 y0top + hdr + 20], 'Visible', 'off');
    for c = 1:numel(colNames)
        text(ax, x0 + (c-1)*(pw + gapX) + pw/2, y0top + hdr, colNames{c}, 'HorizontalAlignment', 'center', ...
            'FontSize', 11, 'Color', C.ink, 'Interpreter', 'none');
    end
    for r = 1:numel(rowNames)
        text(ax, x0 - 62, y0top - (r-1)*(ph + gapY) - ph/2, rowNames{r}, 'HorizontalAlignment', 'right', ...
            'FontSize', 11, 'Color', C.ink, 'Interpreter', 'none');
    end
end

function drawLines(V, Dl, x, axName, iRef, R, params, regs, subj, name, ref, file)
    % one axis: per region (row) and parameter (column), the change against the reference (%) vs the
    % setting: ROI fit (blue) and voxel median (orange); median line, IQR band, each subject faint
    C = colors();
    [xs, o] = sort(x);  nR = numel(regs);  nP = numel(params);
    pw = 300;  ph = 190;  gapX = 70;  gapY = 70;  x0 = 140;  top = 145;
    W = x0 + nP*pw + (nP-1)*gapX + 40;  H = top + nR*ph + (nR-1)*gapY + 70;
    f = newFigure(W, H, sprintf('Sensitivity sweep %s: change against %s vs %s (OEF, vCBV: percentage points; R2'', R2: 1/s); %d subject(s)', name, ref, axName, numel(subj)));
    kax = axes(f, 'Units', 'pixels', 'Position', [x0 H-88 W-x0-40 30], 'XLim', [0 1], 'YLim', [0 1], 'Visible', 'off');  hold(kax, 'on');
    keyItem(kax, 0.00, C.roi, 'ROI fit: median, IQR (dotted), subjects');
    keyItem(kax, 0.36, C.vox, 'voxel median: median, IQR (dotted), subjects');
    plot(kax, [0.70 0.73], [0.75 0.75], '--', 'Color', C.ink2);
    text(kax, 0.74, 0.75, sprintf('reference (%s)', ref), 'FontSize', 9.5, 'Color', C.ink2, 'Interpreter', 'none');
    plot(kax, 0.715, 0.2, 'x', 'Color', [0.55 0.55 0.55], 'MarkerSize', 7, 'LineWidth', 1.2);
    text(kax, 0.74, 0.2, 'no finite value (no subject)', 'FontSize', 9.5, 'Color', C.ink2, 'Interpreter', 'none');
    y0top = H - top;
    for r = 1:nR
        for p = 1:nP
            ax = axes(f, 'Units', 'pixels', 'Position', [x0 + (p-1)*(pw + gapX), y0top - r*ph - (r-1)*gapY, pw, ph]);  hold(ax, 'on');
            yy = [];
            for m = [2 1]                                       % voxel median below, ROI fit on top
                Y = squeeze(Dl(:, o, regs(r), p, m));  if isvector(Y), Y = reshape(Y, [], numel(xs)); end
                yy = [yy; Y(isfinite(Y))]; %#ok<AGROW>
                col = C.roi;  if m == 2, col = C.vox; end
                drawBand(ax, xs, Y, col);
            end
            yy = [yy; 0];  pad = 0.08 * (max(yy) - min(yy));  if pad == 0, pad = 1e-3; end
            set(ax, 'XLim', [min(xs) max(xs)] + [-0.03 0.03]*max(max(xs)-min(xs), eps), 'YLim', [min(yy)-pad, max(yy)+pad], ...
                'TickDir', 'out', 'Box', 'off', 'FontSize', 9, 'XColor', C.ink2, 'YColor', C.ink2);
            plot(ax, ax.XLim, [0 0], '-', 'Color', C.ink2, 'LineWidth', 0.6);
            plot(ax, x(iRef)*[1 1], ax.YLim, '--', 'Color', C.ink2, 'LineWidth', 0.8);
            markNoValue(ax, xs, squeeze(V(:, o, regs(r), p, :)));
            if r == nR, xlabel(ax, axName, 'Interpreter', 'none'); end
            if p == 1, ylabel(ax, 'change'); end
            refNote(ax, V(:, iRef, regs(r), p, :));
        end
    end
    labelsRowsCols(f, R(regs, 1), withUnits(params), x0, y0top, pw, ph, gapX, gapY, W, 34);
    print(f, file, '-dpng', '-r200');  close(f);
end

function c = withUnits(params)
    u = struct('OEF', 'OEF (%)', 'R2P', 'R2'' (1/s)', 'vCBV', 'vCBV (%)', 'R2', 'R2 (1/s)');
    c = cellfun(@(p) u.(p), params, 'UniformOutput', false);
end

function t = valueStr(v)
    if ~isfinite(v), t = '-'; elseif abs(v) >= 1, t = sprintf('%.1f', v); else, t = sprintf('%.3f', v); end
end

function refNote(ax, Vr)
    % the reference value (median over subjects) of each summary, just above the panel (outside it)
    C = colors();
    Vr = reshape(Vr, size(Vr, 1), []);
    t = sprintf('reference: ROI fit %s, voxel median %s', valueStr(median(Vr(:,1), 'omitnan')), valueStr(median(Vr(:,end), 'omitnan')));
    text(ax, 0, 1.015, t, 'Units', 'normalized', 'FontSize', 8, 'Color', C.ink2, 'VerticalAlignment', 'bottom', ...
        'HorizontalAlignment', 'left', 'Interpreter', 'none', 'Clipping', 'off');
end

function markNoValue(ax, xs, Y)
    % a grey x on the zero line where no subject has a finite value in either summary
    % (Y: subjects x settings [x summaries])
    Y = reshape(Y, size(Y, 1), numel(xs), []);
    none = ~any(any(isfinite(Y), 1), 3);
    if any(none), plot(ax, xs(none), zeros(1, nnz(none)), 'x', 'Color', [0.55 0.55 0.55], 'MarkerSize', 8, 'LineWidth', 1.2); end
end

function keyItem(ax, x, col, label)
    % median (thick), IQR (dotted), a subject (light): no transparency (painters, cluster figure rules)
    C = colors();
    plot(ax, x + [0 0.03], [0.85 0.85], ':', 'Color', col, 'LineWidth', 1);
    plot(ax, x + [0 0.03], [0.15 0.15], '-', 'Color', light(col), 'LineWidth', 0.7);
    plot(ax, x + [0 0.03], [0.5 0.5], '-', 'Color', col, 'LineWidth', 1.8);
    text(ax, x + 0.037, 0.5, label, 'FontSize', 9.5, 'Color', C.ink2, 'Interpreter', 'none');
end

function drawBand(ax, xs, Y, col)
    % each subject (light line), the interquartile range (dotted) and the median (thick, markers)
    for s = 1:size(Y, 1), plot(ax, xs, Y(s, :), '-', 'Color', light(col), 'LineWidth', 0.6); end
    if size(Y, 1) >= 3
        plot(ax, xs, pctCols(Y, 25), ':', 'Color', col, 'LineWidth', 1);
        plot(ax, xs, pctCols(Y, 75), ':', 'Color', col, 'LineWidth', 1);
    end
    plot(ax, xs, pctCols(Y, 50), '-o', 'Color', col, 'LineWidth', 1.8, 'MarkerSize', 3.5, 'MarkerFaceColor', col);
end

function c = light(col)
    c = 0.35*col + 0.65;
end

function drawHeat(Dl, Vm, X, axNames, iRef, R, params, regs, summary, name, ref, file)
    % two axes: per region (row) and parameter (column), the median over subjects of the change
    % against the reference (%), one cell per grid point; the reference outlined; values written in
    % the cells. One colour scale per parameter (symmetric, blue = lower, red = higher).
    C = colors();
    xv = unique(X(:,1));  yv = unique(X(:,2));  nR = numel(regs);  nP = numel(params);
    cell_ = max(18, min(40, floor(300 / max(numel(xv), numel(yv)))));
    pw = cell_*numel(xv);  ph = cell_*numel(yv);  gapX = 90;  gapY = 60;  x0 = 150;  top = 190;
    W = x0 + nP*pw + (nP-1)*gapX + 60;  H = top + nR*ph + (nR-1)*gapY + 80;
    lab = 'ROI fit';  if strcmp(summary, 'vox'), lab = 'voxel median'; end
    f = newFigure(W, H, sprintf('Sensitivity sweep %s (%s): median change against %s (OEF, vCBV: percentage points; R2'', R2: 1/s)', name, lab, ref));
    cmap = divergingMap(129);
    y0top = H - top;
    for p = 1:nP
        Mx = squeeze(median(Dl(:, :, regs, p), 1, 'omitnan'));  if isvector(Mx), Mx = Mx(:); end
        L = max([abs(Mx(isfinite(Mx))); eps]);            % this parameter's colour limit
        fmt = sprintf('%%.%df', max(0, 1 - floor(log10(L))));   % 2 significant digits of the largest change
        for r = 1:nR
            Z = nan(numel(yv), numel(xv));
            for k = 1:size(X, 1)
                Z(yv == X(k,2), xv == X(k,1)) = Mx(k, r);
            end
            ax = axes(f, 'Units', 'pixels', 'Position', [x0 + (p-1)*(pw + gapX), y0top - r*ph - (r-1)*gapY, pw, ph]);  hold(ax, 'on');
            img = ones(numel(yv), numel(xv), 3);
            for i = 1:numel(yv), for j = 1:numel(xv)
                if isfinite(Z(i,j)), img(i,j,:) = cmap(round((Z(i,j)/L + 1)/2*(size(cmap,1)-1)) + 1, :); end
            end, end
            image(ax, 'XData', 1:numel(xv), 'YData', 1:numel(yv), 'CData', img);
            if numel(xv) <= 12 && numel(yv) <= 12
                for i = 1:numel(yv), for j = 1:numel(xv)
                    if isfinite(Z(i,j))
                        tc = C.ink;  if abs(Z(i,j)) > 0.6*L, tc = [1 1 1]; end
                        text(ax, j, i, sprintf(fmt, Z(i,j)), 'HorizontalAlignment', 'center', 'FontSize', 7, 'Color', tc);
                    end
                end, end
            end
            for i = 1:numel(yv), for j = 1:numel(xv)          % grid points without any finite value
                if ~isfinite(Z(i,j)), plot(ax, j, i, 'x', 'Color', [0.55 0.55 0.55], 'MarkerSize', 8, 'LineWidth', 1.2); end
            end, end
            jr = find(xv == X(iRef,1));  ir = find(yv == X(iRef,2));
            plot(ax, jr + [-0.5 0.5 0.5 -0.5 -0.5], ir + [-0.5 -0.5 0.5 0.5 -0.5], '-', 'Color', C.ink, 'LineWidth', 1.6);
            set(ax, 'XLim', [0.5 numel(xv)+0.5], 'YLim', [0.5 numel(yv)+0.5], 'YDir', 'normal', 'TickDir', 'out', ...
                'XTick', 1:numel(xv), 'XTickLabel', compose('%g', xv), 'YTick', 1:numel(yv), 'YTickLabel', compose('%g', yv), ...
                'FontSize', 8, 'XColor', C.ink2, 'YColor', C.ink2, 'Box', 'on');
            if r == nR, xlabel(ax, axNames{1}, 'Interpreter', 'none'); end
            if p == 1, ylabel(ax, axNames{2}, 'Interpreter', 'none'); end
            rv = median(Vm(:, iRef, regs(r), p), 'omitnan');           % the reference value, above the panel
            text(ax, 0.5, numel(yv) + 0.62, sprintf('reference %s', valueStr(rv)), 'FontSize', 8, 'Color', C.ink2, ...
                'VerticalAlignment', 'bottom', 'Interpreter', 'none');
        end
        % this parameter's colour scale, above its column
        cax = axes(f, 'Units', 'pixels', 'Position', [x0 + (p-1)*(pw + gapX), y0top + 42, pw, 10]);
        image(cax, 'XData', [-L L], 'YData', [0 1], 'CData', reshape(cmap, 1, [], 3));
        set(cax, 'XLim', [-L L], 'YLim', [0 1], 'YTick', [], 'TickDir', 'out', 'FontSize', 8, 'XColor', C.ink2, 'Box', 'off');
    end
    labelsRowsCols(f, R(regs, 1), withUnits(params), x0, y0top, pw, ph, gapX, gapY, W, 86);
    print(f, file, '-dpng', '-r200');  close(f);
end

function drawSlices(V, Dl, X, axNames, iRef, R, params, regs, subj, name, ref, file)
    % two axes: the line through the reference along each axis (the other at the reference), as in
    % the one-axis figure; rows: axis x region
    C = colors();
    nP = numel(params);  rowsA = {};  rowsR = [];
    for a = 1:2, for r = regs, rowsA{end+1} = a; rowsR(end+1) = r; end, end %#ok<AGROW>
    nRow = numel(rowsR);
    pw = 300;  ph = 170;  gapX = 70;  gapY = 70;  x0 = 170;  top = 145;
    W = x0 + nP*pw + (nP-1)*gapX + 40;  H = top + nRow*ph + (nRow-1)*gapY + 70;
    f = newFigure(W, H, sprintf('Sensitivity sweep %s: slices through %s, change (OEF, vCBV: percentage points; R2'', R2: 1/s); %d subject(s)', name, ref, numel(subj)));
    kax = axes(f, 'Units', 'pixels', 'Position', [x0 H-88 W-x0-40 30], 'XLim', [0 1], 'YLim', [0 1], 'Visible', 'off');  hold(kax, 'on');
    keyItem(kax, 0.00, C.roi, 'ROI fit: median, IQR (dotted), subjects');
    keyItem(kax, 0.36, C.vox, 'voxel median: median, IQR (dotted), subjects');
    y0top = H - top;
    names = cell(1, nRow);
    for k = 1:nRow
        a = rowsA{k};  r = rowsR(k);  b = 3 - a;
        line = find(abs(X(:, b) - X(iRef, b)) < 1e-9);
        [xs, o] = sort(X(line, a));  line = line(o);
        names{k} = sprintf('%s\n(%s = %g)', R{r,1}, axNames{b}, X(iRef, b));
        for p = 1:nP
            ax = axes(f, 'Units', 'pixels', 'Position', [x0 + (p-1)*(pw + gapX), y0top - k*ph - (k-1)*gapY, pw, ph]);  hold(ax, 'on');
            yy = [];
            for m = [2 1]
                Y = squeeze(Dl(:, line, r, p, m));  if isvector(Y), Y = reshape(Y, [], numel(xs)); end
                yy = [yy; Y(isfinite(Y))]; %#ok<AGROW>
                col = C.roi;  if m == 2, col = C.vox; end
                drawBand(ax, xs, Y, col);
            end
            yy = [yy; 0];  pad = 0.08 * (max(yy) - min(yy));  if pad == 0, pad = 1e-3; end
            set(ax, 'XLim', [min(xs) max(xs)] + [-0.03 0.03]*max(max(xs)-min(xs), eps), 'YLim', [min(yy)-pad, max(yy)+pad], ...
                'TickDir', 'out', 'Box', 'off', 'FontSize', 9, 'XColor', C.ink2, 'YColor', C.ink2);
            plot(ax, ax.XLim, [0 0], '-', 'Color', C.ink2, 'LineWidth', 0.6);
            plot(ax, X(iRef, a)*[1 1], ax.YLim, '--', 'Color', C.ink2, 'LineWidth', 0.8);
            markNoValue(ax, xs, squeeze(V(:, line, r, p, :)));
            xlabel(ax, axNames{a}, 'Interpreter', 'none');
            if p == 1, ylabel(ax, 'change'); end
            refNote(ax, V(:, iRef, r, p, :));
        end
    end
    labelsRowsCols(f, names, withUnits(params), x0, y0top, pw, ph, gapX, gapY, W, 34);
    print(f, file, '-dpng', '-r200');  close(f);
end

function m = divergingMap(n)
    % blue - white - red
    t = linspace(-1, 1, n)';
    b = [0.13 0.33 0.62];  r = [0.70 0.16 0.15];
    m = ones(n, 3);
    neg = t < 0;  m(neg, :) = 1 - (-t(neg)) .* (1 - b);
    pos = t > 0;  m(pos, :) = 1 - t(pos) .* (1 - r);
end

%% ===================== helpers =====================
function v = pct(x, p)
    x = x(isfinite(x));
    if isempty(x), v = NaN; else, v = prctile(x, p); end
end

function v = pctCols(Y, p)
    v = nan(size(Y, 2), 1);
    for j = 1:size(Y, 2), v(j) = pct(Y(:, j), p); end
end

function E = readEnv(f)
    E = struct();
    L = strtrim(splitlines(fileread(f)));
    for i = 1:numel(L)
        k = strfind(L{i}, '=');
        if isempty(k), continue, end
        E.(strtrim(L{i}(1:k(1)-1))) = strtrim(L{i}(k(1)+1:end));
    end
end

function P = readPlan(f)
    L = splitlines(strtrim(fileread(f)));  L = L(2:end);
    P.cond = cell(numel(L),1);  P.tag = cell(numel(L),1);
    for i = 1:numel(L), p = strsplit(L{i}, sprintf('\t')); P.cond{i} = p{1}; P.tag{i} = p{2}; end
end

function writeText(f, t)
    fid = fopen(f, 'w');  assert(fid > 0, 'Cannot write %s', f);  fprintf(fid, '%s', t);  fclose(fid);
end
