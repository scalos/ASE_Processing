function T = metricZshim(run, ctx)
% metricZshim  Z-shim gradient estimates of the run (gzEchoDiff, gzAvailable; sweepMetricInfo):
% |Gz_e1 - Gz_e2| (uT/m, voxel median) and the fraction of the region with a finite Gz in every echo.
% Needs the Gz_e<k> maps (quality.zshimEstimate); without them, no rows. zshimPass: the fraction of the
% region the quality mask's z-shim checks keep (region zshimOK, aseSweepCollect addZshimRegions; the
% same voxels for every condition of the subject).
    names = fieldnames(ctx.regions);
    G = [];
    for e = 1:numel(run.logS)                                      % echoes the run used
        g = readBrainMap(fullfile(run.dir, sprintf('ase_fit_results_Gz_e%d.nii', e)), ctx);
        if isempty(g), T = table(); return, end
        G = [G g]; %#ok<AGROW>
    end
    av = double(all(isfinite(G), 2));
    fr = nan(numel(names),1);
    for i = 1:numel(names), fr(i) = mean(av(ctx.regions.(names{i}))); end
    T = sweepRows(run, ctx, 'gzAvailable', names, fr);
    if isfield(ctx.regions, 'zshimOK')
        ok = ctx.regions.zshimOK;  pf = nan(numel(names),1);
        for i = 1:numel(names), pf(i) = mean(ok(ctx.regions.(names{i}))); end
        T = [T; sweepRows(run, ctx, 'zshimPass', names, pf)];
    end
    if size(G,2) > 1
        [~, m] = regionMedians(abs(G(:,1) - G(:,2)), ctx);
        T = [T; sweepRows(run, ctx, 'gzEchoDiff', names, m)];
    end
end
