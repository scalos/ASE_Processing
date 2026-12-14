function I = sweepMetricInfo()
% sweepMetricInfo  The calibration sweep metrics: name, unit, role and how conditions are compared
% (docs/calibration-sweep-plan.md). Used by aseSweepCollect for summaries and the figure.
%
% role:    decision (chooses a setting) | context (reported next to it)
% compare: relative   per subject, value / reference - 1 (shown in %)
%          difference per subject, value - reference
%          absolute   the value itself
% Metric functions (same folder) return rows with these names; "<name>_e<k>" is the per-echo form.
    m = {
    % name                unit          role        compare       description
    'residualLong',       'log units',  'decision', 'relative',   'RMS residual of the long-regime fit on the comparison set (pairwise, the default: frames the condition and the reference both use in that regime; all: frames every condition uses), corrected for the run''s own fit size (sqrt(n/(n-p))), voxel median; dBCorr runs: on the raw images with the z-shim attenuation put back, and voxel-frames a dBCorr run of the set dropped are left out for both / all'
    'residualShort',      'log units',  'decision', 'relative',   'RMS residual of the short-regime fit on the comparison set, corrected for the run''s own fit size, voxel median'
    'repMismatch',        'log units',  'decision', 'relative',   'RMS difference of ln S between the two repetitions at the same dTE, on pairs every condition keeps, divided by sqrt(2), voxel median'
    'gzEchoDiff',         'uT/m',       'decision', 'difference', '|Gz echo 1 - Gz echo 2|, voxel median (needs quality.zshimEstimate)'
    'zshimInfoLong',      'fraction',   'context',  'absolute',   'precision kept by the z-shim correction in the long regime: n_eff / n per voxel, n_eff = (sum w)^2 / sum(w^2/F^2) over the regime frames (F^2 weights: sum F^2; frames left out: w = 0), voxel median; 1 without dBCorr; standard errors grow about 1/sqrt of it'
    'zshimInfoShort',     'fraction',   'context',  'absolute',   'the same in the short regime'
    'zshimInfoLow',       'fraction',   'context',  'absolute',   'fraction of the region''s voxels keeping less than half the long-regime precision (zshimInfoLong < 0.5)'
    'anchorWindow',       'ms',         'context',  'absolute',   'the anchor window of the run''s motion decision (motionAnchorMaxDTE)'
    'couplingSlope',      'per ms',     'context',  'absolute',   'anchors'' motion estimate per ms of dTE, slow drift removed (deg/ms for roll, pitch, yaw; mm/ms for dS, dL, dP): ASE contrast read as motion'
    'couplingShare',      'fraction',   'context',  'absolute',   'share of the anchors'' drift-free motion variation explained by dTE (partial R^2)'
    'couplingSpread',     'deg, mm, vox','context', 'absolute',   '|slope| x window: the systematic change across the anchors'' dTE range; _vox: combined, approximately, in voxels (rotations at 70 mm)'
    'gzAvailable',        'fraction',   'context',  'absolute',   'fraction of the region with a finite Gz for every echo'
    'zshimPass',          'fraction',   'context',  'absolute',   'fraction of the region kept by the quality mask''s z-shim checks (bits 6-8: Gz at the grid edge, echo Gz differing by more than zshimEcho_maxDiff, too many long frames below zshim_Fmin), from the reference run''s per-echo maps; the regions zshimOK and inferiorZshimOK hold those voxels'
    'nExcluded',          'frames',     'context',  'absolute',   'frames excluded by the frame use of the run'
    'repsDropped',        'repetitions','context',  'absolute',   'repetitions dropped by the motion decision'
    'corrected',          '0/1',        'context',  'absolute',   '1 if the run used motion-corrected images'
    'nLong',              'frames',     'context',  'absolute',   'frames (all echoes) in the long-regime fit'
    'nShort',             'frames',     'context',  'absolute',   'frames in the short-regime fit'
    'nCommonLong',        'frames',     'context',  'absolute',   'frames scored in the long regime (the comparison set: with pairwise sets, the condition''s and the reference''s common frames)'
    'nCommonShort',       'frames',     'context',  'absolute',   'frames scored in the short regime'
    'OEF',                '',           'context',  'difference', 'voxel median of the OEF map'
    'R2P',                '1/s',        'context',  'difference', 'voxel median of the R2'' map'
    'vCBV',               '',           'context',  'difference', 'voxel median of the vCBV map'
    'R2',                 '1/s',        'context',  'difference', 'voxel median of the R2 map'
    'roiAbsDiff_OEF',     '',           'context',  'absolute',   'median over ROIs of |OEF - reference OEF| (ROI fits)'
    'roiDiff_OEF',        '',           'context',  'absolute',   'median over ROIs of OEF - reference OEF'
    'roiAbsDiff_R2P',     '1/s',        'context',  'absolute',   'median over ROIs of |R2'' - reference|'
    'roiAbsDiff_vCBV',    '',           'context',  'absolute',   'median over ROIs of |vCBV - reference|'
    'roiFinite_OEF',      'ROIs',       'context',  'absolute',   'ROIs with a finite OEF'
    'roiLost_OEF',        'ROIs',       'context',  'absolute',   'ROIs with a finite OEF in the reference but not here'
    };
    I = cell2table(m, 'VariableNames', {'metric','unit','role','compare','description'});
end
