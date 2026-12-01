function roiVsVoxelFigure(reportDir, opts)
% roiVsVoxelFigure  ROI fit vs voxel median of OEF, R2, R2', vCBV per subject and region, from a
% motion comparison report (parameters.csv of Scripts/motionComparisonReport.m).
%
%   roiVsVoxelFigure('<sweep>/report')                       % reference condition
%   roiVsVoxelFigure('<sweep>/report', 'condition', "MC")
%
% roiFit: fit of the region's averaged signal (ROI membership >= 25% of a voxel, weighted by
% occupancy); voxelMedian: median of the parameter map over voxels at least half covered by the
% region. Writes <reportDir>/roi_vs_voxel[_<condition>].png. Plain axes, plot and text only.
    arguments
        reportDir (1,:) char
        opts.condition string = ""
    end
    P = readtable(fullfile(reportDir, 'parameters.csv'), 'TextType', 'string');
    cond = opts.condition;
    if cond == ""                                       % the reference: the condition with no change
        c = unique(P.condition, 'stable');
        z = arrayfun(@(x) all(P.change(P.condition == x) == 0 | isnan(P.change(P.condition == x))), c);
        cond = c(find(z, 1));  if isempty(cond), cond = c(1); end
    end
    P = P(P.condition == cond, :);
    subj = unique(P.subject, 'stable');  nS = numel(subj);
    regs = ["WM","GM","BS"];  params = ["OEF","R2","R2P","vCBV"];
    plab = ["OEF", "R2 (1/s)", "R2' (1/s)", "vCBV"];
    col = [31 119 180; 214 39 40; 44 160 44; 148 103 189; 255 127 14; 140 86 75] / 255;
    C.ink = [11 11 11]/255;  C.ink2 = [82 81 78]/255;  C.grid = [0.88 0.88 0.87];
    pw = 520;  ph = 330;  gx = 90;  gy = 110;  left = 90;  top = 150;  bot = 50;
    W = left + 2*pw + gx + 40;  H = top + 2*ph + gy + bot;
    f = figure('Visible', 'off', 'Color', 'w', 'Units', 'pixels', 'Position', [0 0 W H]);
    f.Renderer = 'painters';
    annotation(f, 'textbox', [0 (H-45)/H 1 40/H], 'String', sprintf('ROI fit vs voxel median (condition %s)', cond), ...
        'Interpreter', 'none', 'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'FontSize', 15, 'Color', C.ink);
    % key (hand-drawn): subjects by colour; filled = ROI fit, open = voxel median
    kax = axes(f, 'Units', 'pixels', 'Position', [left H-115 W-left-40 50], 'XLim', [0 W-left-40], 'YLim', [0 2], 'Visible', 'off');
    hold(kax, 'on');  x = 0;
    for k = 1:nS
        plot(kax, x + 8, 1.5, 'o', 'MarkerSize', 8, 'MarkerFaceColor', col(k,:), 'MarkerEdgeColor', col(k,:));
        text(kax, x + 20, 1.5, char(subj(k)), 'FontSize', 11, 'Color', C.ink, 'VerticalAlignment', 'middle', 'Interpreter', 'none');
        x = x + 40 + 9.5*strlength(subj(k));
    end
    plot(kax, 8, 0.5, 'o', 'MarkerSize', 8, 'MarkerFaceColor', C.ink2, 'MarkerEdgeColor', C.ink2);
    text(kax, 20, 0.5, 'ROI fit (region''s averaged signal)', 'FontSize', 10.5, 'Color', C.ink2, 'VerticalAlignment', 'middle');
    plot(kax, 330, 0.5, 's', 'MarkerSize', 8, 'MarkerFaceColor', 'w', 'MarkerEdgeColor', C.ink2, 'LineWidth', 1.25);
    text(kax, 342, 0.5, 'voxel median (labels: voxel median vs ROI fit)', 'FontSize', 10.5, 'Color', C.ink2, 'VerticalAlignment', 'middle');
    for pi_ = 1:numel(params)
        r0 = floor((pi_-1)/2);  c0 = mod(pi_-1, 2);
        ax = axes(f, 'Units', 'pixels', 'Position', [left + c0*(pw+gx), H - top - (r0+1)*ph - r0*gy, pw, ph]);
        hold(ax, 'on');
        V = nan(numel(regs), nS, 2);
        for g = 1:numel(regs)
            for k = 1:nS
                sel = P.subject == subj(k) & P.region == regs(g) & P.parameter == params(pi_);
                a = P.value(sel & P.source == "roiFit");  b = P.value(sel & P.source == "voxelMedian");
                if ~isempty(a), V(g,k,1) = a(1); end
                if ~isempty(b), V(g,k,2) = b(1); end
            end
        end
        lo = min(V(:), [], 'omitnan');  hi = max(V(:), [], 'omitnan');  pad = 0.12*(hi - lo + eps);
        set(ax, 'XLim', [0.5 numel(regs)+0.5], 'YLim', [lo - pad, hi + 2*pad]);
        for t = ax.YTick, plot(ax, [0.5 numel(regs)+0.5], [t t], '-', 'Color', C.grid, 'LineWidth', 0.5); end
        for g = 1:numel(regs)
            for k = 1:nS
                xk = g + 0.5*((k - (nS+1)/2) / max(nS, 1));
                a = V(g,k,1);  b = V(g,k,2);
                if isfinite(a) && isfinite(b), plot(ax, [xk xk], [a b], '-', 'Color', col(k,:), 'LineWidth', 1.25); end
                plot(ax, xk, a, 'o', 'MarkerSize', 8, 'MarkerFaceColor', col(k,:), 'MarkerEdgeColor', col(k,:));
                plot(ax, xk, b, 's', 'MarkerSize', 8, 'MarkerFaceColor', 'w', 'MarkerEdgeColor', col(k,:), 'LineWidth', 1.25);
                if isfinite(a) && isfinite(b)
                    text(ax, xk, max(a,b) + 0.35*pad, sprintf('%+.0f%%', 100*(b/a - 1)), 'HorizontalAlignment', 'center', ...
                        'VerticalAlignment', 'bottom', 'FontSize', 8.5, 'Color', col(k,:));
                end
            end
            text(ax, g, lo - pad, regs(g), 'HorizontalAlignment', 'center', 'VerticalAlignment', 'top', ...
                'FontSize', 11, 'Color', C.ink, 'Clipping', 'off');
        end
        set(ax, 'XTick', [], 'TickDir', 'out', 'Box', 'off', 'FontSize', 10, 'XColor', 'none', 'YColor', C.ink2, 'Layer', 'top');
        ylabel(ax, plab(pi_), 'Interpreter', 'none');
    end
    name = 'roi_vs_voxel.png';  if opts.condition ~= "", name = sprintf('roi_vs_voxel_%s.png', cond); end
    exportgraphics(f, fullfile(reportDir, name), 'Resolution', 300);  close(f);
    fprintf('wrote %s\n', fullfile(reportDir, name));
end
