function T = metricZshimInfo(run, ctx)
% metricZshimInfo  What the z-shim correction costs in precision (zshimInfoLong, zshimInfoShort,
% zshimInfoLow; sweepMetricInfo).
%
% A dBCorr run fits S / F, so a voxel-frame with attenuation F carries noise sigma / F, and the fit
% weights it by w (F^2 with zshim_weightF2, else 1; 0 where it was left out: F below zshim_Fcut, or
% zshim_Fmin without F^2 weights). The precision of a weighted average over a regime's frames is that
% of n_eff = (sum w)^2 / sum(w^2 / F^2) frames of full signal (F^2 weights: n_eff = sum F^2). Per voxel
% and regime, I = n_eff / n, n = the frames in the run's own regime fit:
%   I = 1      no loss (every run without dBCorr: F is not used)
%   I = 0.5    the precision of half the frames: standard errors about 1/sqrt(I) = 1.4 times larger
% Region medians of I for each regime, and zshimInfoLow: the fraction of the region's voxels with
% I < 0.5 in the long regime (where F is lowest). The parameters are not averages, but they scale the
% same way. Without Gz maps in a dBCorr run: an error, as for the residual.
    names = fieldnames(ctx.regions);
    nB = numel(ctx.brainIdx);
    isDB = isfield(run.cfgFit, 'dBCorr') && isequal(run.cfgFit.dBCorr, true);
    if ~isDB
        [IL, IS] = deal(ones(nB, 1));
    else
        [lnF, drop] = zshimLogF(run, ctx);
        assert(~isempty(lnF), 'metricZshimInfo: dBCorr run %s has no Gz maps.', run.dir);
        q = struct();  if isfield(run.cfgFit, 'quality'), q = run.cfgFit.quality; end
        weightF2 = ~isfield(q, 'zshim_weightF2') || isequal(q.zshim_weightF2, true);
        IL = info(run.long);  IS = info(run.short);
    end
    [~, mL] = regionMedians(IL, ctx);  [~, mS] = regionMedians(IS, ctx);
    low = nan(numel(names), 1);
    for i = 1:numel(names)
        x = IL(ctx.regions.(names{i}));  x = x(isfinite(x));
        if ~isempty(x), low(i) = mean(x < 0.5); end
    end
    T = [sweepRows(run, ctx, 'zshimInfoLong', names, mL); sweepRows(run, ctx, 'zshimInfoShort', names, mS); ...
         sweepRows(run, ctx, 'zshimInfoLow', names, low)];

    function I = info(R)
        % R: the regime's frames (ndTEs x echoes); I per brain voxel (NaN without frames)
        [sw, sw2] = deal(zeros(nB, 1));  n = 0;
        for e = 1:min(size(R, 2), numel(lnF))
            f = find(R(:, e))';
            if isempty(f), continue, end
            F = exp(lnF{e}(:, f));
            if weightF2, w = F.^2; else, w = ones(size(F)); end
            w(drop{e}(:, f)) = 0;
            sw = sw + sum(w, 2);
            sw2 = sw2 + sum(w.^2 ./ max(F, eps).^2, 2);
            n = n + numel(f);
        end
        if n == 0, I = nan(nB, 1); return, end
        I = (sw.^2 ./ max(sw2, eps)) / n;
        I(sw == 0) = 0;                                         % every frame left out
    end
end
