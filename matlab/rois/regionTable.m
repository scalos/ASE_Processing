function T = regionTable(measureNames, measureFiles, labelFiles, luts, outFile, opts)
% regionTable  Regional values of volumes that share a grid with their label volumes (regional sources,
% aseRegionStats.sh; docs/regional-sources.md).
%   T = regionTable(["bER_z","HR_z"], {f1, f2}, {aparc, wmparc}, {lut}, outFile)
% One row per LUT entry (row names = region names, as in the fit's ROI tables, so the two join by name):
%   nVox                 the region's voxels in the labels (0: the region is not in them; values NaN)
%   <measure>            mean of the region's finite voxel values
%   <measure>_med        their median
%   <measure>_nFinite    how many were finite
% Labels are combined as in the fit (combineSegVols: a code may appear in several label volumes if it
% covers the same voxels; overlapping regions are kept). Volumes and labels must have the same grid
% (error otherwise: nothing is resampled). A 4D volume is an error. Writes outFile (CSV) unless empty.
    arguments
        measureNames
        measureFiles
        labelFiles
        luts
        outFile = ""
        opts.verbose (1,1) logical = false
    end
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
    for k = 1:numel(measureNames)
        V = double(niftiread(measureFiles{k}));
        if ndims(V) > 3 && size(V, 4) > 1
            error('regionTable: %s has %d volumes; a regional source volume must be 3D.', measureFiles{k}, size(V, 4));
        end
        V = V(:);
        mu = NaN(nR, 1);  md = NaN(nR, 1);  nf = zeros(nR, 1);
        for r = 1:nR
            if isempty(masks{r}), continue; end
            x = V(masks{r});  x = x(isfinite(x));
            nf(r) = numel(x);
            if ~isempty(x), mu(r) = mean(x);  md(r) = median(x); end
        end
        m = char(measureNames(k));
        T.(m) = mu;  T.([m '_med']) = md;  T.([m '_nFinite']) = nf;
    end
    if strlength(string(outFile)) > 0
        d = fileparts(char(outFile));
        if ~isempty(d) && ~isfolder(d), mkdir(d); end
        tmp = [char(outFile) '.tmp.csv'];
        writetable(T, tmp, 'WriteRowNames', true);
        movefile(tmp, char(outFile), 'f');
    end
end
