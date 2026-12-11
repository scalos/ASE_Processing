function msgs = zshimQCCheck(dBCorr, q, nEchos)
% zshimQCCheck  Settings that weaken the z-shim quality control of a dB-corrected fit.
%   msgs = zshimQCCheck(dBCorr, q, nEchos)
%
% Per-echo dB correction (dBCorr) is safe only where the gradient estimate holds: the calibration
% sweep (stage 2, decisions.md 2026-12-07) showed it improves the fit on voxels passing the z-shim
% checks (bits 6-8) and worsens it where echo 2's estimate fails, which those checks flag. This lists
% every setting of the resolved quality block q (qualityDefaults) that switches the checks off, makes
% them looser than the calibrated reference, or that another setting makes impossible to evaluate.
% Nothing is refused: ASE_fitting warns with each message and records them in the manifest.
%
% nEchos: the echoes the fit uses (after nEchosUsed). Returns a cell of messages (empty: none, or no
% dBCorr).

    msgs = {};
    if ~dBCorr, return, end
    ref = qualityDefaults();        % the calibrated reference values (decisions.md, 2026-12-07)

    if ~q.enabled
        msgs{end+1} = ['quality.enabled is false: no voxel is excluded, so voxels where the z-shim ' ...
                       'gradient estimate fails are corrected and kept'];
    end
    off = {};
    if ~q.useZshimEdge, off{end+1} = 'useZshimEdge (bit 6)'; end
    if ~q.useZshimEcho, off{end+1} = 'useZshimEcho (bit 7)'; end
    if ~q.useZshimFrac, off{end+1} = 'useZshimFrac (bit 8)'; end
    if ~isempty(off)
        msgs{end+1} = sprintf('z-shim check(s) switched off: %s', strjoin(off, ', '));
    end
    % settings another setting invalidates
    if q.useZshimEcho && nEchos < 2
        msgs{end+1} = sprintf(['useZshimEcho (bit 7) cannot be evaluated: it compares the echoes'' Gz ' ...
                               'estimates and the fit uses %d echo'], nEchos);
    end
    if q.zshim_jointGz
        msgs{end+1} = ['zshim_jointGz is true: the correction and the edge check (bit 6) use one joint Gz; ' ...
                       'the checks were calibrated with each echo''s own Gz'];
    end
    % thresholds and inputs of the checks, against the calibrated reference
    if q.useZshimEcho && q.zshimEcho_maxDiff > ref.zshimEcho_maxDiff
        msgs{end+1} = sprintf('zshimEcho_maxDiff %g uT/m is looser than the calibrated %g', ...
                              q.zshimEcho_maxDiff, ref.zshimEcho_maxDiff);
    end
    if q.useZshimFrac && q.zshimFrac_max > ref.zshimFrac_max
        msgs{end+1} = sprintf('zshimFrac_max %g is looser than the reference %g', q.zshimFrac_max, ref.zshimFrac_max);
    end
    if q.useZshimFrac && q.zshim_Fmin < ref.zshim_Fmin
        msgs{end+1} = sprintf(['zshim_Fmin %g is below the reference %g: fewer frames count as heavily ' ...
                               'attenuated, so bit 8 flags less'], q.zshim_Fmin, ref.zshim_Fmin);
    end
    if q.useZshimEdge && ~isequal(q.zshim_GzRange(:).', ref.zshim_GzRange(:).')
        msgs{end+1} = sprintf('zshim_GzRange [%s] differs from the reference [%s]: the grid-edge check (bit 6) changes', ...
                              num2str(q.zshim_GzRange(:).'), num2str(ref.zshim_GzRange(:).'));
    end
    if q.zshim_Fcut < ref.zshim_Fcut
        msgs{end+1} = sprintf('zshim_Fcut %g is below the reference %g: more heavily attenuated frames are corrected', ...
                              q.zshim_Fcut, ref.zshim_Fcut);
    end
end
