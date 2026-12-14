function T = roiFitVsMedianFigure(mirrorAse, opts)
% roiFitVsMedianFigure  ROI fit (fit of the region-averaged signal) against the median of the ROI's voxel
% fits, without and with the quality mask: one point per ROI and subject, the identity line, the median
% |gap| and the correlation. With the mask, both use the kept voxels only (ASE_fitting voxelMedianColumns).
% ROIs with at least minVox voxels (kept voxels, with the mask).
%
%   roiFitVsMedianFigure('mirror/ase', out="docs/figures/quality/roi_fit_vs_median_mask.png")
%   defaults: sweep s3b-mask-onoff, conditions maskOff and maskOn (production settings)
    arguments
        mirrorAse {mustBeTextScalar}
        opts.tagOff string = "sw-s3b-mask-onoff-maskOff"
        opts.tagOn string = "sw-s3b-mask-onoff-maskOn"
        opts.labelOff string = "no quality mask"
        opts.labelOn string = "quality mask (production)"
        opts.subjects string = strings(0,1)       % default: subjects with both runs
        opts.minVox (1,1) double = 20
        opts.out string = ""
    end
    P = {'OEF', 100, 'OEF (%)'; 'vCBV', 100, 'vCBV (%)'; 'R2P', 1, 'R2'' (s^{-1})'};
    A = loadTag(mirrorAse, opts.tagOff);  B = loadTag(mirrorAse, opts.tagOn);
    subs = intersect(string(A.keys), string(B.keys));
    if ~isempty(opts.subjects), subs = intersect(subs, opts.subjects); end
    assert(~isempty(subs), 'No subject with both %s and %s', opts.tagOff, opts.tagOn);
    runs = {A, B};  lab = [opts.labelOff, opts.labelOn];
    col = [0.55 0.55 0.55; 0.16 0.42 0.70];
    T = table();
    f = figure('Color', 'w', 'Units', 'centimeters', 'Position', [2 2 25 15]);
    tl = tiledlayout(f, 2, size(P, 1), 'TileSpacing', 'compact', 'Padding', 'compact');
    for j = 1:size(P, 1)
        xy = cell(1, 2);
        for c = 1:2
            x = [];  y = [];
            for s = reshape(subs, 1, [])
                Rm = runs{c};  R = Rm(char(s));
                n = R.nVox;
                if c == 2 && ismember('nVox_kept', R.Properties.VariableNames), n = R.nVox_kept; end
                k = isfinite(R.(P{j,1})) & isfinite(R.([P{j,1} '_med'])) & n >= opts.minVox;
                x = [x; R.([P{j,1} '_med'])(k) * P{j,2}];  y = [y; R.(P{j,1})(k) * P{j,2}]; %#ok<AGROW>
                T = [T; table(repmat(string(P{j,1}), nnz(k), 1), repmat(lab(c), nnz(k), 1), repmat(s, nnz(k), 1), ...
                    string(R.Row(k)), R.([P{j,1} '_med'])(k) * P{j,2}, R.(P{j,1})(k) * P{j,2}, n(k), ...
                    'VariableNames', {'parameter', 'mask', 'subject', 'roi', 'voxelMedian', 'roiFit', 'nVox'})]; %#ok<AGROW>
            end
            xy{c} = [x y];
        end
        allv = [xy{1}(:); xy{2}(:)];
        lim = prctile(allv, [0.5 99.5]);  lim = lim + [-1 1] * 0.04 * diff(lim);
        for c = 1:2
            ax = nexttile(tl, (c - 1) * size(P, 1) + j);  hold(ax, 'on');   % rows: mask off / on; columns: parameters
            d = xy{c};
            plot(ax, lim, lim, '-', 'Color', [0 0 0 0.6], 'LineWidth', 0.8);
            scatter(ax, d(:,1), d(:,2), 6, col(c,:), 'filled', 'MarkerFaceAlpha', 0.25, 'MarkerEdgeColor', 'none');
            g = abs(d(:,2) - d(:,1));
            r = corr(d(:,1), d(:,2), 'rows', 'complete');
            text(ax, 0.04, 0.96, sprintf('median abs. gap %.2f\nmedian gap (fit - median) %+.2f\nr = %.2f;  %d ROIs', ...
                median(g, 'omitnan'), median(d(:,2) - d(:,1), 'omitnan'), r, size(d, 1)), 'Units', 'normalized', ...
                'VerticalAlignment', 'top', 'FontSize', 8, 'Interpreter', 'none', 'BackgroundColor', [1 1 1 0.8], 'Margin', 1);
            axis(ax, 'square');  xlim(ax, lim);  ylim(ax, lim);
            grid(ax, 'on');  ax.GridAlpha = 0.12;  box(ax, 'off');  ax.FontSize = 9;
            xlabel(ax, ['voxel median, ' P{j,3}]);  ylabel(ax, ['ROI fit, ' P{j,3}]);
            title(ax, lab(c), 'FontSize', 9.5, 'Color', col(c,:) * 0.8);
        end
    end
    title(tl, sprintf('ROI fit vs median of the ROI''s voxel fits: %d subjects, ROIs with >= %d (kept) voxels', ...
        numel(subs), opts.minVox), 'FontSize', 10);
    if opts.out ~= ""
        exportgraphics(f, opts.out, 'Resolution', 220);
        [p, nm] = fileparts(opts.out);  writetable(T, fullfile(p, nm + ".csv"));
    end
end

function M = loadTag(root, tag)
    M = containers.Map();
    d = dir(fullfile(root, '*', 'session_ase', 'fits', "*_" + tag));
    d = d([d.isdir]);
    [~, o] = sort({d.name});  d = d(o);                    % newest run of a subject last: it wins
    for i = 1:numel(d)
        r = fullfile(d(i).folder, d(i).name);  f = aseFitFile(r, 'ROI_Stats');
        if isempty(f), continue, end
        if dir(f).bytes == 0, continue, end                % skip asesync placeholders
        p = split(string(r), filesep);  s = p(end-3);
        M(char(s)) = readtable(f, 'VariableNamingRule', 'preserve', 'ReadRowNames', false);
    end
end
