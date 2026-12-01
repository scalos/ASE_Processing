function V = readBrainMap(file, ctx)
% readBrainMap  A map of a fit run (3D or 4D) at the brain voxels: nBrain x nVolumes, double.
% Empty if the file does not exist (".nii" is added when missing).
    if ~isfile(file) && isfile([file '.nii']), file = [file '.nii']; end
    if ~isfile(file), V = []; return, end
    X = double(niftiread(file));
    sz = size(X);  sz(end+1:4) = 1;
    assert(isequal(sz(1:3), ctx.gridSize), 'readBrainMap: %s is not on the session grid.', file);
    X = reshape(X, prod(sz(1:3)), []);
    V = X(ctx.brainIdx, :);
end
