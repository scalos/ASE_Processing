function T = metricRepMismatch(run, ctx)
% metricRepMismatch  Agreement of the two repetitions at the same dTE (repMismatch_e<k>;
% sweepMetricInfo): per voxel, RMS over the sweep points of (ln S_rep1 - ln S_rep2) / sqrt(2), on
% the points whose frames every run of the comparison set keeps (ctx.commonUse), in the run's own images. It measures
% misalignment between repetitions directly, without the fit. With more than two repetitions, every
% pair of consecutive repetitions counts.
    names = fieldnames(ctx.regions);
    R = ctx.info.repInds;                                          % nReps x nSweep raw frames
    T = table();
    for e = 1:numel(run.logS)                                      % echoes the run used
        s = zeros(size(run.logS{e},1),1);  n = s;
        for r = 1:size(R,1)-1
            ok = ctx.commonUse(R(r,:)) & ctx.commonUse(R(r+1,:));
            D = (run.logS{e}(:, R(r,ok)) - run.logS{e}(:, R(r+1,ok))) / sqrt(2);
            f = isfinite(D);  D(~f) = 0;
            s = s + sum(D.^2, 2);  n = n + sum(f, 2);
        end
        [~, m] = regionMedians(sqrt(s ./ n), ctx);
        T = [T; sweepRows(run, ctx, sprintf('repMismatch_e%d', e), names, m)]; %#ok<AGROW>
    end
end
