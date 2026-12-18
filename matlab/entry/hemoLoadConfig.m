function [cfg, file] = hemoLoadConfig(file)
% The pipeline's merged settings (lib/hemoConfig.py), as a struct of sections: paths, acquisition,
% session, preproc, matlab, group, fit, slurm.
%
%   cfg = hemoLoadConfig(file)   file: a merged settings file (written by hemoConfig.py resolve, e.g. a fit
%                               run's config_full.json) is read as it is; a study file is merged with
%                               config/schema.json first (python3 lib/hemoConfig.py resolve).
%   cfg = hemoLoadConfig()       the default study file ($HEMO_CONFIG, else config/study.json), merged.
%
% The bash scripts always pass a merged file, so MATLAB itself never needs python3 there.
    if nargin < 1, file = ''; end
    file = char(file);
    if ~isempty(file)
        assert(isfile(file), 'Config file not found: %s', file);
        cfg = jsondecode(fileread(file));
        if isfield(cfg, 'x_resolved'), return, end       % already merged
    end
    repo = fileparts(fileparts(fileparts(mfilename('fullpath'))));   % repo (matlab/<area>/<file>)
    out = [tempname '.json'];
    cleanup = onCleanup(@() deleteIfThere(out));
    cmd = sprintf('python3 "%s" resolve --out "%s"', fullfile(repo, 'lib', 'hemoConfig.py'), out);
    if ~isempty(file), cmd = sprintf('%s --config "%s"', cmd, file); end
    [st, msg] = system(cmd);
    assert(st == 0, 'Could not merge the settings (%s): %s', cmd, strtrim(msg));
    cfg = jsondecode(fileread(out));
end

function deleteIfThere(f)
    if isfile(f), delete(f); end
end
