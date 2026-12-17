function v = aseSessionName(key)
% aseSessionName  A session file name from the settings (config/schema.json < study file), for
% functions called without it: aseSessionName('brainMaskName'), or a derived ASE-grid name
% aseSessionName('segNames_grid') (a cell, from lib/aseConfig.py session_files).
% The pipeline passes names explicitly; this is the fallback for interactive calls. Cached per session
% of MATLAB (clear aseSessionName to reread).
    persistent C
    if isempty(C), C = aseLoadConfig(); end
    if isfield(C.ase.files, key)
        v = C.ase.files.(key);
    elseif isfield(C.anatomy, key)
        v = C.anatomy.(key);
    elseif isfield(C, 'x_sessionFiles') && isfield(C.x_sessionFiles, key)
        v = cellstr(C.x_sessionFiles.(key));
    else
        error('aseSessionName:unknown', 'no session file setting %s', key);
    end
end
