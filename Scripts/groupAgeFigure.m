function f = groupAgeFigure(groupDir, opts)
% groupAgeFigure  One ROI value against age per panel, from a group statistics run
% (aseGroupStats.sh: group_ROI_long.csv and group_ROI_Stats.csv). Sites in colour (subject ID
% prefix, e.g. bch / mdh), sex by marker. Lines: the group model's age slope (value ~ 1 + age + sex,
% drawn at the subjects' mean sex) and the same model within the first site only, which separates
% age from site when the sites' ages do not overlap. Each panel gives both slopes per decade and the
% group model's uncorrected p.
%
%   groupAgeFigure('<allSubjDir>/group_stats/20261210_131325_finalQuality', stat="OEF", ...
%       rois=["ctx-lh-caudalanteriorcingulate" "ctx-rh-caudalanteriorcingulate"], out="docs/figures/group/x.png")
    arguments
        groupDir {mustBeTextScalar}
        opts.stat string = "OEF"
        opts.rois string = ["ctx-lh-caudalanteriorcingulate", "ctx-rh-caudalanteriorcingulate", ...
                            "ctx-rh-rostralanteriorcingulate", "ctx-lh-superiorfrontal", ...
                            "ctx-rh-superiorfrontal", "ctx-lh-precuneus"]
        opts.sites string = ["bch", "mdh"]        % first site: the within-site slope
        opts.sexLabels string = ["male", "female"] % sex codes 1, 2
        opts.statLabel string = ""
        opts.nCols (1,1) double = 3
        opts.out string = ""
    end
    td = fullfile(groupDir, 'tables');                     % group runs since 2026-12-14; older ones flat
    if ~isfile(fullfile(td, 'group_ROI_long.csv')), td = groupDir; end
    L = readtable(fullfile(td, 'group_ROI_long.csv'), 'TextType', 'string', 'Delimiter', ',');
    S = readtable(fullfile(td, 'group_ROI_Stats.csv'), 'TextType', 'string', 'Delimiter', ',');
    L = L(L.stat == opts.stat & isfinite(L.value), :);
    lab = opts.statLabel;  if lab == "", lab = opts.stat; end
    site = extractBefore(L.subject, 4);

    col = [0.16 0.42 0.70; 0.78 0.22 0.12];      % site colours
    mk  = ["o", "s"];                            % sex markers (codes 1, 2)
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
        for s = 1:numel(opts.sites)
            for x = 1:2
                m = r & site == opts.sites(s) & L.sex == x;
                scatter(ax, L.age(m), L.value(m), 28, col(s, :), mk(x), 'filled', 'MarkerFaceAlpha', 0.75);
            end
        end
        % group model and the first site alone (value ~ 1 + age + sex), drawn at the mean sex
        [bAll, ok] = ageFit(L.value(r), L.age(r), L.sex(r));
        m1 = r & site == opts.sites(1);
        [b1, ok1] = ageFit(L.value(m1), L.age(m1), L.sex(m1));
        if ok
            xx = xl;  plot(ax, xx, bAll(1) + bAll(2) * xx + bAll(3) * mean(L.sex(r) == 2), '-', 'Color', [0.08 0.07 0.06], 'LineWidth', 1.6);
        end
        if ok1
            xx = [min(L.age(m1)), max(L.age(m1))];
            plot(ax, xx, b1(1) + b1(2) * xx + b1(3) * mean(L.sex(m1) == 2), '--', 'Color', col(1, :), 'LineWidth', 1.6);
        end
        p = NaN;  row = S.Row == opts.rois(k);
        if any(row), p = S.(opts.stat + "_age_p")(row); end
        txt = sprintf('all: %+.3g/decade, p = %.3f', 10 * bAll(2), p);
        if ok1, txt = txt + "\newline" + sprintf('%s only: %+.3g/decade', opts.sites(1), 10 * b1(2)); end
        text(ax, xl(1) + 1, yl(2), txt, 'VerticalAlignment', 'top', 'FontSize', 8);
        xlim(ax, xl);  ylim(ax, yl);
        grid(ax, 'on');  ax.GridAlpha = 0.12;  box(ax, 'off');  ax.FontSize = 9;
        title(ax, prettyRoi(opts.rois(k)), 'FontWeight', 'bold', 'FontSize', 10);
        xlabel(ax, 'age (years)');  ylabel(ax, lab);
    end
    % the key (sites, sexes, lines) goes in the caption of the page that shows the figure
    title(tl, sprintf('%s against age, %d subjects', lab, numel(unique(L.subject))), 'FontSize', 10, 'FontWeight', 'bold');
    if opts.out ~= ""
        d = fileparts(opts.out);  if d ~= "" && ~isfolder(d), mkdir(d); end
        exportgraphics(f, opts.out, 'Resolution', 250);
    end
end

function [b, ok] = ageFit(y, age, sex)
% least squares, value ~ 1 + age + (sex == 2); the sex column dropped when only one sex is present
    X = [ones(numel(y), 1), age(:), double(sex(:) == 2)];
    if numel(unique(sex)) < 2, X(:, 3) = 0; end
    ok = numel(y) >= 5 && numel(unique(age)) >= 3;
    b = NaN(3, 1);
    if ok, b = pinv(X) * y(:); end
end

function s = prettyRoi(r)
    s = replace(r, ["ctx-lh-", "ctx-rh-", "wm-lh-", "wm-rh-", "Left-", "Right-"], ...
        ["L ", "R ", "L WM ", "R WM ", "L ", "R "]);
    s = replace(s, ["caudalanteriorcingulate", "rostralanteriorcingulate", "posteriorcingulate", ...
        "isthmuscingulate", "superiorfrontal", "lateraloccipital"], ...
        ["caudal anterior cingulate", "rostral anterior cingulate", "posterior cingulate", ...
        "isthmus cingulate", "superior frontal", "lateral occipital"]);
end
