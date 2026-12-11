function outPath = writeRoiMembership(Mfrac, Mweight, outFile, opts)
% writeRoiMembership  The fit's ROI membership on the ASE grid, for the viewer's ROI mode.
%   outPath = writeRoiMembership(Mfrac, Mweight, outFile)
%   Mfrac   : nReg x nVox sparse, fractional occupancy of each ASE voxel (segToAseMembership)
%   Mweight : nReg x nVox sparse, the weights the ROI fit averaged with (occupancy after the quality
%             mask, noise weighting and z-shim voxel weights); 0 = member left out of the fit
%   outFile : path ending in .csv; written gzipped as <outFile>.gz (the CSV itself is removed)
% CSV columns: region (row of the ROI table, 1-based), voxel (linear index on the ASE grid, 1-based,
% column-major as MATLAB), frac, weight. One row per (region, voxel) with frac > 0.
    arguments
        Mfrac
        Mweight
        outFile
        opts.verbose (1,1) logical = false
    end
    assert(isequal(size(Mfrac), size(Mweight)), 'writeRoiMembership: Mfrac and Mweight differ in size.');
    [r, c, f] = find(Mfrac);
    w = full(Mweight(sub2ind(size(Mweight), r, c)));
    T = table(r, c, f, w, 'VariableNames', {'region','voxel','frac','weight'});
    outFile = char(outFile);
    writetable(T, outFile);
    gz = gzip(outFile);
    delete(outFile);
    outPath = gz{1};
    if opts.verbose
        fprintf('Wrote ROI membership (%d regions, %d entries) to %s\n', size(Mfrac,1), numel(r), outPath);
    end
end
