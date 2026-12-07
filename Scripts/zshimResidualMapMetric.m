function T = zshimResidualMapMetric(run, ctx)
% zshimResidualMapMetric  metricResidualCommon (identical scoring), which also saves the per-voxel
% residuals of each run to $ZSHIM_RESID_DIR/<subject>__<condition>__drop<n>.mat (n: the voxel-frames
% left out for the pair, which identifies the reference run scored with a given condition). Used by
% Scripts/zshimStage2Figures.m; not a sweep metric (aseSweepCollect's default list does not include it).
% --- below: metricResidualCommon ---
% metricResidualCommon  RMS residual of each regime's fit on the common frame set
% (residualLong, residualShort; sweepMetricInfo).
%
% Each frame of the common set is predicted from the run's own coefficients, with the fitter's models
% (ASE_fitting.m, fitASERegimes), and compared with the run's own images (log signal):
%   long  (2+ echoes): ln S = c - R2*TE - R2'*|tau|      CoeffsLong = [c, R2, R2']
%   long  (1 echo):    ln S = c - R2'*|tau|              CoeffsLong = [c, R2']
%   short:             ln S = b0 + b1*tau^2 - R2*TE      CoeffsShort = [b0, b1] (b0 only if every short
%                                                        tau is 0); no R2*TE term with one echo
% tau = dTE + TE_e - TE_1 (s), TE in s. Frames are single acquisitions (repetitions not averaged).
% The comparison set (ctx.commonLong / commonShort, made by aseSweepCollect) holds the frames that
% the runs being compared all use in that regime (pairwise: this condition and the reference), so a
% condition that excludes frames is scored on the same frames as the one it is compared with. Common frames are in every run's own fit set, so a run fitted to fewer frames would fit
% them more closely (in-sample residuals shrink by about sqrt(1 - p/n)); each regime's RMS is
% therefore scaled by sqrt(n / (n - p)), n = frames in the run's own regime fit, p = coefficients, so
% every condition estimates the same noise level.
% Runs with dBCorr fitted S / F (F: z-shim attenuation, zshimLogF). They are scored on the raw images
% like every other run, with F put back into the prediction (ln S = model + ln F), so z-shim off and
% on are compared on the same data. Voxel-frames that any dBCorr condition of the subject left out
% (F below its cutoff: ctx.zshimDrop) are left out for every run of the set, so the sets match; the
% residual is unweighted (in raw log space the noise does not depend on F).
    names = fieldnames(ctx.regions);
    lnF = {};
    if isfield(run.cfgFit, 'dBCorr') && isequal(run.cfgFit.dBCorr, true)
        lnF = zshimLogF(run, ctx);
        assert(~isempty(lnF), 'metricResidualCommon: dBCorr run %s has no Gz maps.', run.dir);
    end
    drop = {};  if isfield(ctx, 'zshimDrop'), drop = ctx.zshimDrop; end
    BL = readBrainMap(fullfile(run.dir, 'ase_fit_results_CoeffsLong.nii'), ctx);
    BS = readBrainMap(fullfile(run.dir, 'ase_fit_results_CoeffsShort.nii'), ctx);
    assert(~isempty(BL) && ~isempty(BS), 'metricResidualCommon: %s has no CoeffsLong / CoeffsShort (writeOpts "coeffs").', run.dir);
    info = ctx.info;  nE = numel(run.logS);                       % echoes the run used
    TE = info.TEs(:)' / 1000;
    if nE > 1, R2 = BL(:,2); else, R2 = zeros(size(BL,1),1); end
    [rl, rs] = deal(zeros(size(BL,1),1));  [nl, ns] = deal(zeros(size(BL,1),1));
    for e = 1:nE
        tau = abs(info.taus_raw(:)' / 1000 + TE(e) - TE(1));      % 1 x ndTEs
        Y = run.logS{e};                                           % nB x ndTEs
        if ~isempty(lnF), Y = Y - lnF{e}; end                      % raw data vs model x F
        if ~isempty(drop), Y(drop{e}) = NaN; end                   % left out for every condition
        fl = find(ctx.commonLong(:,e))';
        if ~isempty(fl)
            if nE > 1, P = BL(:,1) - BL(:,2)*TE(e) - BL(:,3)*tau(fl);
            else,      P = BL(:,1) - BL(:,2)*tau(fl); end
            [rl, nl] = accum(rl, nl, Y(:,fl) - P);
        end
        fs = find(ctx.commonShort(:,e))';
        if ~isempty(fs)
            P = repmat(BS(:,1), 1, numel(fs));
            if size(BS,2) > 1, P = P + BS(:,2)*tau(fs).^2; end
            P = P - R2*TE(e);
            [rs, ns] = accum(rs, ns, Y(:,fs) - P);
        end
    end
    nfl = nnz(run.long);  nfs = nnz(run.short);                    % the run's own regime fits
    cl = sqrt(nfl / max(nfl - size(BL,2), 1));  cs = sqrt(nfs / max(nfs - size(BS,2), 1));
    vl = cl * sqrt(rl ./ nl);  vs = cs * sqrt(rs ./ ns);           % NaN where no finite frame
    out = getenv('ZSHIM_RESID_DIR');
    if ~isempty(out)
        V = struct('subject', ctx.subject, 'condition', run.condition, 'vl', vl, 'vs', vs, ...
            'brainIdx', ctx.brainIdx, 'gridSize', ctx.gridSize, 'inferior', ctx.regions.inferior);
        save(fullfile(out, sprintf('%s__%s__drop%d.mat', ctx.subject, run.condition, sum(cellfun(@nnz, drop)))), '-struct', 'V');
    end
    [~, ml] = regionMedians(vl, ctx);  [~, ms] = regionMedians(vs, ctx);
    T = [sweepRows(run, ctx, 'residualLong', names, ml); sweepRows(run, ctx, 'residualShort', names, ms)];
end

function [s, n] = accum(s, n, R)
    ok = isfinite(R);  R(~ok) = 0;
    s = s + sum(R.^2, 2);  n = n + sum(ok, 2);
end
