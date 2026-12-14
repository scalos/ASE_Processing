function [sigma, S0] = estimateRepNoise(echoData, repInds, opts)
% estimateRepNoise  Voxelwise noise level from repeated ASE sweeps of one echo.
%
%   echoData : X x Y x Z x ndTE, unaveraged frames of ONE echo (acquisition order,
%              as stored in the processed file)
%   repInds  : nReps x nSweep frame indices (info.repInds from readASEHeader);
%              column i of every row is the same dTE point
%   opts.baseInds : optional sweep positions (1..nSweep) used for the baseline signal
%              S0 (default: all positions; callers pass the dTE = 0 positions)
%   opts.useMask  : optional nReps x nSweep logical, frames that may be used (e.g. after motion
%              exclusion). sigma uses only the points usable in every rep; S0 averages the usable
%              reps at each base point.
%   opts.minPoints: fewest points usable in every rep needed for sigma (default 10; else NaN)
%
%   sigma : X x Y x Z, noise SD in signal units (NaN where it cannot be estimated)
%   S0    : X x Y x Z, mean signal over reps at opts.baseInds (for SNR = S0./sigma)
%
% Method (two reps): d_i = S_rep1,i - S_rep2,i over the nSweep points; the voxel's mean d
% (drift / rep offset) is removed and sigma^2 = sum((d - mean(d)).^2) / (2*(nSweep-1)).
% For nReps > 2 the same idea is pooled over points: the residual of the two-way
% (rep x point) additive model, i.e. per-point sample variances after removing each rep's
% offset, with (nSweep-1)*(nReps-1) degrees of freedom. For nReps = 2 the two forms are
% identical.
    arguments
        echoData {mustBeNumeric}
        repInds (:,:) {mustBeInteger, mustBePositive}
        opts.baseInds = []
        opts.useMask = []
        opts.minPoints (1,1) double = 10
    end
    [nReps, nSweep] = size(repInds);
    sz = size(echoData); sz(end+1:4) = 1;
    useMask = opts.useMask;
    if isempty(useMask), useMask = true(nReps, nSweep); end
    assert(isequal(size(useMask), [nReps, nSweep]), 'useMask must be nReps x nSweep (%d x %d).', nReps, nSweep);
    useMask = logical(useMask);
    inAll = all(useMask, 1);                     % points usable in every rep
    assert(max(repInds(:)) <= sz(4), ...
        'repInds reference frame %d but the data has %d frames.', max(repInds(:)), sz(4));
    if nReps < 2 || nSweep < 2
        warning('estimateRepNoise:tooFew', ...
            'Need >= 2 reps and >= 2 sweep points to estimate noise (got %d x %d); returning NaN.', nReps, nSweep);
        sigma = NaN(sz(1:3));
        S0 = NaN(sz(1:3));
        return
    end

    nVox = prod(sz(1:3));
    Y = reshape(double(echoData), nVox, sz(4));
    % nVox x nSweep x nReps; frames not usable are NaN
    S = zeros(nVox, nSweep, nReps);
    for r = 1:nReps
        S(:,:,r) = Y(:, repInds(r,:));
        S(:, ~useMask(r,:), r) = NaN;
    end
    clear Y

    % sigma from the points usable in every rep
    nFull = nnz(inAll);
    if nFull >= max(2, opts.minPoints)
        Sf      = S(:, inAll, :);
        ptMean  = mean(Sf, 3);                       % per-point mean over reps
        repOff  = mean(Sf - ptMean, 2);              % per-rep offset (drift), nVox x 1 x nReps
        resid   = Sf - ptMean - repOff;
        dof     = (nFull - 1) * (nReps - 1);
        sigma   = sqrt(sum(resid.^2, [2 3]) / dof);
        bad = any(~isfinite(Sf), [2 3]);
        sigma(bad) = NaN;
    else
        warning('estimateRepNoise:tooFewPoints', ...
            'Only %d sweep points are usable in every rep (need %d); sigma set to NaN.', nFull, max(2, opts.minPoints));
        sigma = NaN(nVox, 1);
    end

    baseInds = opts.baseInds;
    if isempty(baseInds), baseInds = 1:nSweep; end
    S0 = mean(mean(S(:, baseInds, :), 3, 'omitnan'), 2, 'omitnan');
    S0(~isfinite(S0)) = NaN;
    sigma = reshape(sigma, sz(1:3));
    S0    = reshape(S0,    sz(1:3));
end
