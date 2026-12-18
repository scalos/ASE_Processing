function [T, normInfo] = regionTable(measureNames, measureFiles, labelFiles, luts, outFile, opts)
% regionTable  Regional values of volumes that share a grid with their label volumes (regional sources,
% hemoRegionStats.sh; docs/regional-sources.md).
%   T = regionTable(["bER_z","HR_z"], {f1, f2}, {aparc, wmparc}, {lut}, outFile)
% One row per LUT entry (row names = region names, as in the fit's ROI tables, so the two join by name):
%   nVox                 the region's voxels in the labels (0: the region is not in them; values NaN)
%   <measure>            mean of the region's finite voxel values
%   <measure>_med        their median
%   <measure>_nFinite    how many were finite
% Labels are combined as in the fit (combineSegVols: a code may appear in several label volumes if it
% covers the same voxels; overlapping regions are kept). Volumes and labels must have the same grid
% (error otherwise: nothing is resampled). A 4D volume is an error. Writes outFile (CSV) unless empty.
%
% opts.missing     values that mean "no data" (e.g. 0 outside an acquisition's slab): treated as NaN, so
%                  they are in no mean or median and not counted in _nFinite.
% opts.normalized  normalized measures (struct array or cell of structs; hemoSources.py prepare): name,
%                  measure (one of measureNames), regions (region name patterns, * and ?), op (divide,
%                  subtract, zscore), stat (mean, median), file (.nii.gz). The reference is the stat of the
%                  measure's finite voxels pooled over every region matching a pattern (each voxel once);
%                  the volume, op'd by it voxel by voxel, is written to file (float32, NaN where no data)
%                  and becomes columns <name>, <name>_med, <name>_nFinite like a measure. zscore: (x - c) / s
%                  with c the stat and s the SD (mean) or 1.4826 x MAD (median).
%   normInfo       one struct per normalized measure: name, measure, by, regions, op, stat, center, spread,
%                  nVox (reference voxels), nRegions (regions matched), matched (their names).
    arguments
        measureNames
        measureFiles
        labelFiles
        luts
        outFile = ""
        opts.verbose (1,1) logical = false
        opts.missing double = []
        opts.normalized = struct([])
    end
    norm = opts.normalized;
    if iscell(norm), norm = [norm{:}]; end
    if isempty(norm), norm = struct('name', {}, 'measure', {}, 'by', {}, 'regions', {}, 'op', {}, 'stat', {}, 'file', {}); end
    measureNames = string(measureNames);  measureNames = measureNames(:);
    measureFiles = cellstr(measureFiles);  labelFiles = cellstr(labelFiles);  luts = cellstr(luts);
    assert(numel(measureNames) == numel(measureFiles), 'regionTable: %d measure names for %d files.', ...
        numel(measureNames), numel(measureFiles));
    [ok, why] = isequalNiftiGeometry([labelFiles(:); measureFiles(:)], 'onMismatch', 'silent');
    if ~ok
        error('regionTable: the volumes and labels are not on the same grid (nothing is resampled):\n  %s', ...
            strjoin(string(why), newline + "  "));
    end
    [segVol, ~, rep] = combineSegVols(labelFiles, luts, 'keepOverlaps', true, 'warnSkipped', false, 'verbose', opts.verbose);
    nR = height(rep);
    if isempty(segVol)
        seg = zeros(0, 1, 'int32');
    else
        sz = size(segVol);  seg = reshape(segVol, prod(sz(1:3)), []);
    end
    masks = cell(nR, 1);
    nVox = zeros(nR, 1);
    for r = 1:nR
        if rep.status(r) ~= "placed", masks{r} = []; continue; end
        masks{r} = find(any(seg == rep.code(r), 2));
        nVox(r) = numel(masks{r});
    end
    T = table(nVox, 'RowNames', cellstr(rep.name));
    normInfo = struct('name', {}, 'measure', {}, 'by', {}, 'regions', {}, 'op', {}, 'stat', {}, ...
        'center', {}, 'spread', {}, 'nVox', {}, 'nRegions', {}, 'matched', {});
    normMeas = strings(1, numel(norm));
    for k = 1:numel(norm)
        normMeas(k) = string(norm(k).measure);
        assert(ismember(string(norm(k).measure), measureNames), ...
            'regionTable: normalized measure %s is of %s, not one of the measures (%s).', ...
            norm(k).name, norm(k).measure, strjoin(measureNames, ', '));
    end
    for k = 1:numel(measureNames)
        V = double(niftiread(measureFiles{k}));
        if ndims(V) > 3 && size(V, 4) > 1
            error('regionTable: %s has %d volumes; a regional source volume must be 3D.', measureFiles{k}, size(V, 4));
        end
        sz = size(V);
        V = V(:);
        if ~isempty(opts.missing), V(ismember(V, opts.missing)) = NaN; end
        T = addMeasure(T, char(measureNames(k)), V, masks);
        for j = find(normMeas == measureNames(k))
            N = norm(j);
            [refIdx, matched] = referenceVoxels(N.regions, string(rep.name), masks);
            x = V(refIdx);  x = x(isfinite(x));
            if isempty(x)
                error('regionTable: normalized measure %s: no finite voxels of %s in its reference (%s).', ...
                    N.name, N.measure, strjoin(cellstr(N.regions), ', '));
            end
            [c, sp] = refStat(x, N.stat);
            if (strcmp(N.op, 'divide') && c == 0) || (strcmp(N.op, 'zscore') && ~(sp > 0))
                error('regionTable: normalized measure %s: the reference %s is 0 (nothing to %s by).', N.name, ...
                    ternary(strcmp(N.op, 'divide'), N.stat, 'spread'), N.op);
            end
            switch N.op
                case 'divide',   W = V / c;
                case 'subtract', W = V - c;
                case 'zscore',   W = (V - c) / sp;
                otherwise, error('regionTable: normalized measure %s: unknown op "%s" (divide, subtract, zscore).', N.name, N.op);
            end
            T = addMeasure(T, char(N.name), W, masks);
            writeVolume(reshape(W, sz), measureFiles{k}, N.file);
            normInfo(end+1) = struct('name', char(N.name), 'measure', char(N.measure), 'by', char(N.by), ...
                'regions', {cellstr(N.regions)}, 'op', char(N.op), 'stat', char(N.stat), 'center', c, ...
                'spread', sp, 'nVox', numel(x), 'nRegions', numel(matched), 'matched', {cellstr(matched)}); %#ok<AGROW>
        end
    end
    if strlength(string(outFile)) > 0
        d = fileparts(char(outFile));
        if ~isempty(d) && ~isfolder(d), mkdir(d); end
        tmp = [char(outFile) '.tmp.csv'];
        writetable(T, tmp, 'WriteRowNames', true);
        movefile(tmp, char(outFile), 'f');
    end
end

function T = addMeasure(T, m, V, masks)
    % columns m, m_med, m_nFinite: the mean, median and count of each region's finite voxels
    nR = numel(masks);
    mu = NaN(nR, 1);  md = NaN(nR, 1);  nf = zeros(nR, 1);
    for r = 1:nR
        if isempty(masks{r}), continue; end
        x = V(masks{r});  x = x(isfinite(x));
        nf(r) = numel(x);
        if ~isempty(x), mu(r) = mean(x);  md(r) = median(x); end
    end
    T.(m) = mu;  T.([m '_med']) = md;  T.([m '_nFinite']) = nf;
end

function [idx, matched] = referenceVoxels(patterns, names, masks)
    % the voxels of every region whose name matches a pattern (* and ?), each voxel once
    patterns = string(patterns);
    hit = false(numel(names), 1);
    for p = patterns(:)'
        hit = hit | ~cellfun(@isempty, regexp(cellstr(names), "^" + regexptranslate('wildcard', p) + "$", 'once'));
    end
    hit = hit & ~cellfun(@isempty, masks);
    if ~any(hit)
        error('regionTable: no region in the labels matches the reference %s.', strjoin(patterns, ', '));
    end
    matched = names(hit);
    idx = unique(vertcat(masks{hit}));
end

function [c, sp] = refStat(x, stat)
    switch stat
        case 'mean',   c = mean(x);    sp = std(x);
        case 'median', c = median(x);  sp = 1.4826 * median(abs(x - c));
        otherwise, error('regionTable: unknown reference stat "%s" (mean, median).', stat);
    end
end

function writeVolume(W, likeFile, outFile)
    % float32 NIfTI on likeFile's grid, written whole (temporary name, then moved)
    outFile = char(outFile);
    assert(endsWith(outFile, '.nii.gz'), 'regionTable: normalized volume %s must be .nii.gz.', outFile);
    d = fileparts(outFile);
    if ~isempty(d) && ~isfolder(d), mkdir(d); end
    info = niftiinfo(likeFile);
    info.Datatype = 'single';  info.BitsPerPixel = 32;
    info.MultiplicativeScaling = 1;  info.AdditiveOffset = 0;
    info.ImageSize = size(W);  info.PixelDimensions = info.PixelDimensions(1:ndims(W));
    info.Description = '';
    tmp = [outFile(1:end-7) '_tmp'];                % niftiwrite adds .nii.gz (a dot would be an extension)
    niftiwrite(single(W), tmp, info, 'Compressed', true);
    movefile([tmp '.nii.gz'], outFile, 'f');
end

function v = ternary(c, a, b)
    if c, v = a; else, v = b; end
end
