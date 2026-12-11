function f = sweepSessionFile(sessDir, name)
% sweepSessionFile  A sweep's file in a session folder: <sessDir>/sweeps/<sweep>/<name> (since
% 2026-12-02), else <sessDir>/<name> (sweeps run before then). '' when neither exists.
    d = dir(fullfile(sessDir, 'sweeps', '*', name));
    if ~isempty(d), f = fullfile(d(1).folder, d(1).name); return, end
    f = fullfile(sessDir, name);
    if ~isfile(f), f = ''; end
end
