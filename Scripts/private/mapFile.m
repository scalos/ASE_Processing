function f = mapFile(runDir, name)
    d = dir(fullfile(runDir, "*_" + name + ".nii*"));
    d = d(~startsWith({d.name}, '._'));
    f = "";
    if isscalar(d), f = string(fullfile(d.folder, d.name)); end
end
