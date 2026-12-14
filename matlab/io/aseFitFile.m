function f = aseFitFile(run, key)
% aseFitFile  A fit run's output by its manifest key ('OEF', 'Gz_e1', 'ROI_Stats', 'CoeffsLong' ...), as a
% path here, or '' when the run has none.
%   run: the run folder, or a struct with .dir (and .manifest, the run's manifest, when already read)
% The manifest's paths are absolute on the machine that wrote it (the cluster, a local run); the file is
% looked up by its name in the run folder and in its group folders (maps/, model/, quality/, zshim/,
% tables/; runs since 2026-12-14), so a run copied or mirrored elsewhere is read the same way. Runs written
% before then are flat and without extensions in some paths: <prefix>_<key>.nii[.gz] / .csv in the run folder.
    if isstruct(run), d = char(run.dir); else, d = char(run); end
    man = [];
    if isstruct(run) && isfield(run, 'manifest'), man = run.manifest; end
    if isempty(man)
        m = dir(fullfile(d, '*_manifest.json'));
        if ~isempty(m), man = jsondecode(fileread(fullfile(d, m(1).name))); end
    end
    name = '';
    if isstruct(man) && isfield(man, 'paths') && isfield(man.paths, key)
        [~, n, e] = fileparts(char(string(man.paths.(key))));
        name = [n e];
    end
    if isempty(name)                                   % not in the manifest: the default prefix
        name = ['ase_fit_results_' key];
    end
    f = '';
    for g = {'', 'maps', 'model', 'quality', 'zshim', 'tables'}
        f = existingFile(fullfile(d, g{1}, name));
        if ~isempty(f), return, end
    end
end

function f = existingFile(file)
% file itself, or the same NIfTI with .nii.gz / .nii (fit runs before 2026-12-08 recorded no extension)
    if isfile(file), f = file; return, end
    base = file;
    if endsWith(base, '.nii.gz'), base = base(1:end-7); elseif endsWith(base, '.nii'), base = base(1:end-4); end
    for ext = {'.nii.gz', '.nii', '.csv', '.csv.gz'}
        if isfile([base ext{1}]), f = [base ext{1}]; return, end
    end
    f = '';
end
