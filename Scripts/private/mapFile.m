function f = mapFile(runDir, name)
% A fit run's map by name (OEF, SNR_e1 ...), "" when the run has none: in the run folder (runs before
% 2026-12-14) or one of its group folders (maps/, model/, quality/, zshim/).
    f = "";
    for g = ["", "maps", "model", "quality", "zshim"]
        d = dir(fullfile(runDir, g, "*_" + name + ".nii*"));
        d = d(~startsWith({d.name}, '._'));
        if isscalar(d), f = string(fullfile(d.folder, d.name)); return, end
    end
end
