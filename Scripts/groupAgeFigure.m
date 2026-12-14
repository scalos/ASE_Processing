function f = groupAgeFigure(groupDir, opts)
% groupAgeFigure  One ROI value against age per panel, from a group statistics run
% (aseGroupStats.sh: tables/group_ROI_long.csv and group_ROI_Stats.csv, group_manifest.json).
% Colour and marker shape follow the run's plot settings (group.colourBy, group.markerBy), one per
% level in sorted order; opts.colourBy / opts.markerBy replace them ("" = one colour / circles).
% Lines: the group model (value ~ 1 + the run's covariates), drawn at the mean of the other
% covariates, and, dashed, the same model on the run's group.subsetLine subjects (inSubset; off when
% the run has none). Each panel gives the slopes per decade and the group model's uncorrected p.
%
%   groupAgeFigure('<allSubjDir>/group_stats/<run>', stat="OEF", ...
%       rois=["ctx-lh-caudalanteriorcingulate" "ctx-rh-caudalanteriorcingulate"], out="docs/figures/group/x.png")
    arguments
        groupDir {mustBeTextScalar}
        opts.stat string = "OEF"
        opts.rois string = ["ctx-lh-caudalanteriorcingulate", "ctx-rh-caudalanteriorcingulate", ...
                            "ctx-rh-rostralanteriorcingulate", "ctx-lh-superiorfrontal", ...
                            "ctx-rh-superiorfrontal", "ctx-lh-precuneus"]
        opts.colourBy string = missing          % missing: the run's group.colourBy
        opts.markerBy string = missing          % missing: the run's group.markerBy
        opts.statLabel string = ""
        opts.nCols (1,1) double = 3
        opts.out string = ""
    end
    manFile = fullfile(groupDir, 'group_manifest.json');
    assert(isfile(manFile), 'No group_manifest.json in %s (runs before 2026-12-14: run aseGroupStats.sh again).', groupDir);
    man = jsondecode(fileread(manFile));
    L = readtable(fullfile(groupDir, 'tables', 'group_ROI_long.csv'), 'TextType', 'string', 'Delimiter', ',');
    S = readtable(fullfile(groupDir, 'tables', 'group_ROI_Stats.csv'), 'TextType', 'string', 'Delimiter', ',');
    L = L(L.stat == opts.stat & isfinite(L.value), :);
    lab = opts.statLabel;  if lab == "", lab = opts.stat; end
    plotSet = struct('colourBy', "", 'markerBy', "", 'subsetLine', "");
    if isfield(man, 'plot'), plotSet = man.plot; end
    if ismissing(opts.colourBy), opts.colourBy = string(plotSet.colourBy); end
    if ismissing(opts.markerBy), opts.markerBy = string(plotSet.markerBy); end
    covs = string(man.settings.covariates);  cats = string(man.settings.categorical);
    assert(any(covs == "age"), 'The model of this run has no age covariate (covariates: %s).', strjoin(covs, ', '));
    [cLv, cIdx] = levelsOf(L, opts.colourBy);
    [mLv, mIdx] = levelsOf(L, opts.markerBy);
    hasSub = ismember("inSubset", string(L.Properties.VariableNames)) && strlength(string(plotSet.subsetLine)) > 0;

    col = [0.11 0.62 0.47; 0.85 0.37 0.01; 0.46 0.44 0.70; 0.91 0.16 0.54; 0.40 0.65 0.12; 0.90 0.67 0.01];
    mk  = ["o", "s", "^", "d", "v", "p"];
    nR = numel(opts.rois);  nC = min(opts.nCols, nR);  nRow = ceil(nR / nC);
    f = figure('Color', 'w', 'Units', 'centimeters', 'Position', [2 2 7.2 * nC + 1 6.4 * nRow + 2.2]);
    tl = tiledlayout(f, nRow, nC, 'TileSpacing', 'compact', 'Padding', 'compact');

    yAll = L.value(ismember(L.roi, opts.rois));
    pad = 0.06 * (max(yAll) - min(yAll));
    yl = [min(yAll) - pad, max(yAll) + 4.5 * pad];  % shared bounds; room for the slope text
    xl = [min(L.age) - 3, max(L.age) + 3];
    for k = 1:nR
        ax = nexttile(tl);  hold(ax, 'on');
        r = L.roi == opts.rois(k);
        for c = 1:numel(cLv)
            for m = 1:numel(mLv)
                sel = r & cIdx == c & mIdx == m;
                scatter(ax, L.age(sel), L.value(sel), 28, col(mod(c - 1, size(col, 1)) + 1, :), ...
                    mk(mod(m - 1, numel(mk)) + 1), 'filled', 'MarkerFaceAlpha', 0.75);
            end
        end
        % the group model, and the same model on the subset line's subjects, at the other covariates' mean
        [bAll, ok, xMean] = ageFit(L(r, :), covs, cats);
        if ok, plot(ax, xl, bAll(1) + bAll(2) * xl + xMean, '-', 'Color', [0.08 0.07 0.06], 'LineWidth', 1.6); end
        ok1 = false;
        if hasSub
            m1 = r & L.inSubset == 1;
            [b1, ok1, xMean1] = ageFit(L(m1, :), covs, cats);
            if ok1
                xx = [min(L.age(m1)), max(L.age(m1))];
                plot(ax, xx, b1(1) + b1(2) * xx + xMean1, '--', 'Color', [0.33 0.33 0.33], 'LineWidth', 1.6);
            end
        end
        p = NaN;  row = S.Row == opts.rois(k);
        if any(row), p = S.(opts.stat + "_age_p")(row); end
        txt = sprintf('all: %+.3g/decade, p = %.3f', 10 * bAll(2), p);
        if ok1, txt = txt + "\newline" + sprintf('%s: %+.3g/decade', string(plotSet.subsetLine), 10 * b1(2)); end
        text(ax, xl(1) + 1, yl(2), txt, 'VerticalAlignment', 'top', 'FontSize', 8, 'Interpreter', 'tex');
        xlim(ax, xl);  ylim(ax, yl);
        grid(ax, 'on');  ax.GridAlpha = 0.12;  box(ax, 'off');  ax.FontSize = 9;
        title(ax, prettyRoi(opts.rois(k)), 'FontWeight', 'bold', 'FontSize', 10);
        xlabel(ax, 'age (years)');  ylabel(ax, lab);
    end
    % the key (colours, markers, lines) goes in the caption of the page that shows the figure
    key = strings(0,1);
    if opts.colourBy ~= "", key(end+1) = "colour: " + opts.colourBy + " (" + strjoin(cLv, ", ") + ")"; end
    if opts.markerBy ~= "", key(end+1) = "marker: " + opts.markerBy + " (" + strjoin(mLv, ", ") + ")"; end
    if ~isempty(key), fprintf('%s\n', strjoin(key, "; ")); end
    title(tl, sprintf('%s against age, %d subjects', lab, numel(unique(L.subject))), 'FontSize', 10, 'FontWeight', 'bold');
    if opts.out ~= ""
        d = fileparts(opts.out);  if d ~= "" && ~isfolder(d), mkdir(d); end
        exportgraphics(f, opts.out, 'Resolution', 250);
    end
end

function [lv, idx] = levelsOf(L, colName)
% sorted levels of a long-table column as text (numbers in numeric order) and each row's level index;
% one level without a column
    if colName == "", lv = "";  idx = ones(height(L), 1);  return; end
    assert(ismember(colName, string(L.Properties.VariableNames)), ...
        'Column "%s" is not in group_ROI_long.csv (rerun aseGroupStats.sh with it as colourBy / markerBy).', colName);
    x = L.(colName);
    if isnumeric(x), u = unique(x(~isnan(x)));  lv = string(u);  [~, idx] = ismember(x, u);
    else, x = string(x);  lv = unique(x(~ismissing(x)));  [~, idx] = ismember(x, lv); end
    lv = lv(:).';
end

function [b, ok, offset] = ageFit(T, covs, cats)
% least squares, value ~ 1 + the run's covariates (categorical ones as 0/1 columns per non-reference
% level); b(1:2) = intercept and age slope; offset: the other columns' contribution at their mean
    X = [ones(height(T), 1), T.age];
    for c = covs(covs ~= "age")
        x = T.(c);
        if ismember(c, cats) || ~isnumeric(x)
            x = string(x);  lv = unique(x(~ismissing(x)));
            for v = lv(2:end).', X(:, end + 1) = double(x == v); end %#ok<AGROW>
        else
            X(:, end + 1) = x; %#ok<AGROW>
        end
    end
    X = X(:, [true, true, any(X(:, 3:end) ~= X(1, 3:end), 1)]);   % drop columns constant in this subset
    ok = height(T) >= size(X, 2) + 3 && numel(unique(T.age)) >= 3;
    b = NaN(size(X, 2), 1);  offset = 0;
    if ok, b = pinv(X) * T.value;  offset = mean(X(:, 3:end), 1) * b(3:end); end
end

function s = prettyRoi(r)
    s = replace(r, ["ctx-lh-", "ctx-rh-", "wm-lh-", "wm-rh-", "Left-", "Right-"], ...
        ["L ", "R ", "L WM ", "R WM ", "L ", "R "]);
    s = replace(s, ["caudalanteriorcingulate", "rostralanteriorcingulate", "posteriorcingulate", ...
        "isthmuscingulate", "superiorfrontal", "lateraloccipital"], ...
        ["caudal anterior cingulate", "rostral anterior cingulate", "posterior cingulate", ...
        "isthmus cingulate", "superior frontal", "lateral occipital"]);
end
