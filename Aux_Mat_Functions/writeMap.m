function outPath = writeMap(templateHdr,mapData,outFile,opts)
% writeMap  A 3D map as single-precision NIfTI on the template's grid; returns the file written
% (with its extension: .nii, or .nii.gz with 'compressed').
    arguments
        templateHdr %nifti header for map
        mapData     %map data
        outFile     %out file name (includes full path; extension optional)
        opts.verbose = true
        opts.overwrite = false
        opts.mapName = ''
        opts.compressed (1,1) logical = false   %write .nii.gz
    end

    outPath = findGoodPath(niftiOutPath(outFile,opts.compressed),opts.overwrite);
    [~,base] = niftiOutPath(outPath,opts.compressed);
    
    templateHdr.Datatype = 'single';
    templateHdr.BitsPerPixel = 32;
    templateHdr.ImageSize = size(mapData);
    templateHdr.PixelDimensions = templateHdr.PixelDimensions(1:3);
    niftiwrite(single(mapData),base,templateHdr,'Compressed',opts.compressed);
    outPath = char(outPath);
    if opts.verbose
        mapName = opts.mapName;
        if isempty(mapName)
            mapName = 'a'; 
        end
        fprintf('Wrote %s map to %s\n',mapName,outPath);
    end
end
