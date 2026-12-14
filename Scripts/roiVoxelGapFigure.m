function T = roiVoxelGapFigure(mirrorAse, outDir)
% roiVoxelGapFigure  |ROI fit - voxel median| per ROI, without the quality mask (s2-zshim runs) and with it
% (s3-quality runs, mask at the runs' own thresholds), per subject, for noDB and dB. With the mask, both the
% ROI fit and the voxel median use the kept voxels only (ASE_fitting voxelMedianColumns). ROIs with >= 20 voxels.
% Writes s3_roi_vs_voxel_gap.png and .csv to outDir.
P = {'OEF',100,'OEF gap (percentage points)'; 'vCBV',100,'vCBV gap (percentage points)'; 'R2P',1,'R2'' gap (s^{-1})'};
C = {'noDB',[0.12 0.31 0.55]; 'dB',[0.78 0.22 0.12]};
T = table();
fig = figure('Color','w','Position',[50 50 1250 460]);
tl = tiledlayout(1,3,'TileSpacing','compact');
for j = 1:size(P,1)
    ax = nexttile; hold(ax,'on'); ymax = 0;
    for k = 1:2
        A = loadTag(mirrorAse, ['s2-zshim-' C{k,1}]);  B = loadTag(mirrorAse, ['s3-quality-' C{k,1}]);
        subs = intersect(A.keys, B.keys);
        g = nan(numel(subs),2);
        for i = 1:numel(subs)
            g(i,1) = gap(A(subs{i}), P{j,1}, P{j,2});  g(i,2) = gap(B(subs{i}), P{j,1}, P{j,2});
        end
        x = (k-1)*2.6 + [0 1];
        for i = 1:numel(subs), plot(ax, x, g(i,:), '-o', 'Color', [C{k,2} 0.35], 'MarkerSize', 3, 'MarkerFaceColor', C{k,2}, 'MarkerEdgeColor','none'); end
        m = median(g,1);
        plot(ax, x, m, '-o', 'Color', C{k,2}, 'LineWidth', 3, 'MarkerSize', 8, 'MarkerFaceColor', C{k,2});
        text(ax, x(1)-0.1, m(1), sprintf('%.2f', m(1)), 'HorizontalAlignment','right', 'Color', C{k,2}, 'FontSize', 10);
        text(ax, x(2)+0.1, m(2), sprintf('%.2f', m(2)), 'HorizontalAlignment','left', 'Color', C{k,2}, 'FontSize', 10);
        ymax = max(ymax, max(g(:)));
        T = [T; table(repmat(string(P{j,1}),numel(subs),1), repmat(string(C{k,1}),numel(subs),1), string(subs(:)), g(:,1), g(:,2), ...
            'VariableNames', {'parameter','dBCorr','subject','gap_noMask','gap_mask'})]; %#ok<AGROW>
    end
    set(ax, 'XTick', [0 1 2.6 3.6], 'XTickLabel', {'no mask','mask','no mask','mask'}, 'XLim', [-0.8 4.4], 'YLim', [0 ymax*1.05]);
    grid(ax,'on'); ax.XGrid = 'off'; ylabel(ax, P{j,3});
    title(ax, sprintf('{\\color[rgb]{%g,%g,%g}noDB}        {\\color[rgb]{%g,%g,%g}dB}', C{1,2}, C{2,2}), 'FontWeight','normal');
end
title(tl, {'|ROI fit - voxel median| per ROI (median over ROIs), 23 subjects: no quality mask (s2-zshim) vs mask at the default thresholds (s3-quality)', ...
    'thin: subjects; thick: median'}, 'FontSize', 10);
if ~isfolder(outDir), mkdir(outDir); end
exportgraphics(fig, fullfile(outDir, 's3_roi_vs_voxel_gap.png'), 'Resolution', 200);
writetable(T, fullfile(outDir, 's3_roi_vs_voxel_gap.csv'));
end

function M = loadTag(root, tag)
M = containers.Map();
d = dir(fullfile(root, '*', 'session_ase', 'fits', ['*_sw-' tag]));
d = d([d.isdir]);
[~, o] = sort({d.name});  d = d(o);
for i = 1:numel(d)
    r = fullfile(d(i).folder, d(i).name);  f = aseFitFile(r, 'ROI_Stats');
    if isempty(f), continue, end
    p = split(string(r), filesep);  s = p(end-3);
    M(char(s)) = readtable(f, 'VariableNamingRule', 'preserve');
end
end

function g = gap(R, p, sc)
a = R.(p);  b = R.([p '_med']);
k = isfinite(a) & isfinite(b) & R.nVox >= 20;
g = median(abs(a(k) - b(k))) * sc;
end
