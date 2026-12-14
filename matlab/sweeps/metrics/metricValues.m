function T = metricValues(run, ctx)
% metricValues  Voxel medians of the parameter maps per region (OEF, R2P, vCBV, R2; sweepMetricInfo).
% The maps as the run wrote them (physiological bounds applied by the fitter).
    names = fieldnames(ctx.regions);
    T = table();
    for p = {'OEF','R2P','vCBV','R2'}
        V = readBrainMap(aseFitFile(run, p{1}), ctx);
        if isempty(V), continue, end
        [~, m] = regionMedians(V(:,1), ctx);
        T = [T; sweepRows(run, ctx, p{1}, names, m)]; %#ok<AGROW>
    end
end
