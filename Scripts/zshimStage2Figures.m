function zshimStage2Figures(allSubjDir, outDir, opts)
% zshimStage2Figures  Diagnostic figures for calibration stage 2 (z-shim correction, s2-zshim):
% why per-echo Gz (dB) raises the inferior voxel residual and why joint Gz (dB-joint) loses
% susceptibility ROIs (docs/calibration-sweep-plan.md, stage 2 results).
%
%   zshimStage2Figures('<repo>/mirror/ase', '<repo>/docs/figures/zshim', ...
%       'pathMap', ["/autofs/space/guasha_004/users/crbc/yen/ase", "<repo>/mirror/ase"])
%
% Writes into outDir:
%   s2_inferior_maps.png       per subject (opts.mapSubjects) three inferior slices: OEF and vCBV for
%                              noDB / dB / dB-joint, each echo's Gz, their difference, the joint Gz, and
%                              the voxel long-regime residual of dB and dB-joint against noDB (log2),
%                              scored as metricResidualCommon does (same voxel-frames, F put back)
%   s2_residual_vs_gzdiff.png  inferior third: that residual change against |Gz echo 1 - Gz echo 2|
%   s2_roi_regions.png         every subject with ROI tables: share of valid ROI OEF (0 < OEF < 1),
%                              clamped (OEF = 1) and undefined, and the OEF of valid ROIs, in
%                              susceptibility vs superior cortex, per condition
% Needs, for the map subjects: the runs' maps, the sweep's image sets (sweeps/s2-zshim), ase_hdr.json,
% the brain, xvent and aparc+aseg masks; for the ROI figure, only the runs' ROI tables.
% opts: sweep ('s2-zshim'), mapSubjects, conditions (the ROI figure), pathMap (aseSweepCollect).
    arguments
        allSubjDir (1,:) char
        outDir (1,:) char
        opts.sweep (1,:) char = 's2-zshim'
        opts.mapSubjects string = ["bch001_231231", "mdh186_240824", "bch046_250816"]
        opts.conditions string = ["noDB", "dB", "dB-joint", "dB-fcut03", "echo1"]
        opts.pathMap string = strings(0,1)
    end
    here = fileparts(mfilename('fullpath'));  repo = fileparts(here);
    addpath(genpath(fullfile(repo, 'CoreMatFiles')), fullfile(repo, 'Aux_Mat_Functions'), here);
    if ~isfolder(outDir), mkdir(outDir); end

    % voxel residual maps, from the sweep collector with the dumping metric (temporary folder)
    dumpDir = tempname;  mkdir(dumpDir);  c = onCleanup(@() rmdir(dumpDir, 's'));
    setenv('ZSHIM_RESID_DIR', dumpDir);
    aseSweepCollect(opts.sweep, 'allSubjDir', allSubjDir, 'subjects', opts.mapSubjects, ...
        'metrics', {@zshimResidualMapMetric}, 'outDir', fullfile(dumpDir, 'collect'), ...
        'figure', false, 'pathMap', opts.pathMap, 'verbose', false);
    setenv('ZSHIM_RESID_DIR', '');
    S = loadMaps(allSubjDir, opts.sweep, cellstr(opts.mapSubjects), dumpDir);
    mapsFigure(S, cellstr(opts.mapSubjects), fullfile(outDir, 's2_inferior_maps.png'));
    residualFigure(S, cellstr(opts.mapSubjects), fullfile(outDir, 's2_residual_vs_gzdiff.png'));
    roiFigure(allSubjDir, opts.sweep, cellstr(opts.conditions), fullfile(outDir, 's2_roi_regions.png'));
end

%% ---------------- data ----------------
function S = loadMaps(allSubjDir, sweep, subs, dumpDir)
    fr = [0.10 0.22 0.34];                              % slice positions within the brain's z extent
    conds = {'noDB','dB','dB-joint'};
    S = struct();
    for i = 1:numel(subs)
        sd = fullfile(allSubjDir, subs{i}, 'session_ase');
        hi = niftiinfo(fullfile(sd, 'ase_brain_mask.nii.gz'));  brain = niftiread(hi) > 0;
        k = find(squeeze(any(any(brain,1),2)));
        if hi.Transform.T(3,3) >= 0, z = round(min(k) + fr*(max(k)-min(k)));
        else, z = round(max(k) - fr*(max(k)-min(k))); end
        for c = 1:numel(conds)
            d = runDir(sd, sweep, conds{c});  f = matlab.lang.makeValidName(conds{c});
            S(i).(f).OEF = rd(d, 'OEF');  S(i).(f).vCBV = rd(d, 'vCBV');
            if c == 1, S(i).Gz1 = rd(d, 'Gz_e1');  S(i).Gz2 = rd(d, 'Gz_e2'); end
            if c == 3, S(i).GzJ = rd(d, 'GzJoint'); end
        end
        for c = 2:3                                     % each with noDB scored on the same voxel-frames
            f = dir(fullfile(dumpDir, sprintf('%s__%s__drop*.mat', subs{i}, conds{c})));
            assert(isscalar(f), 'No residual map for %s %s.', subs{i}, conds{c});
            A = load(fullfile(f.folder, f.name));
            tag = regexp(f.name, 'drop\d+', 'match', 'once');
            B = load(fullfile(dumpDir, sprintf('%s__noDB__%s.mat', subs{i}, tag)));
            fn = matlab.lang.makeValidName(conds{c});
            S(i).res.(fn) = vol(A.vl, A);  S(i).resRef.(fn) = vol(B.vl, B);
            S(i).inf = vol(double(A.inferior), A) > 0;
        end
        S(i).brain = brain;  S(i).z = z;
    end
end

function d = runDir(sd, sweep, cond)
    d = dir(fullfile(sd, 'fits', ['*_sw-' sweep '-' cond]));
    d = d([d.isdir]);  assert(~isempty(d), 'No %s run in %s.', cond, sd);
    d = fullfile(d(end).folder, d(end).name);
end
function V = rd(d, m)
    V = double(niftiread(existingNifti(fullfile(d, ['ase_fit_results_' m '.nii']))));  V = V(:,:,:,1);
end
function V = vol(v, A)
    V = nan(A.gridSize);  V(A.brainIdx) = v;
end

%% ---------------- figures ----------------
function mapsFigure(S, subs, file)
    cols = {'OEF noDB','OEF dB','OEF dB-joint','vCBV noDB','vCBV dB','vCBV dB-joint', ...
            'Gz echo 1','Gz echo 2','Gz e1 - e2','Gz joint','resid. dB / noDB','resid. joint / noDB'};
    units = {'%','%','%','%','%','%','\muT/m','\muT/m','\muT/m','\muT/m','log_2','log_2'};
    lims = {[0 60],[0 60],[0 60],[0 30],[0 30],[0 30],[-150 150],[-150 150],[-100 100],[-150 150],[-1 1],[-1 1]};
    cm = parula(256);  dv = divergingMap(256);
    maps = [repmat({cm},1,6), repmat({dv},1,6)];
    nS = numel(subs);  nZ = numel(S(1).z);  nC = numel(cols);
    fig = figure('Color','w','Position',[20 20 2200 160*nS*nZ], 'Visible','off');
    tl = tiledlayout(nS*nZ, nC, 'TileSpacing','tight','Padding','compact');
    for i = 1:nS
        for j = 1:nZ
            zz = S(i).z(j);  m = S(i).brain(:,:,zz);
            sl = @(V) rot90(maskit(V(:,:,zz), m));
            P = {100*sl(S(i).noDB.OEF), 100*sl(S(i).dB.OEF), 100*sl(S(i).dB_joint.OEF), ...
                 100*sl(S(i).noDB.vCBV), 100*sl(S(i).dB.vCBV), 100*sl(S(i).dB_joint.vCBV), ...
                 sl(S(i).Gz1), sl(S(i).Gz2), sl(S(i).Gz1 - S(i).Gz2), sl(S(i).GzJ), ...
                 log2(sl(S(i).res.dB) ./ sl(S(i).resRef.dB)), log2(sl(S(i).res.dB_joint) ./ sl(S(i).resRef.dB_joint))};
            for c = 1:nC
                ax = nexttile;
                imagesc(ax, P{c}, 'AlphaData', isfinite(P{c}));  axis(ax,'image','off');
                colormap(ax, maps{c});  clim(ax, lims{c});
                if i == 1 && j == 1, title(ax, cols{c}, 'FontSize', 9, 'FontWeight','normal'); end
                if c == 1
                    text(ax, -0.05, 0.5, sprintf('%s\nslice %d', strrep(subs{i},'_','\_'), zz), ...
                        'Units','normalized', 'HorizontalAlignment','right', 'FontSize', 8);
                end
                if i == nS && j == nZ
                    cb = colorbar(ax, 'southoutside');  cb.FontSize = 7;  cb.Label.String = units{c};
                end
            end
        end
    end
    title(tl, {'Stage 2 (s2-zshim): inferior slices at 10%, 22% and 34% of the brain''s height', ...
        ['OEF and vCBV in %; Gz in \muT/m (each echo''s own estimate, their difference, the joint estimate); ' ...
         'residual: log_2 of the long-regime RMS against noDB on the same voxel-frames (red: worse than noDB)']}, 'FontSize', 10);
    exportgraphics(fig, file, 'Resolution', 200);  close(fig);
end

function residualFigure(S, subs, file)
    conds = {'dB','dB-joint'};  edges = 0:10:150;
    fig = figure('Color','w','Position',[50 50 1300 420], 'Visible','off');
    t = tiledlayout(1, numel(subs), 'TileSpacing','compact');
    for i = 1:numel(subs)
        ax = nexttile;  hold(ax,'on');
        m = S(i).inf & isfinite(S(i).Gz1) & isfinite(S(i).Gz2);
        dG = abs(S(i).Gz1(m) - S(i).Gz2(m));
        h = gobjects(1, numel(conds));
        for c = 1:numel(conds)
            fn = matlab.lang.makeValidName(conds{c});
            r = log2(S(i).res.(fn)(m) ./ S(i).resRef.(fn)(m));
            [med, ctr] = binMed(dG, r, edges);
            h(c) = plot(ax, ctr, med, '-o', 'LineWidth', 1.5, 'MarkerSize', 4);
        end
        plot(ax, [0 150], [0 0], 'k-');  grid(ax,'on');  ylim(ax, [-0.4 1.4]);  xlim(ax, [0 150]);
        xlabel(ax, '|Gz echo 1 - Gz echo 2| (\muT/m)');
        ylabel(ax, 'voxel residual vs noDB (log_2, median per bin)');
        n = histcounts(dG, edges);
        yyaxis(ax, 'right');
        bar(ax, edges(1:end-1) + 5, 100*n/sum(n), 1, 'FaceAlpha', 0.15, 'EdgeColor', 'none');
        ylabel(ax, '% of inferior voxels');  ax.YAxis(2).Color = [0.5 0.5 0.5];
        yyaxis(ax, 'left');
        title(ax, strrep(subs{i},'_','\_'), 'FontWeight','normal');
        if i == 1, legend(ax, h, conds, 'Location','northwest'); end
    end
    title(t, {'Inferior third: change of the voxel long-regime residual against the disagreement of the echoes'' Gz', ...
        'quality mask bit 7 flags voxels above zshimEcho\_maxDiff = 20 \muT/m'}, 'FontSize', 10);
    exportgraphics(fig, file, 'Resolution', 200);  close(fig);
end

function roiFigure(allSubjDir, sweep, conds, file)
    sets = {{'inferiortemporal','medialorbitofrontal','lateralorbitofrontal','entorhinal','temporalpole','fusiform','parahippocampal'}, ...
            {'superiorfrontal','precentral','postcentral','superiorparietal','paracentral','precuneus'}};
    setNames = {'susceptibility cortex', 'superior cortex (control)'};
    subs = dir(allSubjDir);  subs = {subs([subs.isdir]).name};
    share = nan(numel(conds), 3, 2);  oef = cell(numel(conds), 2);  nSub = 0;
    for c = 1:numel(conds)
        cnt = zeros(3, 2);  vals = {[], []};  n = 0;
        for s = 1:numel(subs)
            d = dir(fullfile(allSubjDir, subs{s}, 'session_ase', 'fits', ['*_sw-' sweep '-' conds{c}], 'ase_fit_results_ROI_Stats.csv'));
            if isempty(d) || d(end).bytes == 0, continue, end
            T = readtable(fullfile(d(end).folder, d(end).name), 'TextType', 'string');  n = n + 1;
            for g = 1:2
                in = startsWith(T.Row, "ctx-") & endsWith(T.Row, "-" + string(sets{g}));
                o = T.OEF(in);
                ok = isfinite(o) & o > 0 & o < 0.999;
                cnt(:, g) = cnt(:, g) + [nnz(ok); nnz(isfinite(o) & o >= 0.999); nnz(~isfinite(o))];
                vals{g} = [vals{g}; o(ok)];
            end
        end
        share(c, :, :) = reshape(100 * cnt ./ sum(cnt, 1), 1, 3, 2);  oef(c, :) = vals;  nSub = max(nSub, n);
    end
    fig = figure('Color','w','Position',[50 50 1300 700], 'Visible','off');
    t = tiledlayout(2, 2, 'TileSpacing','compact');
    col = [0.20 0.45 0.70; 0.90 0.60 0.10; 0.75 0.75 0.75];
    for g = 1:2
        ax = nexttile(t, g);
        b = bar(ax, categorical(conds, conds), squeeze(share(:, :, g)), 'stacked', 'EdgeColor', 'none');
        for k = 1:3, b(k).FaceColor = col(k,:); end
        ylim(ax, [0 100]);  ylabel(ax, '% of ROIs (all subjects)');  grid(ax, 'on');
        title(ax, setNames{g}, 'FontWeight', 'normal');
        if g == 1, legend(ax, {'valid (0 < OEF < 1)', 'OEF = 1 (clamped)', 'OEF undefined'}, 'Location', 'southoutside', 'Orientation', 'horizontal'); end
        ax = nexttile(t, g + 2);  hold(ax, 'on');
        for c = 1:numel(conds)
            v = 100 * oef{c, g};
            if isempty(v), continue, end
            q = prctile(v, [25 50 75]);
            plot(ax, [c c], q([1 3]), '-', 'Color', [0.3 0.3 0.3], 'LineWidth', 6);
            plot(ax, c, q(2), 'ko', 'MarkerFaceColor', 'w', 'MarkerSize', 7);
        end
        xlim(ax, [0.5 numel(conds) + 0.5]);  xticks(ax, 1:numel(conds));  xticklabels(ax, conds);
        ylim(ax, [0 80]);  ylabel(ax, 'OEF of valid ROIs (%): median, IQR');  grid(ax, 'on');
    end
    title(t, sprintf(['Stage 2 (s2-zshim), ROI fits, %d subjects: susceptibility cortex (inferior temporal, ' ...
        'medial / lateral orbitofrontal, entorhinal, temporal pole, fusiform, parahippocampal) against superior cortex'], nSub), 'FontSize', 10);
    exportgraphics(fig, file, 'Resolution', 200);  close(fig);
end

%% ---------------- helpers ----------------
function P = maskit(P, m)
    P(~m) = NaN;
end
function [med, ctr] = binMed(x, y, edges)
    ctr = edges(1:end-1) + diff(edges)/2;  med = nan(size(ctr));
    for b = 1:numel(ctr)
        k = x >= edges(b) & x < edges(b+1) & isfinite(y);
        if nnz(k) >= 30, med(b) = median(y(k)); end
    end
end
function c = divergingMap(n)
    h = n/2;  b = [0.13 0.40 0.75];  w = [1 1 1];  r = [0.75 0.15 0.15];
    c = [interp1([0 1], [b; w], linspace(0,1,h)); interp1([0 1], [w; r], linspace(0,1,h))];
end
