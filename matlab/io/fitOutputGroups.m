function out = fitOutputGroups(outPref, groups, overwrite)
% fitOutputGroups  Where a fit run's outputs go (docs/outputs.md, Fit runs). outPref is
% <run folder>/<prefix> (e.g. .../fits/20261214_101430/ase_fit_results); each output group has its own
% folder, <run folder>/<group>/, made when first asked for:
%   out.has('maps')      true when the group is in groups (ase.fit.fitOutputs)
%   out.hasAny({...})    true when any of them is
%   out.pref('maps')     <run folder>/maps/<prefix> (the folder is created)
%   out.ow('maps')       true when the group is in overwrite (ase.fit.overwriteOpts)
% The manifest stays at <run folder>/<prefix>_manifest.json and lists every file's absolute path.
    [runDir, prefix] = fileparts(char(outPref));
    if isempty(runDir), runDir = pwd; end
    groups = cellstr(groups);  overwrite = cellstr(overwrite);
    out.runDir = runDir;
    out.prefix = prefix;
    out.has = @(g) any(strcmp(groups, g));
    out.hasAny = @(gs) any(ismember(groups, cellstr(gs)));
    out.ow = @(g) any(strcmp(overwrite, g));
    out.pref = @(g) groupPref(runDir, g, prefix);
end

function p = groupPref(runDir, g, prefix)
    d = fullfile(runDir, g);
    if ~isfolder(d), mkdir(d); end
    p = fullfile(d, prefix);
end
