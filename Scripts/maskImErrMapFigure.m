function f = maskImErrMapFigure(mapFiles, runDirs, opts)
% maskImErrMapFigure  Axial slices of compareMaskImErr's category maps (writeMaps) over the echo-1 base
% signal S0 (SNR_e1 x sigma_e1 of the fit run): voxels excluded by the quality mask only (blue), by
% An Lab's imErr < 30 only (red), by both (amber); voxels kept by both show the underlay. One row per map.
%
%   maskImErrMapFigure(["<cmp>/maps/bch046_250816_sw-s3-quality-w8-noDB_maskVsImErr.nii.gz", ...], ...
%       ["<ase>/bch046_250816/session_ase/fits/<run noDB>", ...], rowLabels=["noDB", "dB"], out="x.png")
    arguments
        mapFiles string
        runDirs string
        opts.rowLabels string = strings(0,1)
        opts.nSlices (1,1) double = 8
        opts.title string = ""
        opts.out string = ""
    end
    assert(numel(mapFiles) == numel(runDirs), 'One run folder per map.');
    col = [0.16 0.42 0.70; 0.85 0.20 0.10; 0.93 0.69 0.13];      % mask only, imErr only, both
    alpha = 0.85;
    nR = numel(mapFiles);  nS = opts.nSlices;
    f = figure('Color', 'w', 'Units', 'centimeters', 'Position', [2 2 2.6 * nS + 1.5, 2.6 * nR + 1.6]);
    tl = tiledlayout(f, nR, nS, 'TileSpacing', 'none', 'Padding', 'compact');
    for r = 1:nR
        C = niftiread(mapFiles(r));
        S0 = double(niftiread(findMap(runDirs(r), "SNR_e1"))) .* double(niftiread(findMap(runDirs(r), "sigma_e1")));
        S0(~isfinite(S0)) = 0;
        z = find(squeeze(any(any(C > 0, 1), 2)));
        zs = round(linspace(z(1) + 0.08 * numel(z), z(end) - 0.08 * numel(z), nS));
        hi = prctile(S0(C > 0), 99);
        for k = 1:nS
            ax = nexttile(tl);
            u = min(S0(:,:,zs(k)) / hi, 1);
            rgb = repmat(u, 1, 1, 3);
            c = C(:,:,zs(k));
            for j = 1:3
                m = c == j + 1;
                for ch = 1:3
                    pl = rgb(:,:,ch);  pl(m) = (1 - alpha) * pl(m) + alpha * col(j, ch);  rgb(:,:,ch) = pl;
                end
            end
            image(ax, rot90(rgb));  axis(ax, 'image', 'off');
            text(ax, 0.03, 0.04, sprintf('z %d', zs(k)), 'Units', 'normalized', 'Color', 'w', 'FontSize', 7);
            if k == 1 && ~isempty(opts.rowLabels)
                text(ax, -0.06, 0.5, opts.rowLabels(r), 'Units', 'normalized', 'Rotation', 90, ...
                    'HorizontalAlignment', 'center', 'FontSize', 9, 'FontWeight', 'bold');
            end
        end
    end
    sq = char(9632);
    key = sprintf(['{\\color[rgb]{%g,%g,%g}' sq ' mask only}     {\\color[rgb]{%g,%g,%g}' sq ' imErr < 30 only}     ' ...
        '{\\color[rgb]{%g,%g,%g}' sq ' both}     grey: kept by both (underlay: echo-1 base signal)'], col.');
    if opts.title ~= "", title(tl, {opts.title, key}, 'FontSize', 9);
    else, title(tl, key, 'FontSize', 9);
    end
    if opts.out ~= "", exportgraphics(f, opts.out, 'Resolution', 250); end
end

function fn = findMap(runDir, name)
    d = dir(fullfile(runDir, "*_" + name + ".nii*"));
    d = d(~startsWith({d.name}, '._') & [d.bytes] > 0);
    assert(isscalar(d), 'No %s map in %s (asesync placeholder?)', name, runDir);
    fn = string(fullfile(d.folder, d.name));
end
