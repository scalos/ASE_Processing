function [outPath, enc] = writeAseSorted(templateHdr, data, outFile, opts)
% writeAseSorted  The combined ASE data the fit uses (frames in manifest order) for the viewer.
%   [outPath, enc] = writeAseSorted(templateHdr, data, outFile, ...)
%   data    : X x Y x Z x nFrames signal (after the z-shim correction, if any); NaN = excluded
%   outFile : path; extension optional (.nii.gz is written when 'compressed')
%   'encoding'  'int16' (default): int16 with scl_slope, 0 = no value (excluded entry, or outside
%                the mask); 'single': float32, NaN = no value
%   'mask'      X x Y x Z logical (empty = every voxel): voxels kept
%   'maskFile'  path of the mask, recorded in enc
%   enc     : struct recorded in the fit manifest (manifest.aseSorted): encoding, slope, noValue,
%             maskFile, frames
    arguments
        templateHdr
        data
        outFile
        opts.encoding {mustBeMember(opts.encoding, {'int16','single'})} = 'int16'
        opts.mask = []
        opts.maskFile = ''
        opts.compressed (1,1) logical = true
        opts.overwrite (1,1) logical = true
        opts.verbose (1,1) logical = false
    end
    sz = size(data);  sz(end+1:4) = 1;
    outPath = findGoodPath(niftiOutPath(outFile, opts.compressed), opts.overwrite);
    [~, base] = niftiOutPath(outPath, opts.compressed);
    hdr = templateHdr;
    hdr.ImageSize = sz(1:4);
    pd = hdr.PixelDimensions;  pd(end+1:4) = 1;
    hdr.PixelDimensions = pd(1:4);
    hdr.AdditiveOffset = 0;
    switch opts.encoding
        case 'int16'
            [V, slope] = encodeInt16Scaled(data, opts.mask);
            hdr.Datatype = 'int16';  hdr.BitsPerPixel = 16;
            hdr.MultiplicativeScaling = slope;
            noValue = 0;
        case 'single'
            V = single(data);
            if ~isempty(opts.mask)
                V(repmat(~logical(opts.mask), [1 1 1 sz(4)])) = NaN;
            end
            V(~(V > 0)) = NaN;                               % same rule as the int16 encoding
            slope = 1;
            hdr.Datatype = 'single';  hdr.BitsPerPixel = 32;
            hdr.MultiplicativeScaling = 1;
            noValue = NaN;
    end
    hdr.Description = 'ASE data as fitted (frames in manifest order)';
    niftiwrite(V, base, hdr, 'Compressed', opts.compressed);
    outPath = char(outPath);
    enc = struct('encoding', opts.encoding, 'slope', slope, 'noValue', noValue, ...
                 'maskFile', char(opts.maskFile), 'frames', sz(4));
    if opts.verbose
        fprintf('Wrote aseSorted (%s, %d frames) to %s\n', opts.encoding, sz(4), outPath);
    end
end
