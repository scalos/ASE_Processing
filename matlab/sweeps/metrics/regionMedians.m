function [names, med] = regionMedians(v, ctx)
% regionMedians  Median (NaN omitted) of a per-voxel vector (brain voxels, ctx.brainIdx order) in
% each region of ctx.regions (logical vectors over the brain voxels). NaN where a region has no
% finite value.
    names = fieldnames(ctx.regions);
    med = nan(numel(names), 1);
    for i = 1:numel(names)
        x = v(ctx.regions.(names{i}));  x = x(isfinite(x));
        if ~isempty(x), med(i) = median(x); end
    end
end
