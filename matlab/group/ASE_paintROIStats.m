function rep = ASE_paintROIStats(templateFile, segLUT, statsFile, outPath, opts, segOpts)
% Paints ROI values from a table onto template segmentation(s): every voxel of a region gets
% that region's value. Works for per-subject tables (ase_fit_results_ROI_Stats.csv) and group
% tables (group_ROI_Stats.csv; e.g. stats "OEF_adjMean","OEF_age_t").
%
% Regions are placed with combineSegVols(..., keepOverlaps=false): in LUT order, and a region
% that overlaps one already placed is dropped whole (no trimming). To paint a different set of
% regions, pass a different (painting) LUT. Voxels with no painted region get opts.defaultVal
% (NaN by default, so "no value" is never confused with 0).
%
% One report is written next to the outputs (outPath with %STAT% -> "paint_report", .txt), listing:
% regions painted; template regions dropped (overlap, not in template, ...); table rows whose
% name is not in the LUT; LUT regions with no table row; and, per stat, regions whose value is NaN.
%
% With opts.writeRegions (default true) it also writes, next to the report (%STAT% -> "regions" /
% "manifest"; without %STAT%, <outName>_regions / _manifest):
%   <..>regions.nii.gz  the regions actually painted, as their LUT codes (0 elsewhere): dropped regions
%                       are absent, so a viewer finds exactly the voxels each value was painted on
%   <..>regions.lut     their names in FSLeyes' lookup-table format (code r g b name)
%   <..>manifest.json   table, templates, LUTs, background (opts.background, a path recorded as given),
%                       fill value, and the file of each painted column (the FSLeyes plugin reads it)
    arguments
        templateFile        %template segmentation file(s) (cell or char)
        segLUT              %LUT file(s) (code<TAB>name) for the template segmentation(s)
        statsFile           %ROI table (csv, row names = ROI names)
        outPath             %output path without extension. %STAT% is replaced by the stat name.
        opts.compressOutputs = true;
        opts.stats = {'OEF','R2P','vCBV'}
        opts.verbose = true
        opts.overwrite = true
        opts.defaultVal = NaN;      %value of voxels outside every painted region
        opts.writeRegions = true    %also write the painted-region image, its LUT and a manifest
        opts.background = ""        %anatomy the maps are drawn on (recorded in the manifest only)
        segOpts.omitCodes
        segOpts.omitNames
        segOpts.warnUnusedCodes
        segOpts.bkdCode
    end
    v = opts.verbose;
    if ~iscell(templateFile), templateFile = {templateFile}; end
    if ~iscell(segLUT), segLUT = {segLUT}; end
    stats = string(opts.stats);  stats = stats(:).';
    segArgs = namedargs2cell(segOpts);
    [segTemp, LUT, segRep] = combineSegVols(templateFile, segLUT, ...
        "verbose", false, "keepOverlaps", false, "warnSkipped", false, segArgs{:});
    assert(~isempty(segTemp), 'No LUT region could be placed on the template(s).');
    tmpHdr = niftiinfo(templateFile{1});
    volSize = size(segTemp);

    statsTbl = readtable(statsFile, 'ReadRowNames', true, 'VariableNamingRule', 'preserve');
    roiNames = string(statsTbl.Properties.RowNames);
    lutNames = string(LUT.name);  lutCodes = double(LUT.code);

    % match table rows to placed regions (case-insensitive, like before)
    [inLUT, loc] = ismember(lower(roiNames), lower(lutNames));
    allLutNames = string(segRep.name);
    notInLUT   = roiNames(~ismember(lower(roiNames), lower(allLutNames)));
    droppedRow = roiNames(~inLUT & ismember(lower(roiNames), lower(allLutNames)));
    noValue    = lutNames(~ismember(lower(lutNames), lower(roiNames)));

    % voxel -> placed-region index, computed once
    [~, regIdx] = ismember(double(segTemp), lutCodes);       % 0 = background / unplaced
    nVoxRegion = accumarray(regIdx(regIdx > 0), 1, [numel(lutCodes) 1]);

    [outDir, outBase] = fileparts(string(outPath));
    if strlength(outDir) > 0 && ~isfolder(outDir), mkdir(outDir); end
    rep = struct('painted', strings(0,1), 'files', strings(0,1), 'segReport', segRep, ...
        'notInLUT', notInLUT, 'noTableRow', noValue, 'nanValues', struct());
    R = strings(0,1);
    R(end+1,1) = "ROI painting report";
    R(end+1,1) = "created:   " + string(datetime('now','Format','yyyy-MM-dd HH:mm:ss'));
    R(end+1,1) = "table:     " + string(statsFile);
    R(end+1,1) = "templates: " + strjoin(string(templateFile), ', ');
    R(end+1,1) = "LUTs:      " + strjoin(string(segLUT), ', ');
    R(end+1,1) = "fill value outside painted regions: " + string(opts.defaultVal);
    R(end+1,1) = "";
    R(end+1,1) = sprintf('Template regions: %d in LUT(s), %d placed on the template.', height(segRep), numel(lutCodes));
    skipped = segRep(segRep.status ~= "placed", :);
    for st = ["overlap","volumes disagree","not in volumes","omitted"]
        rows = skipped(skipped.status == st, :);
        if isempty(rows), continue; end
        R(end+1,1) = sprintf('  Dropped (%s): %d', st, height(rows)); %#ok<AGROW>
        for k = 1:height(rows)
            line = sprintf('    %d %s', rows.code(k), rows.name(k));
            if strlength(rows.detail(k)) > 0, line = line + "  [" + rows.detail(k) + "]"; end
            R(end+1,1) = line; %#ok<AGROW>
        end
    end
    R(end+1,1) = sprintf('Table rows: %d; painted: %d.', numel(roiNames), nnz(inLUT));
    if ~isempty(notInLUT)
        R(end+1,1) = "  Not in the LUT(s) (not painted): " + strjoin(notInLUT, ', ');
    end
    if ~isempty(droppedRow)
        R(end+1,1) = "  In the LUT but dropped from the template (not painted): " + strjoin(droppedRow, ', ');
    end
    if ~isempty(noValue)
        R(end+1,1) = "  Placed regions with no table row (left at the fill value): " + strjoin(noValue, ', ');
    end

    colNames = string(statsTbl.Properties.VariableNames);
    for s = 1:numel(stats)
        statName = stats(s);
        if ~ismember(statName, colNames)
            R(end+1,1) = "Stat " + statName + ": not a column of the table (skipped)."; %#ok<AGROW>
            warning('Stat "%s" not found in %s; skipped.', statName, statsFile);
            continue
        end
        vals = NaN(numel(lutCodes),1);
        vals(loc(inLUT)) = statsTbl.(statName)(inLUT);
        lut = [opts.defaultVal; vals];                          % index 1 = outside
        outVol = reshape(lut(regIdx + 1), volSize);
        nanRegions = lutNames(isnan(vals) & ~ismember(lutNames, noValue));
        rep.nanValues.(matlab.lang.makeValidName(statName)) = nanRegions;
        line = sprintf('Stat %s: %d regions painted, %d voxels', statName, nnz(~isnan(vals)), sum(nVoxRegion(~isnan(vals))));
        if ~isempty(nanRegions), line = line + "; NaN value in: " + strjoin(nanRegions, ', '); end
        R(end+1,1) = line; %#ok<AGROW>

        outName = replace(outBase, "%STAT%", statName);
        outFileFinal = fullfile(outDir, outName + ".nii");
        if opts.compressOutputs, outFileFinal = outFileFinal + ".gz"; end
        outFileFinal = findGoodPath(outFileFinal, opts.overwrite);
        hdr = tmpHdr;
        hdr.Datatype = 'single';  hdr.BitsPerPixel = 32;
        hdr.ImageSize = volSize;  hdr.PixelDimensions = hdr.PixelDimensions(1:3);
        writePath = regexprep(outFileFinal, "\.gz$", "");     % niftiwrite adds .gz when compressing
        niftiwrite(single(outVol), writePath, hdr, 'Compressed', opts.compressOutputs);
        rep.painted(end+1,1) = statName;  rep.files(end+1,1) = outFileFinal;
        if v, fprintf('Wrote %s -> %s\n', statName, outFileFinal); end
    end
    sibling = @(what) iif(contains(outBase, "%STAT%"), replace(outBase, "%STAT%", what), outBase + "_" + what);
    repFile = fullfile(outDir, sibling("paint_report") + ".txt");
    writelines(R, repFile);
    rep.reportFile = repFile;
    if opts.writeRegions
        % the painted regions as LUT codes, an FSLeyes LUT for them, and a manifest of the painting
        regFile = fullfile(outDir, sibling("regions") + ".nii");
        hdr = tmpHdr;
        hdr.Datatype = 'int32';  hdr.BitsPerPixel = 32;
        hdr.ImageSize = volSize;  hdr.PixelDimensions = hdr.PixelDimensions(1:3);
        codesVol = zeros(volSize, 'int32');
        codesVol(regIdx > 0) = int32(lutCodes(regIdx(regIdx > 0)));
        niftiwrite(codesVol, regFile, hdr, 'Compressed', opts.compressOutputs);
        if opts.compressOutputs, regFile = regFile + ".gz"; end
        lutFile = fullfile(outDir, sibling("regions") + ".lut");
        writelines(fsleyesLut(lutCodes, lutNames), lutFile);
        man = struct();
        man.kind = "painted ROI table";
        man.created = string(datetime('now','Format','yyyy-MM-dd HH:mm:ss'));
        man.table = fileName(statsFile);
        man.templates = arrayfun(@fileName, string(templateFile(:))).';
        man.luts = arrayfun(@fileName, string(segLUT(:))).';
        man.background = string(opts.background);
        man.fillValue = opts.defaultVal;
        man.regions = fileName(regFile);
        man.regionLut = fileName(lutFile);
        man.report = fileName(repFile);
        man.dropped = segRep.name(segRep.status ~= "placed" & segRep.status ~= "not in volumes").';
        m = struct();
        for k = 1:numel(rep.painted), m.(matlab.lang.makeValidName(rep.painted(k))) = fileName(rep.files(k)); end
        man.maps = m;
        man.mapColumns = rep.painted(:).';
        manFile = fullfile(outDir, sibling("manifest") + ".json");
        writelines(string(jsonencode(man, 'PrettyPrint', true)), manFile);
        rep.regionsFile = regFile;  rep.lutFile = lutFile;  rep.manifestFile = manFile;
    end
    if v
        fprintf('%s\n', strjoin(R, newline));
        fprintf('Report: %s\n', repFile);
    end
end

function out = iif(c, a, b)
    if c, out = a; else, out = b; end
end

function n = fileName(p)
% a written file as the manifest records it: its absolute path (since 2026-12-14; the bare name before)
    p = char(p);
    if ~(startsWith(p, filesep) || ~isempty(regexp(p, '^[A-Za-z]:[\\/]', 'once'))), p = fullfile(pwd, p); end
    n = string(char(java.io.File(p).toPath().normalize().toString()));   % links kept as given
end

function L = fsleyesLut(codes, names)
% FSLeyes lookup table: one line per label, "code r g b name" with colours in 0..1, spread over hues
% so neighbouring codes differ
    n = numel(codes);
    L = strings(n, 1);
    for k = 1:n
        h = mod(0.618034 * k, 1);
        c = hsv2rgb([h, 0.65, 0.95]);
        L(k) = sprintf('%d %.3f %.3f %.3f %s', codes(k), c(1), c(2), c(3), names(k));
    end
end
