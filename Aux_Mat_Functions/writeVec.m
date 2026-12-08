function outPath = writeVec(templateHdr,vecData,outFile,opts)
% writeVec  A 4D vector file (4th dimension = vector elements) as single-precision NIfTI; returns
% the file written (with its extension: .nii, or .nii.gz with 'compressed').
    arguments
        templateHdr %nifti header for map
        vecData (:,:,:,:)     %vector data. assumed that 4th dimension is vectors
        outFile     %out file name (includes full path; extension optional)
        opts.verbose = true
        opts.overwrite = false
        opts.vecName = '';
        opts.vecDesc = '';
        opts.intent = 'FitParams'
        opts.compressed (1,1) logical = false   %write .nii.gz
    end

    outPath = findGoodPath(niftiOutPath(outFile,opts.compressed),opts.overwrite);
    [~,base] = niftiOutPath(outPath,opts.compressed);
    vecLen = size(vecData,4);
    templateHdr.Datatype = 'single';
    templateHdr.BitsPerPixel = 32;
    templateHdr.ImageSize = size(vecData);
    templateHdr.PixelDimensions = [templateHdr.PixelDimensions(1:3),vecLen];
    templateHdr.raw.intent_code = 1007;
    templateHdr.raw.intent_name = opts.intent;
    if ~isempty(opts.vecName)
        templateHdr.Description = opts.vecDesc;
    end
    niftiwrite(single(vecData),base,templateHdr,'Compressed',opts.compressed);
    outPath = char(outPath);
    if opts.verbose
        vecName = opts.vecName;
        if isempty(vecName)
            vecName = 'a'; 
        end
        fprintf('Wrote %s vec file to %s\n',vecName,outPath);
    end
end
