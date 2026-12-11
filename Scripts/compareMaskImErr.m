function out = compareMaskImErr(calibDir, opts)
% compareMaskImErr  The quality mask against An Lab's imErr < 30, voxel by voxel
% (docs/calibration-sweep-plan.md, stage 3; open item of 2026-12-07).
%
%   out = compareMaskImErr(calibDir)
%   out = compareMaskImErr(calibDir, rootDir="/local/mirror/ase", subjects="bch046_250816")
%
% calibDir is a calibrateQuality output folder: its subjects.csv gives the subjects, their roles
% and the fit run of each run tag (written with normErr = false, as the stage 3 sweep). Nothing
% is refitted. Per subject and run, on calibrateQuality's tissue masks:
%   mask     : computeVoxelQuality with the run's quality block and the quality settings of
%              the pipeline's settings on top: the mask a production fit makes now
%              (opts.quality: further overrides)
%   imErr30  : excluded unless imErr < imErrMax (An Lab's filter; imErr unnormalized, raw units)
%   relErr   : imErr / S0, S0 = echo 1's base-frame signal (SNR_e1 x sigma_e1): error per unit
%              of signal
%   noiseErr : imErr / sigma_e1: error in units of the voxel's repetition noise
% relErr and noiseErr are cut where they exclude the same share as imErr30, pooled over the brain
% voxels of the calibration and validation subjects (per run tag): the same budget, so only where
% the exclusions fall differs. No value (NaN) counts as excluded, as in calibrateQuality.
%
% Output (default <calibDir>/imErrCompare):
%   overlap.csv     per subject, run, tissue and filter: shares excluded by both, the mask only,
%                   the filter only, neither; Dice of the two exclusion sets
%   categories.csv  per category (keptBoth, maskOnly, filterOnly, exclBoth): voxels, median OEF,
%                   S0 and sigma relative to the subject's brain median, imErr, imErr / sigma,
%                   and the share of voxels with each quality bit set
%   brightness.csv  per S0 decile (within the subject's brain, and within WM): share excluded by
%                   the mask and by each filter
%   roiOEF.csv      median OEF of the voxels each filter keeps (none, mask, imErr30, relErr,
%                   noiseErr, mask+imErr30), per tissue
%   thresholds.csv  the cuts used;  summary.txt  medians over the calibration and validation subjects
%   maps/<subject>_<run>_maskVsImErr.nii.gz  (writeMaps) per voxel of the brain: 1 kept by both, 2 excluded
%                   by the mask only, 3 by imErr < 30 only, 4 by both; FSLeyes lookup table
%                   calibration/luts/maskVsImErr.lut
    arguments
        calibDir {mustBeTextScalar}
        opts.rootDir string = ""             % subjects' parent folder, when subjects.csv's paths are from another machine
        opts.subjects string = strings(0,1)  % restrict to these
        opts.imErrMax (1,1) double = 30
        opts.quality struct = struct()
        opts.segName string = "auto"
        opts.outDir string = ""
        opts.writeMaps (1,1) logical = true  % maps/<subject>_<run>_maskVsImErr.nii.gz per subject and run
        opts.verbose (1,1) logical = true
    end
    repo = fileparts(fileparts(mfilename('fullpath')));
    addpath(fullfile(repo, 'CoreMatFiles'), fullfile(repo, 'Aux_Mat_Functions'));
    calibDir = string(calibDir);  v = opts.verbose;
    if opts.outDir == "", opts.outDir = fullfile(calibDir, "imErrCompare"); end

    cfg = aseLoadConfig();                         % the pipeline's settings (config/schema.json + study file)
    qCfg = cfg.fit.quality;
    f = fieldnames(opts.quality);
    for j = 1:numel(f), qCfg.(f{j}) = opts.quality.(f{j}); end

    subjT = readtable(fullfile(calibDir, 'subjects.csv'), 'TextType', 'string', 'Delimiter', ',');
    runCols = string(subjT.Properties.VariableNames(startsWith(subjT.Properties.VariableNames, 'run_')));
    if ~isempty(opts.subjects), subjT = subjT(ismember(subjT.subject, opts.subjects), :); end
    assert(height(subjT) > 0, 'No subjects in %s', fullfile(calibDir, 'subjects.csv'));
    tissues = ["cleanDeepWM", "WM", "cortex", "deepGM", "brain", "inferior", "suscCortex", "superiorCortex"];
    nS = height(subjT);  nT = numel(runCols);
    inSummary = ismember(subjT.role, ["calib", "valid"]);

    %% pass 1: per subject and run, the brain voxels' values
    V = cell(nS, nT);  runTag = strings(1, nT);  note = strings(nS, 1);  bitNames = strings(0, 1);
    for i = 1:nS
        s = subjT.subject(i);  masks = [];
        for t = 1:nT
            runDir = string(subjT.(runCols(t))(i));
            if ismissing(runDir) || runDir == "", continue; end
            [~, base] = fileparts(runDir);
            runTag(t) = regexprep(base, '^\d{8}_\d{6}_', '');
            if ~isfolder(runDir) && opts.rootDir ~= ""
                runDir = fullfile(opts.rootDir, s, "session_ase", "fits", base);
            end
            if ~isfolder(runDir), note(i) = note(i) + runTag(t) + ": run not found; "; continue; end
            if v, fprintf('[%d/%d] %s  %s\n', i, nS, s, runDir); end
            try
                R = loadRun(runDir);
            catch err
                note(i) = note(i) + runTag(t) + ": " + err.message + "; ";  continue
            end
            if ~R.imErrRaw || ~isfield(R, 'imErr') || isempty(R.sigma) || ~isfield(R.qual, 'SNR')
                note(i) = note(i) + runTag(t) + ": needs unnormalized imErr, sigma_e1 and SNR_e1; ";  continue
            end
            if isempty(masks)
                segFile = pickSeg(fileparts(fileparts(runDir)), opts.segName);
                if ~isfile(segFile), note(i) = note(i) + "segmentation not found; ";  break; end
                masks = tissueMasks(segFile, R.aseInfo, R.qual.csfFrac);
            end
            qs = R.q;
            f = fieldnames(qCfg);
            for j = 1:numel(f), qs.(f{j}) = qCfg.(f{j}); end
            [keep, flags, bitInfo] = computeVoxelQuality(R.raw, R.qual, R.physBds, qualityDefaults(qs));
            if isempty(bitNames), bitNames = string(bitInfo.Name(:)); end
            b = masks.brain;
            x.tis = false(nnz(b), numel(tissues));
            for k = 1:numel(tissues), x.tis(:, k) = masks.(tissues(k))(b); end
            sig = R.sigma(:,:,:,1);  S0 = R.qual.SNR(:,:,:,1) .* sig;
            x.OEF = R.raw.OEF(b);
            x.S0 = S0(b);  x.sigma = sig(b);  x.imErr = R.imErr(b);
            x.S0rel = x.S0 / median(x.S0(isfinite(x.S0)));
            x.sigmaRel = x.sigma / median(x.sigma(isfinite(x.sigma)));
            x.flags = flags(b);
            x.idx = find(b);  x.info = R.aseInfo;
            x.exMask = ~keep(b);
            x.metric.imErr30 = x.imErr;
            x.metric.relErr = x.imErr ./ x.S0;
            x.metric.noiseErr = x.imErr ./ x.sigma;
            V{i, t} = x;
        end
    end
    filters = ["imErr30", "relErr", "noiseErr"];

    %% pass 2: cuts. imErr30 fixed; relErr / noiseErr at the same pooled brain exclusion
    thrRows = {};  thr = struct();
    for t = 1:nT
        use = find(inSummary & ~cellfun(@isempty, V(:, t)));
        if isempty(use), use = find(~cellfun(@isempty, V(:, t))); end     % e.g. a local test subject
        if isempty(use), continue; end
        ex30 = cellfun(@(z) ~(z.imErr < opts.imErrMax), V(use, t), 'UniformOutput', false);
        target = mean(vertcat(ex30{:}));
        thr(t).imErr30 = opts.imErrMax;
        thrRows(end+1, :) = {runTag(t), "imErr30", opts.imErrMax, target, numel(use)}; %#ok<AGROW>
        for fl = filters(2:end)
            xs = cellfun(@(z) z.metric.(fl), V(use, t), 'UniformOutput', false);
            xs = vertcat(xs{:});  xs(~isfinite(xs)) = Inf;  xs = sort(xs);
            nKeep = round((1 - target) * numel(xs));
            if nKeep < 1, c = -Inf;
            elseif nKeep >= numel(xs) || ~isfinite(xs(nKeep + 1)), c = Inf;
            else, c = (xs(nKeep) + xs(nKeep + 1)) / 2;
            end
            if ~isfinite(xs(max(nKeep, 1))), c = Inf; end          % fewer finite values than voxels to keep
            thr(t).(fl) = c;
            thrRows(end+1, :) = {runTag(t), fl, c, mean(~(xs < c)), numel(use)}; %#ok<AGROW>
        end
    end
    thrT = cell2table(thrRows, 'VariableNames', {'run', 'filter', 'cut', 'pooledBrainExcluded', 'nSubjects'});

    %% pass 3: tables
    ovRows = {};  catRows = {};  brRows = {};  oefRows = {};
    cats = ["keptBoth", "maskOnly", "filterOnly", "exclBoth"];
    for t = 1:nT
        for i = 1:nS
            x = V{i, t};
            if isempty(x), continue; end
            id = {subjT.subject(i), subjT.role(i), runTag(t)};
            if opts.writeMaps                  % 1 kept by both, 2 mask only, 3 imErr < 30 only, 4 both; 0 outside the brain
                eI = ~(x.metric.imErr30 < thr(t).imErr30);
                cat = 1 + double(x.exMask & ~eI) + 2 * double(~x.exMask & eI) + 3 * double(x.exMask & eI);
                writeCategoryMap(fullfile(opts.outDir, 'maps', subjT.subject(i) + "_" + runTag(t) + "_maskVsImErr"), x, cat);
            end
            ex = struct();
            for fl = filters, ex.(fl) = ~(x.metric.(fl) < thr(t).(fl)); end
            for k = 1:numel(tissues)
                m = x.tis(:, k);  n = nnz(m);
                if n == 0, continue; end
                eM = x.exMask(m);
                for fl = filters
                    eF = ex.(fl)(m);
                    both = eM & eF;
                    ovRows(end+1, :) = [id, {tissues(k), fl, n, mean(eM), mean(eF), mean(both), ...
                        mean(eM & ~eF), mean(~eM & eF), mean(~eM & ~eF), ...
                        2 * nnz(both) / max(nnz(eM) + nnz(eF), 1)}]; %#ok<AGROW>
                    inCat = {~eM & ~eF, eM & ~eF, ~eM & eF, both};
                    for c = 1:numel(cats)
                        sel = find(m);  sel = sel(inCat{c});
                        bits = arrayfun(@(bb) mean(bitand(x.flags(sel), uint16(2^bb)) > 0), 0:numel(bitNames) - 1);
                        if isempty(sel), bits(:) = NaN; end
                        catRows(end+1, :) = [id, {tissues(k), fl, cats(c), numel(sel), numel(sel) / n, ...
                            med(x.OEF(sel)), med(x.S0rel(sel)), med(x.sigmaRel(sel)), med(x.imErr(sel)), ...
                            med(x.metric.noiseErr(sel))}, num2cell(bits)]; %#ok<AGROW>
                    end
                end
                kept = struct('none', true(n, 1), 'mask', ~eM, 'imErr30', ~ex.imErr30(m), ...
                    'relErr', ~ex.relErr(m), 'noiseErr', ~ex.noiseErr(m), 'maskAndImErr30', ~eM & ~ex.imErr30(m));
                o = x.OEF(m);
                for fn = string(fieldnames(kept)).'
                    oefRows(end+1, :) = [id, {tissues(k), fn, nnz(kept.(fn)), med(o(kept.(fn)))}]; %#ok<AGROW>
                end
            end
            for tb = ["brain", "WM"]
                m = x.tis(:, tissues == tb) & isfinite(x.S0);
                if nnz(m) < 100, continue; end
                s0 = x.S0(m);  s0rel = x.S0rel(m);
                edges = [-Inf, prctile(s0, 10:10:90), Inf];
                d = discretize(s0, edges);
                exAll = struct('mask', x.exMask(m), 'imErr30', ex.imErr30(m), 'relErr', ex.relErr(m), 'noiseErr', ex.noiseErr(m));
                for q = 1:10
                    sq = d == q;
                    for fn = string(fieldnames(exAll)).'
                        brRows(end+1, :) = [id, {tb, q, nnz(sq), med(s0rel(sq)), fn, mean(exAll.(fn)(sq))}]; %#ok<AGROW>
                    end
                end
            end
        end
    end
    bitCols = "bit" + string(0:numel(bitNames) - 1) + "_" + bitNames.';
    ovT = cell2table(ovRows, 'VariableNames', {'subject', 'role', 'run', 'tissue', 'filter', 'nVox', ...
        'exclMask', 'exclFilter', 'exclBoth', 'maskOnly', 'filterOnly', 'keptBoth', 'dice'});
    catT = cell2table(catRows, 'VariableNames', [{'subject', 'role', 'run', 'tissue', 'filter', 'category', ...
        'nVox', 'share', 'medOEF', 'medS0rel', 'medSigmaRel', 'medImErr', 'medImErrPerSigma'}, cellstr(bitCols)]);
    brT = cell2table(brRows, 'VariableNames', {'subject', 'role', 'run', 'tissue', 'decile', 'nVox', ...
        'medS0rel', 'filter', 'excluded'});
    oefT = cell2table(oefRows, 'VariableNames', {'subject', 'role', 'run', 'tissue', 'filter', 'nKept', 'medOEF'});

    %% write
    if ~isfolder(opts.outDir), mkdir(opts.outDir); end
    writetable(ovT, fullfile(opts.outDir, 'overlap.csv'));
    writetable(catT, fullfile(opts.outDir, 'categories.csv'));
    writetable(brT, fullfile(opts.outDir, 'brightness.csv'));
    writetable(oefT, fullfile(opts.outDir, 'roiOEF.csv'));
    writetable(thrT, fullfile(opts.outDir, 'thresholds.csv'));
    txt = summaryText(ovT, catT, brT, oefT, thrT, note, subjT, qCfg, opts);
    fid = fopen(fullfile(opts.outDir, 'summary.txt'), 'w');  fprintf(fid, '%s', txt);  fclose(fid);
    if v, fprintf('%s\nWritten to %s\n', txt, opts.outDir); end
    out = struct('overlap', ovT, 'categories', catT, 'brightness', brT, 'roiOEF', oefT, ...
        'thresholds', thrT, 'outDir', opts.outDir);
end

% ---------------------------------------------------------------------------------------------
function writeCategoryMap(base, x, cat)
% uint8 map on the fit's grid; FSLeyes: load with the lookup table calibration/luts/maskVsImErr.lut
    d = fileparts(base);
    if ~isfolder(d), mkdir(d); end
    sz = x.info.ImageSize(1:3);
    V = zeros(sz, 'uint8');  V(x.idx) = uint8(cat);
    info = x.info;
    info.ImageSize = sz;  info.PixelDimensions = info.PixelDimensions(1:3);
    info.Datatype = 'uint8';  info.BitsPerPixel = 8;
    info.Description = 'mask vs imErr<30: 1 kept both, 2 mask only, 3 imErr only, 4 both';
    if isfield(info, 'MultiplicativeScaling'), info.MultiplicativeScaling = 1; info.AdditiveOffset = 0; end
    niftiwrite(V, char(base), info, 'Compressed', true);
end

function y = med(x)
    x = x(isfinite(x));
    if isempty(x), y = NaN; else, y = median(x); end
end

function s = mi(x)
% "median [p25 p75]" over subjects
    x = x(isfinite(x));
    if isempty(x), s = "NaN"; return, end
    s = string(sprintf('%.3g [%.3g %.3g]', median(x), prctile(x, 25), prctile(x, 75)));
end

function txt = summaryText(ovT, catT, brT, oefT, thrT, note, subjT, qCfg, opts)
    L = "compareMaskImErr  " + string(datetime('now', 'Format', 'yyyy-MM-dd HH:mm'));
    roles = ["calib", "valid"];
    if ~any(ismember(ovT.role, roles)), roles = unique(ovT.role).'; end
    L(end+1) = "Subjects summarized: roles " + strjoin(roles, ", ") + "; medians [IQR] over subjects, % of the tissue";
    L(end+1) = sprintf('Mask: production quality settings (vcbvZ_max %g, zshimEcho_maxDiff %g, vein_relK %g); imErr cut %g', ...
        qCfg.vcbvZ_max, qCfg.zshimEcho_maxDiff, qCfg.vein_relK, opts.imErrMax);
    for r = 1:height(thrT)
        L(end+1) = sprintf('  cut %-9s %-24s %.4g  (pooled brain excluded %.1f%%)', thrT.filter(r), thrT.run(r), ...
            thrT.cut(r), 100 * thrT.pooledBrainExcluded(r)); %#ok<AGROW>
    end
    bad = note ~= "";
    for k = find(bad).', L(end+1) = "  note " + subjT.subject(k) + ": " + note(k); end %#ok<AGROW>
    sel = @(T) T(ismember(T.role, roles), :);
    ovT = sel(ovT);  catT = sel(catT);  brT = sel(brT);  oefT = sel(oefT);
    for run = unique(ovT.run).'
        L(end+1) = "";  L(end+1) = "== " + run + " ==";
        for fl = ["imErr30", "relErr", "noiseErr"]
            L(end+1) = "-- mask vs " + fl + ": excluded by | mask | filter | both | mask only | filter only | Dice"; %#ok<AGROW>
            for tis = unique(ovT.tissue, 'stable').'
                T = ovT(ovT.run == run & ovT.filter == fl & ovT.tissue == tis, :);
                L(end+1) = sprintf('  %-15s %-20s %-20s %-20s %-20s %-20s %s', tis, mi(100*T.exclMask), mi(100*T.exclFilter), ...
                    mi(100*T.exclBoth), mi(100*T.maskOnly), mi(100*T.filterOnly), mi(T.dice)); %#ok<AGROW>
            end
        end
        L(end+1) = "-- brain voxels in each category (mask vs imErr30): S0 rel. to brain median | OEF | imErr | imErr/sigma | top bits";
        bc = string(catT.Properties.VariableNames(startsWith(catT.Properties.VariableNames, 'bit')));
        for c = ["keptBoth", "maskOnly", "filterOnly", "exclBoth"]
            T = catT(catT.run == run & catT.filter == "imErr30" & catT.tissue == "brain" & catT.category == c, :);
            bm = arrayfun(@(b) median(T.(b), 'omitnan'), bc);
            [bs, ord] = sort(bm, 'descend');  top = "";
            for j = 1:min(3, nnz(bs > 0.05)), top = top + sprintf('%s %.0f%%  ', regexprep(bc(ord(j)), '^bit\d+_', ''), 100 * bs(j)); end
            L(end+1) = sprintf('  %-11s %-20s %-22s %-20s %-20s %s', c, mi(T.medS0rel), mi(T.medOEF), mi(T.medImErr), ...
                mi(T.medImErrPerSigma), top); %#ok<AGROW>
        end
        for tb = ["brain", "WM"]
            L(end+1) = "-- % excluded by S0 decile within " + tb + " (1 = dimmest): mask | imErr30 | relErr | noiseErr"; %#ok<AGROW>
            for q = 1:10
                parts = strings(1, 4);  fls = ["mask", "imErr30", "relErr", "noiseErr"];
                for j = 1:4
                    T = brT(brT.run == run & brT.tissue == tb & brT.decile == q & brT.filter == fls(j), :);
                    parts(j) = sprintf('%5.1f', 100 * median(T.excluded, 'omitnan'));
                end
                L(end+1) = sprintf('  %2d   %s', q, strjoin(parts, '   ')); %#ok<AGROW>
            end
        end
        L(end+1) = "-- median voxel OEF of the kept voxels, difference from no filter (OEF percentage points): mask | imErr30 | relErr | noiseErr | mask+imErr30 ; mask - imErr30";
        for tis = unique(oefT.tissue, 'stable').'
            T = oefT(oefT.run == run & oefT.tissue == tis, :);
            [g, subj] = findgroups(T.subject); %#ok<ASGLU>
            val = @(fn) arrayfun(@(k) pick(T.medOEF(g == k & T.filter == fn)), 1:max(g)).';
            base = val("none");
            parts = arrayfun(@(fn) mi(100 * (val(fn) - base)), ["mask", "imErr30", "relErr", "noiseErr", "maskAndImErr30"]);
            L(end+1) = sprintf('  %-15s %s ; %s', tis, strjoin(parts, ' | '), mi(100 * (val("mask") - val("imErr30")))); %#ok<AGROW>
        end
    end
    txt = strjoin(L, newline) + newline;
end

function y = pick(x)
    if isempty(x), y = NaN; else, y = x(1); end
end
