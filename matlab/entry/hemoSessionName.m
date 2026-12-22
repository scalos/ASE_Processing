function v = hemoSessionName(key)
% hemoSessionName  A session file name from the settings (config/schema.json < study file), for
% functions called without it: hemoSessionName('brainMaskName'), or a derived ASE-grid name
% hemoSessionName('segNames_grid') (a cell, from lib/hemoConfig.py session_files).
% The pipeline passes names explicitly; this is the fallback for interactive calls. Cached per session
% of MATLAB (clear hemoSessionName to reread).
    persistent C
    if isempty(C), C = hemoLoadConfig(); end
    if isfield(C.ase.files, key)
        v = C.ase.files.(key);
    elseif isfield(C.anatomy, key)
        v = C.anatomy.(key);
    elseif isfield(C, 'x_sessionFiles') && isfield(C.x_sessionFiles, key)
        v = cellstr(C.x_sessionFiles.(key));
    else
        error('hemoSessionName:unknown', 'no session file setting %s', key);
    end
end
