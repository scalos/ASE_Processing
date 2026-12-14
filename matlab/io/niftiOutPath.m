function [outPath, base] = niftiOutPath(outFile, compressed)
% niftiOutPath  The file niftiwrite makes from outFile, with or without compression.
%   [outPath, base] = niftiOutPath(outFile, compressed)
%   outFile may carry .nii or .nii.gz or no extension. base is outFile without the extension
%   (pass it to niftiwrite, which adds .nii, and .gz when 'Compressed' is true); outPath is the
%   file that results: base.nii or base.nii.gz.
    outFile = char(outFile);
    if endsWith(outFile, '.nii.gz')
        base = outFile(1:end-7);
    elseif endsWith(outFile, '.nii')
        base = outFile(1:end-4);
    else
        base = outFile;
    end
    if compressed
        outPath = [base '.nii.gz'];
    else
        outPath = [base '.nii'];
    end
end
