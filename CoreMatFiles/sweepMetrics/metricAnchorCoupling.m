function T = metricAnchorCoupling(run, ctx)
% metricAnchorCoupling  How much the anchors' motion estimates follow dTE (contrast read as motion),
% for the anchor window the run used (anchorWindow, coupling*; region "subject"; sweepMetricInfo).
%
% Anchors are the sweep frames with dTE <= the window (the run's decision: anchorFrames,
% settings.anchorMaxDTE_ms); their 3dvolreg parameters come from the window's own registration next to
% the run's decision (ase_e1_mc_anchor_w<W>.1D, a sweep's anchor window) or the session's
% (ase_e1_mc_anchor.1D). Per parameter p (roll, pitch, yaw: degrees; dS, dL, dP: mm), fitted over the
% anchors:  p = offset per repetition + b1 t + b2 t^2 (slow drift, t = frame / frames) + k dTE.
%   couplingSlope_<p>   k, per ms of dTE
%   couplingShare_<p>   the share of the drift-free variation explained by dTE (partial R^2)
%   couplingSpread_<p>  |k| x window: the systematic change across the anchors' dTE range
%   couplingSpread_vox  the spreads combined, approximately, in voxels: translations / voxel size,
%                       rotations x 70 mm (a typical radius) / voxel size (pitch, roll: through-slice;
%                       yaw: in-plane), added in quadrature
% Real motion does not follow the dTE schedule (dTE is interleaved in time), so a coupling that grows
% with the window is ASE contrast read as motion. The repetition mismatch cannot see it: both
% repetitions share the schedule. No rows without a decision with anchors or their parameters.
    T = table();
    d = run.decision;
    if isempty(d) || ~isfield(d, 'anchorFrames') || ~isfield(d, 'settings') || ~isfield(d.settings, 'anchorMaxDTE_ms')
        return
    end
    W = d.settings.anchorMaxDTE_ms;  fr = d.anchorFrames(:);
    f = fullfile(fileparts(run.decisionFile), sprintf('ase_e1_mc_anchor_w%s.1D', num2str(W)));
    if ~isfile(f), f = fullfile(ctx.sessDir, 'ase_e1_mc_anchor.1D'); end
    if ~isfile(f), return, end
    P = readmatrix(f, 'FileType', 'text', 'CommentStyle', '#');
    if size(P, 1) ~= numel(fr) || size(P, 2) < 7, return, end
    X = P(:, 2:7);                                         % roll pitch yaw dS dL dP (3dvolreg -dfile)
    nm = {'roll','pitch','yaw','dS','dL','dP'};
    R = ctx.info.repInds;  nAll = numel(R);
    dte = ctx.info.taus_raw(fr + 1);  dte = dte(:);
    t = fr / nAll;
    rep = zeros(numel(fr), 1);
    for r = 1:size(R, 1), rep(ismember(fr + 1, R(r, :))) = r; end
    A0 = [ones(numel(fr),1), t, t.^2];
    for r = 2:size(R, 1), A0 = [A0, double(rep == r)]; end %#ok<AGROW>
    A1 = [A0, dte];
    v = nan(3, 6);
    if numel(fr) > size(A1, 2) && numel(unique(dte)) > 1
        for j = 1:6
            y = X(:, j);
            r0 = y - A0 * (A0 \ y);  c = A1 \ y;  r1 = y - A1 * c;
            v(:, j) = [c(end); 1 - sum(r1.^2) / max(sum(r0.^2), eps); abs(c(end)) * W];
        end
    end
    vox = d.voxel_mm(:)';  if numel(vox) < 3, vox = [1.72 1.72 4.8]; end
    rad = 70 * pi / 180;                                   % mm per degree at 70 mm
    sv = sqrt((v(3,5)/vox(1))^2 + (v(3,6)/vox(2))^2 + (v(3,4)/vox(3))^2 + ...
              (v(3,2)*rad/vox(3))^2 + (v(3,1)*rad/vox(3))^2 + (v(3,3)*rad/vox(1))^2);
    names = [{'anchorWindow'}, strcat('couplingSlope_', nm), strcat('couplingShare_', nm), ...
             strcat('couplingSpread_', nm), {'couplingSpread_vox'}];
    vals = [W, v(1,:), v(2,:), v(3,:), sv];
    for i = 1:numel(names)
        T = [T; sweepRows(run, ctx, names{i}, {'subject'}, vals(i))]; %#ok<AGROW>
    end
end
