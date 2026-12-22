function makeRegionSeg(allSubjDir, subjects, opts)
% makeRegionSeg  Write each subject's WM / GM / BS segmentation for ROI fits of whole regions:
% <subject>/<aseSubjDir>/<aseGridDir>/anat_fs_wmgmbs_ase.nii.gz, on the same 1 mm grid (and header) as
% aparc+aseg on the ASE grid (the first segNames entry; older sessions: anat_fs_aparc_aseg[_al]_ase.nii.gz
% at the top level, the result then written beside it), codes from
% calibration/luts/wmgmbs_lut.txt:
%   60001 WM : 2, 41 (cerebral white matter)
%   60002 GM : cortex 3, 42, 1000-2999 (aparc) and deep GM 10 11 12 13 17 18 26 28 / 49 50 51 52
%              53 54 58 60 (thalamus, caudate, putamen, pallidum, hippocampus, amygdala, accumbens,
%              ventral DC; left / right)
%   60003 BS : 16 (Brain-Stem)
% Use it in a fit with aseFit.sh --segNames "...,anat_fs_wmgmbs" --segLUTs "...,<repo>/calibration/luts/wmgmbs_lut.txt".
%
% From the repository folder (it needs matlab/ on the path for the settings):
%   matlab -batch "addpath(genpath('matlab')); addpath('Scripts'); makeRegionSeg('<allSubjDir>')"
%   makeRegionSeg('/path/to/ase', ["mdh198_250412","bch044_250809","bch046_250816"])
%   makeRegionSeg('/path/to/ase')            % every subject of <allSubjDir>/datalist_ase
    arguments
        allSubjDir (1,:) char
        subjects string = strings(0,1)
        opts.aseSubjDir (1,:) char = 'session_ase'
        opts.outName (1,:) char = ''                   % session-relative; empty: <aseGridDir>/anat_fs_wmgmbs<segSuffix>.nii.gz
        opts.dataList (1,:) char = 'datalist_ase'
    end
    assert(~isempty(allSubjDir) && isfolder(allSubjDir), 'makeRegionSeg: allSubjDir is not a folder: "%s"', allSubjDir);
    if isempty(subjects)
        L = strtrim(splitlines(fileread(fullfile(allSubjDir, opts.dataList))));
        L = L(~startsWith(L, '#') & strlength(L) > 0);
        subjects = string(cellfun(@strtok, L, 'UniformOutput', false));
    end
    for s = subjects(:)'
        sd = fullfile(allSubjDir, char(s), opts.aseSubjDir);
        g = hemoSessionName('segNames_grid');  outName = opts.outName;
        cands = {g{1}, 'anat_fs_aparc_aseg_ase.nii.gz', 'anat_fs_aparc_aseg_al_ase.nii.gz'};   % new layout, older ones
        k = find(cellfun(@(c) isfile(fullfile(sd, c)), cands), 1);
        if isempty(k)
            warning('makeRegionSeg:missing', '%s: no aparc+aseg in ASE space (looked for %s); skipped.', s, ...
                strjoin(cands, ', '));
            continue
        end
        src = fullfile(sd, cands{k});
        if isempty(outName)                            % beside the aparc+aseg it was made from
            outName = fullfile(fileparts(cands{k}), 'anat_fs_wmgmbs_ase.nii.gz');
        end
        info = niftiinfo(src);
        a = round(double(niftiread(info)));
        out = zeros(size(a), 'int32');
        out(ismember(a, [2 41])) = 60001;
        out(ismember(a, [3 42]) | (a >= 1000 & a < 3000) | ...
            ismember(a, [10 11 12 13 17 18 26 28 49 50 51 52 53 54 58 60])) = 60002;
        out(a == 16) = 60003;
        info.Datatype = 'int32';  info.BitsPerPixel = 32;
        info.MultiplicativeScaling = 1;  info.AdditiveOffset = 0;
        f = fullfile(sd, outName);
        niftiwrite(out, regexprep(f, '\.gz$', ''), info, 'Compressed', true);
        writeProvenance(f, src);
        fprintf('%s: wrote %s (WM %d, GM %d, BS %d voxels at 1 mm)\n', s, f, nnz(out == 60001), nnz(out == 60002), nnz(out == 60003));
    end
end

function writeProvenance(f, src)
% the provenance record of the new file (lib/hemoProvenance.py; docs/outputs.md), so fits can
% tell when it no longer matches the aparc+aseg it was made from
    repo = fileparts(fileparts(mfilename('fullpath')));
    [st, code] = system(sprintf('git -C "%s" rev-parse --short HEAD', repo));
    code = strtrim(code);  if st ~= 0, code = 'unknown'; end
    cmd = sprintf(['python3 "%s" write "%s" --madeBy makeRegionSeg --input "%s" --code "%s" ' ...
        '--setting "labels=60001 WM: 2 41; 60002 GM: 3 42 1000-2999 10 11 12 13 17 18 26 28 49 50 51 52 53 54 58 60; 60003 BS: 16"'], ...
        fullfile(repo, 'lib', 'hemoProvenance.py'), f, src, code);
    [st, out] = system(cmd);
    assert(st == 0, 'makeRegionSeg: could not write the provenance record of %s:\n%s', f, out);
end
