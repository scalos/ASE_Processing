function T = metricFrameUse(run, ctx)
% metricFrameUse  What the run used (region "subject"; sweepMetricInfo): nExcluded, repsDropped,
% corrected, nLong, nShort, nCommonLong, nCommonShort.
    corrected = NaN;  reps = NaN;
    if ~isempty(run.decision)
        corrected = double(isfield(run.decision, 'applied') && ~strcmp(run.decision.applied, 'none'));
        reps = 0;  if isfield(run.decision, 'repetitionsDropped'), reps = numel(run.decision.repetitionsDropped); end
    end
    v = [nnz(~run.use), reps, corrected, nnz(run.long), nnz(run.short), nnz(ctx.commonLong), nnz(ctx.commonShort)];
    m = {'nExcluded','repsDropped','corrected','nLong','nShort','nCommonLong','nCommonShort'};
    T = table();
    for i = 1:numel(m), T = [T; sweepRows(run, ctx, m{i}, {'subject'}, v(i))]; end %#ok<AGROW>
end
