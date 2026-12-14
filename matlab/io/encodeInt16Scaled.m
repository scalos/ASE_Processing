function [q, slope] = encodeInt16Scaled(data, mask)
% encodeInt16Scaled  Positive signal as int16 with one scale factor; 0 marks "no value".
%   [q, slope] = encodeInt16Scaled(data, mask)
%   data : X x Y x Z x N (any numeric class); NaN, Inf and values <= 0 mark excluded entries
%   mask : X x Y x Z logical (or empty = every voxel); voxels outside it are set to 0
%   q    : int16, same size; data ~= double(q)*slope where q > 0, and q == 0 where the entry has no
%          value (excluded, non-positive, or outside the mask). A positive value never rounds to 0.
%   slope: scale (NIfTI scl_slope; scl_inter is 0), chosen so the largest kept value maps to 32000.
% Used for the fit's aseSorted file (docs/outputs.md). Relative rounding error is slope/(2*value):
% under 2e-4 for values above 1/10 of the maximum.
    if nargin < 2, mask = []; end
    sz = size(data);  sz(end+1:4) = 1;
    keep = isfinite(data) & data > 0;
    if ~isempty(mask)
        mask = logical(mask);
        assert(isequal(size(mask), sz(1:3)), 'encodeInt16Scaled: mask is %s, data is %s.', ...
            mat2str(size(mask)), mat2str(sz(1:3)));
        keep = keep & repmat(mask, [1 1 1 sz(4)]);
    end
    if any(keep(:))
        mx = double(max(data(keep)));
    else
        mx = 1;
    end
    slope = mx / 32000;
    q = zeros(size(data), 'int16');
    v = round(double(data(keep)) / slope);
    q(keep) = int16(min(max(v, 1), 32767));
end
