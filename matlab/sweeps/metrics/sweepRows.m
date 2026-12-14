function T = sweepRows(run, ctx, metric, regions, values)
% sweepRows  Metric rows in the common format: subject, condition, metric, region, value.
%   T = sweepRows(run, ctx, 'residualLong', {'brain','wm'}, [0.021 0.018])
    regions = cellstr(regions);  values = double(values(:));
    n = numel(values);
    assert(numel(regions) == n || isscalar(regions), 'sweepRows: one region per value.');
    if isscalar(regions), regions = repmat(regions, n, 1); end
    T = table(repmat(string(ctx.subject), n, 1), repmat(string(run.condition), n, 1), ...
        repmat(string(metric), n, 1), string(regions(:)), values, ...
        'VariableNames', {'subject','condition','metric','region','value'});
end
