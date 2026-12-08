function f = maskImErrFigure(cmpDir, opts)
% maskImErrFigure  Share of voxels each filter excludes per S0 decile (compareMaskImErr's
% brightness.csv): the production quality mask, An Lab's imErr < 30, and imErr normalized by
% signal (relErr) or by repetition noise (noiseErr) at the same pooled budget as imErr < 30.
% Median over subjects (lines) and interquartile range (bands); one panel per tissue.
%
%   maskImErrFigure('<calibration>/imErrCompare', out="docs/figures/quality/mask_vs_imerr_brightness.png")
    arguments
        cmpDir {mustBeTextScalar}
        opts.out string = ""
        opts.run string = "sw-s3-quality-w8-dB"
        opts.roles string = ["calib", "valid"]
        opts.tissues string = ["brain", "WM"]
    end
    T = readtable(fullfile(cmpDir, 'brightness.csv'), 'TextType', 'string');
    T = T(T.run == opts.run & ismember(T.role, opts.roles), :);
    nSubj = numel(unique(T.subject));
    fl   = ["mask", "imErr30", "relErr", "noiseErr"];
    name = ["quality mask", "imErr < 30", "imErr / S0", "imErr / \sigma"];
    col  = [0.08 0.07 0.06; 0.78 0.22 0.12; 0.16 0.42 0.70; 0.55 0.55 0.55];
    sty  = ["-", "-", "-", "--"];
    f = figure('Color', 'w', 'Units', 'centimeters', 'Position', [2 2 9.5 * numel(opts.tissues) + 3.2 9.5]);
    tl = tiledlayout(f, 1, numel(opts.tissues), 'TileSpacing', 'compact', 'Padding', 'compact');
    for k = 1:numel(opts.tissues)
        ax = nexttile(tl);  hold(ax, 'on');
        yEnd = NaN(1, numel(fl));
        for j = 1:numel(fl)
            q = NaN(10, 3);
            for d = 1:10
                x = 100 * T.excluded(T.tissue == opts.tissues(k) & T.filter == fl(j) & T.decile == d);
                q(d, :) = prctile(x(isfinite(x)), [25 50 75]);
            end
            fill(ax, [1:10, 10:-1:1], [q(:, 1); flipud(q(:, 3))].', col(j, :), 'FaceAlpha', 0.13, 'EdgeColor', 'none');
            plot(ax, 1:10, q(:, 2), sty(j), 'Color', col(j, :), 'LineWidth', 1.8);
            yEnd(j) = q(10, 2);
        end
        if k == numel(opts.tissues)            % direct labels at the right end (no legend), spaced apart
            [ys, o] = sort(yEnd);  gap = 5;
            for j = 2:numel(ys), ys(j) = max(ys(j), ys(j-1) + gap); end
            for j = 1:numel(o)
                text(ax, 10.3, ys(j), name(o(j)), 'Color', col(o(j), :), 'FontSize', 9, 'FontWeight', 'bold', ...
                    'VerticalAlignment', 'middle', 'Clipping', 'off');
            end
        end
        xlim(ax, [1 10]);  ylim(ax, [0 100]);  xticks(ax, 1:10);
        grid(ax, 'on');  ax.GridAlpha = 0.12;  box(ax, 'off');
        ax.FontSize = 9;
        title(ax, opts.tissues(k), 'FontWeight', 'bold', 'FontSize', 10);
        xlabel(ax, 'S0 decile within tissue (1 = dimmest)');
        ylabel(ax, '% of voxels excluded');
    end
    title(tl, sprintf('Excluded voxels by signal level (median and IQR over %d subjects, %s)', nSubj, ...
        erase(opts.run, "sw-s3-quality-w8-")), 'FontSize', 10);
    % make room for the direct labels on the right
    tl.Units = 'centimeters';  tl.OuterPosition(3) = tl.OuterPosition(3) - 2.6;
    if opts.out ~= "", exportgraphics(f, opts.out, 'Resolution', 250); end
end
