function T = metricRoiChange(run, ctx)
% metricRoiChange  ROI-level change against the reference condition of the same subject (region
% "roi"; sweepMetricInfo): roiAbsDiff_<p> and roiDiff_OEF (medians over ROIs finite in both),
% roiFinite_OEF, roiLost_OEF. From the runs' ROI tables (ROI fits of the region-mean signal). No rows
% without a ROI table or without a reference run for the subject.
    T = table();
    f = fullfile(run.dir, 'ase_fit_results_ROI_Stats.csv');
    if ~isfile(f) || isempty(ctx.ref), return, end
    fr = fullfile(ctx.ref.dir, 'ase_fit_results_ROI_Stats.csv');
    if ~isfile(fr), return, end
    A = readtable(f, 'TextType', 'string');  B = readtable(fr, 'TextType', 'string');
    [~, ia, ib] = intersect(A.Row, B.Row, 'stable');
    A = A(ia,:);  B = B(ib,:);
    for p = {'OEF','R2P','vCBV'}
        d = A.(p{1}) - B.(p{1});  d = d(isfinite(d));
        v = NaN;  if ~isempty(d), v = median(abs(d)); end
        T = [T; sweepRows(run, ctx, ['roiAbsDiff_' p{1}], {'roi'}, v)]; %#ok<AGROW>
        if strcmp(p{1}, 'OEF')
            s = NaN;  if ~isempty(d), s = median(d); end
            T = [T; sweepRows(run, ctx, 'roiDiff_OEF', {'roi'}, s)]; %#ok<AGROW>
        end
    end
    T = [T; sweepRows(run, ctx, 'roiFinite_OEF', {'roi'}, nnz(isfinite(A.OEF))); ...
            sweepRows(run, ctx, 'roiLost_OEF', {'roi'}, nnz(isfinite(B.OEF) & ~isfinite(A.OEF)))];
end
