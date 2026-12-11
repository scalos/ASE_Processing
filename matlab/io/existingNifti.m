function f = existingNifti(file)
% existingNifti  The file itself, or the same name with .nii or .nii.gz, whichever exists ('' if none).
% Fit runs wrote .nii before 2026-12-08 and .nii.gz since (fit option compressOutputs).
    file = char(file);
    if isfile(file), f = file; return, end
    base = file;
    if endsWith(base, '.nii.gz'), base = base(1:end-7); elseif endsWith(base, '.nii'), base = base(1:end-4); end
    for ext = {'.nii.gz', '.nii'}
        if isfile([base ext{1}]), f = [base ext{1}]; return, end
    end
    f = '';
end
