function V = readBrainMap(file, ctx)
% readBrainMap  A map of a fit run (3D or 4D) at the brain voxels: nBrain x nVolumes, double.
% Empty if the file does not exist. Fit runs before 2026-12-08 wrote .nii, later ones .nii.gz:
% either is found, whichever extension (or none) file carries.
    file = findNifti(file);
    if isempty(file), V = []; return, end
    X = double(niftiread(file));
    sz = size(X);  sz(end+1:4) = 1;
    assert(isequal(sz(1:3), ctx.gridSize), 'readBrainMap: %s is not on the session grid.', file);
    X = reshape(X, prod(sz(1:3)), []);
    V = X(ctx.brainIdx, :);
end

function f = findNifti(file)
% same as Aux_Mat_Functions/existingNifti.m (kept local: the sweep metrics need only this folder)
    file = char(file);
    if isfile(file), f = file; return, end
    base = file;
    if endsWith(base, '.nii.gz'), base = base(1:end-7); elseif endsWith(base, '.nii'), base = base(1:end-4); end
    for ext = {'.nii.gz', '.nii'}
        if isfile([base ext{1}]), f = [base ext{1}]; return, end
    end
    f = '';
end
