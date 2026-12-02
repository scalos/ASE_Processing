function [lnF, drop] = zshimLogF(run, ctx)
% zshimLogF  The z-shim attenuation a dBCorr run divided its data by, at the brain voxels and raw
% frames: lnF{e} = ln F (nBrain x ndTEs, echo e of the run), and drop{e} = the voxel-frames the
% fitter left out (F < zshim_Fcut with F^2 weights, else F < zshim_Fmin).
%
% As ASE_fitting.m: F = zshimAttenuation(Gz, |tau|, slice thickness), tau = dTE + TE_e - TE_1 (s),
% with the run's joint Gz map (GzJoint) if it wrote one, else each echo's own (Gz_e<k>); voxels
% without a Gz estimate are not corrected (F = 1). Empty outputs if the run has no Gz maps.
    nE = numel(run.aseFiles);
    q = struct();  if isfield(run.cfgFit, 'quality'), q = run.cfgFit.quality; end
    weightF2 = ~isfield(q, 'zshim_weightF2') || isequal(q.zshim_weightF2, true);
    if weightF2, Fcut = getq(q, 'zshim_Fcut', 0.1); else, Fcut = getq(q, 'zshim_Fmin', 0.5); end
    G = readBrainMap(fullfile(run.dir, 'ase_fit_results_GzJoint.nii'), ctx);
    joint = ~isempty(G);
    [lnF, drop] = deal(cell(1, nE));
    TE = ctx.info.TEs(:)' / 1000;
    for e = 1:nE
        if ~joint
            G = readBrainMap(fullfile(run.dir, sprintf('ase_fit_results_Gz_e%d.nii', e)), ctx);
            if isempty(G), lnF = {};  drop = {};  return, end
        end
        tau = abs(ctx.info.taus_raw(:)' / 1000 + TE(e) - TE(1));          % 1 x ndTEs
        F = zshimAttenuation(repmat(G(:,1), 1, numel(tau)), repmat(tau, size(G,1), 1), ...
            ctx.info.sliceThk_m(e));                                        % nBrain x ndTEs
        F(isnan(F)) = 1;
        lnF{e} = log(F);
        drop{e} = F < Fcut;
    end
end

function v = getq(q, f, d)
    if isfield(q, f) && ~isempty(q.(f)), v = q.(f); else, v = d; end
end
