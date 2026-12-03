function [M, S] = aseSweepCollect(sweep, opts)
% aseSweepCollect  Metrics of every run of a calibration sweep, summaries and a figure
% (docs/calibration-sweep-plan.md, implementation step 3).
%
%   [M, S] = aseSweepCollect('<allSubjDir>/sweeps/<name>')
%   [M, S] = aseSweepCollect('<name>', 'allSubjDir', '/path/to/ase', 'reference', 'low03')
%
% For each subject of the sweep, the latest completed run of each condition (tag sw-<sweep>-<cond>,
% with config_resolved.json) is read, and each metric function is called as rows = f(run, ctx):
%   run: condition, tag, dir, cfgFit (the run's fit settings), use (frame use, ndTEs x 1), long /
%        short (frames of each regime fit, ndTEs x nEchos of the header), decision (motion decision
%        used, or []), logS (cell per echo the run used, e.g. one with nEchosUsed = 1: ln S of the
%        run's own images at the brain voxels, nBrain x ndTEs)
%   ctx: subject, sessDir, info (taus_raw, TEs, repInds, zShimInds, nEchos), gridSize, brainIdx,
%        regions (logical vectors over the brain voxels), commonUse / commonLong / commonShort (the
%        frames scored, overall and per regime: see Comparison sets), zshimDrop, ref (the reference
%        run or [])
% Metrics: CoreMatFiles/sweepMetrics (names, units and how they compare: sweepMetricInfo).
%
% Regions: brain (ase_brain_mask); csfBorder (brain tissue, xvent = 1, next to non-tissue brain voxels
% in-plane); inferior (lowest third of the brain's slices); wm (aseg 2 / 41) and cortex (aseg 3 / 42,
% aparc 1000-2999), where each covers at least half of the ASE voxel (asegOccupancy: the segmentation
% is on the 1 mm grid); gm (cortex + deep GM) and bs (aseg 16) the same way (codes: calibration/luts/README.md).
% Per-subject values are also compared with the reference condition of the same subject (relative:
% value / reference - 1; difference: value - reference), since subjects differ far more than
% conditions do.
%
% Comparison sets (opts.common; else the spec's "common"; default pairwise). Frames a condition
% excludes are not a random sample (they are the in-motion frames, which fit worst), so a condition and
% the reference must be scored on the same frames:
%   pairwise  each condition and the reference are scored on the frames both of them use (and the
%             z-shim voxel-frames neither of them dropped), and the paired change comes from that
%             pair; the reference row is scored on its own frames. A condition's set depends only on
%             itself and the reference, so no condition narrows another's comparison. Values of
%             different conditions are then on different frame sets: compare the paired changes.
%             The reference should exclude nothing (the current default), so each set is that
%             condition's own frames. A subject without a reference run: each run on its own frames.
%   all       every condition on the frames all conditions of the subject use (one set per subject):
%             values comparable across conditions, but the strictest condition sets everyone's frames.
%
% Writes, in <sweepDir>/metrics/ (opts.outDir): metrics.csv (subject, site, condition, metric, region,
% value, paired), summary.csv (per condition, metric and region: n, median and quartiles of the values
% and of the paired change, and the paired median per site), missing.csv (subject / condition pairs
% without a completed run), sweep_metrics.png, and anchor_coupling.png when the conditions differ in
% anchor window (motion estimates against dTE per window: metricAnchorCoupling).
%
% opts: allSubjDir (with a sweep name), reference (condition; default the spec's "reference", else the
% first condition), subjects, metrics (cell of function handles), outDir, aseSubjDir, fitsSubdir,
% brainMaskName, xventName, asegName, common ('pairwise' or 'all'; see above), figure (true),
% verbose (true), redraw (true: only redraw the
% figure from an earlier metrics.csv in outDir, with the reference recorded next to it).
    arguments
        sweep (1,:) char
        opts.allSubjDir (1,:) char = ''
        opts.reference (1,:) char = ''
        opts.subjects string = strings(0,1)
        opts.metrics cell = {@metricFrameUse, @metricResidualCommon, @metricRepMismatch, @metricZshim, ...
                             @metricZshimInfo, @metricAnchorCoupling, @metricValues, @metricRoiChange}
        opts.outDir (1,:) char = ''
        opts.aseSubjDir (1,:) char = 'session_ase'
        opts.fitsSubdir (1,:) char = 'fits'
        opts.brainMaskName (1,:) char = 'ase_brain_mask.nii.gz'
        opts.xventName (1,:) char = 'anat_fs_xvent_mask_ase.nii.gz'
        opts.asegName (1,:) char = 'anat_fs_aparc_aseg_ase.nii.gz'
        opts.common (1,:) char = ''
        opts.figure (1,1) logical = true
        opts.redraw (1,1) logical = false
        opts.verbose (1,1) logical = true
    end
    if ~isdeployed                                     % a compiled build has every function already
        here = fileparts(mfilename('fullpath'));
        addpath(here, fullfile(here, 'sweepMetrics'), fullfile(fileparts(here), 'Aux_Mat_Functions'));
    end

    % ---------- the sweep ----------
    if isfolder(sweep), sweepDir = sweep;
    else, assert(~isempty(opts.allSubjDir), 'Give the sweep folder, or its name with allSubjDir.');
          sweepDir = fullfile(opts.allSubjDir, 'sweeps', sweep); end
    if ~startsWith(sweepDir, filesep), sweepDir = fullfile(pwd, sweepDir); end
    sweepDir = regexprep(sweepDir, '[/\\]+$', '');
    allSubjDir = fileparts(fileparts(sweepDir));
    P = readPlan(fullfile(sweepDir, 'plan.tsv'));
    spec = struct();  if isfile(fullfile(sweepDir, 'spec.json')), spec = jsondecode(fileread(fullfile(sweepDir, 'spec.json'))); end
    ref = opts.reference;
    if isempty(ref) && isfield(spec, 'reference'), ref = spec.reference; end
    if isempty(ref), ref = P.cond{1}; end
    assert(any(strcmp(P.cond, ref)), 'Reference condition %s is not in the plan.', ref);
    common = opts.common;
    if isempty(common) && isfield(spec, 'common'), common = char(spec.common); end
    if isempty(common), common = 'pairwise'; end
    assert(any(strcmp(common, {'pairwise','all'})), 'common must be pairwise or all (got %s).', common);
    subjects = opts.subjects;
    if isempty(subjects)
        for k = 1:numel(P.cond)
            f = fullfile(sweepDir, 'units', [P.cond{k} '.subjects']);
            if isfile(f), L = strtrim(splitlines(fileread(f))); subjects = [subjects; string(L(strlength(L) > 0))]; end %#ok<AGROW>
        end
        subjects = unique(subjects, 'stable');
    end
    if isempty(opts.outDir), opts.outDir = fullfile(sweepDir, 'metrics'); end
    if ~isfolder(opts.outDir), mkdir(opts.outDir); end
    say = @(varargin) opts.verbose && fprintf(varargin{:});
    if opts.redraw                                     % the figure only, from an earlier collection
        M = readtable(fullfile(opts.outDir, 'metrics.csv'), 'TextType', 'string');  S = table();
        rf = fullfile(opts.outDir, 'reference.txt');  if isfile(rf), ref = strtrim(fileread(rf)); end
        drawSweep(M, string(P.cond), ref, spec_name(spec, sweepDir), fullfile(opts.outDir, 'sweep_metrics.png'));
        drawCoupling(M, ref, spec_name(spec, sweepDir), fullfile(opts.outDir, 'anchor_coupling.png'));
        say('Wrote %s\n', fullfile(opts.outDir, 'sweep_metrics.png'));
        return
    end
    say('Sweep %s: %d condition(s), %d subject(s); reference %s; comparison sets: %s\n', ...
        spec_name(spec, sweepDir), numel(P.cond), numel(subjects), ref, common);

    % ---------- per subject ----------
    M = table();  miss = table('Size', [0 2], 'VariableTypes', {'string','string'}, 'VariableNames', {'subject','condition'});
    for s = 1:numel(subjects)
        subj = char(subjects(s));  sd = fullfile(allSubjDir, subj, opts.aseSubjDir);
        t0 = tic;
        runs = {};
        for k = 1:numel(P.cond)
            r = findRun(sd, opts.fitsSubdir, P.cond{k}, P.tag{k});
            if isempty(r), miss(end+1,:) = {string(subj), string(P.cond{k})}; else, runs{end+1} = r; end %#ok<AGROW>
        end
        if isempty(runs), say('  %s: no completed run\n', subj); continue, end
        try
            ctx = subjectContext(subj, sd, runs, opts);
        catch ME
            say('  %s: skipped (%s)\n', subj, ME.message);  continue
        end
        isRef = cellfun(@(r) strcmp(r.condition, ref), runs);
        ctx.ref = [];  if any(isRef), ctx.ref = runs{find(isRef, 1)}; end
        if strcmp(common, 'pairwise') && any(isRef)
            iRef = find(isRef, 1);
            refRun = loadRunData(runs{iRef}, ctx);
            for k = 1:numel(runs)
                if k == iRef                                % the reference on its own frames
                    c = withCommon(ctx, iRef);
                    T = runMetrics(refRun, c, opts, say);
                    T = pairWith(T, T);
                else                                        % the condition and the reference on the frames both use
                    c = withCommon(ctx, [k iRef]);
                    T = runMetrics(loadRunData(runs{k}, ctx), c, opts, say);
                    R = runMetrics(refRun, c, opts, say);
                    T = pairWith(T, R);
                end
                M = [M; T]; %#ok<AGROW>
            end
        else                                                % all: one set; pairwise without a reference run: own frames
            for k = 1:numel(runs)
                if strcmp(common, 'all'), c = withCommon(ctx, 1:numel(runs)); else, c = withCommon(ctx, k); end
                T = pairWith(runMetrics(loadRunData(runs{k}, ctx), c, opts, say), table());
                M = [M; T]; %#ok<AGROW>
            end
        end
        say('  %s: %d condition(s) in %.0f s\n', subj, numel(runs), toc(t0));
    end
    assert(~isempty(M), 'No metric rows: no completed runs found.');

    % ---------- paired change against the reference, summaries ----------
    M.site = string(regexp(M.subject, '^[A-Za-z]+', 'match', 'once'));
    M = movevars(M, 'site', 'After', 'subject');
    if strcmp(common, 'all')                               % the reference's value on the same set
        M = removevars(M, 'refValue');
        R = M(M.condition == ref, {'subject','metric','region','value'});
        R.Properties.VariableNames{'value'} = 'refValue';
        M = outerjoin(M, R, 'Keys', {'subject','metric','region'}, 'MergeKeys', true, 'Type', 'left');
    end
    I = sweepMetricInfo();                                 % after the join: it reorders the rows
    base = regexprep(M.metric, '_e\d+$', '');
    [tf, li] = ismember(base, string(I.metric));
    cmp = repmat("absolute", height(M), 1);  cmp(tf) = string(I.compare(li(tf)));
    M.paired = M.value;
    rel = cmp == "relative";  dif = cmp == "difference";
    M.paired(rel) = M.value(rel) ./ M.refValue(rel) - 1;
    M.paired(dif) = M.value(dif) - M.refValue(dif);
    M.compare = cmp;
    M = removevars(M, 'refValue');
    [~, co] = ismember(M.condition, string(P.cond));
    M = sortrows(addvars(M, co, 'NewVariableNames', 'condOrder'), {'subject','condOrder','metric','region'});
    M = removevars(M, 'condOrder');
    writetable(M, fullfile(opts.outDir, 'metrics.csv'));
    writetable(miss, fullfile(opts.outDir, 'missing.csv'));
    fid = fopen(fullfile(opts.outDir, 'reference.txt'), 'w');  fprintf(fid, '%s\n', ref);  fclose(fid);
    fid = fopen(fullfile(opts.outDir, 'common.txt'), 'w');  fprintf(fid, '%s\n', common);  fclose(fid);
    S = summarize(M, string(P.cond));
    writetable(S, fullfile(opts.outDir, 'summary.csv'));
    say('Wrote %s (%d rows), summary.csv, missing.csv (%d)\n', fullfile(opts.outDir, 'metrics.csv'), height(M), height(miss));
    if opts.figure
        drawSweep(M, string(P.cond), ref, spec_name(spec, sweepDir), fullfile(opts.outDir, 'sweep_metrics.png'));
        drawCoupling(M, ref, spec_name(spec, sweepDir), fullfile(opts.outDir, 'anchor_coupling.png'));
        say('Wrote %s\n', fullfile(opts.outDir, 'sweep_metrics.png'));
    end
end

%% ===================== runs and context =====================
function P = readPlan(f)
    L = splitlines(strtrim(fileread(f)));  L = L(2:end);
    P.cond = cell(numel(L),1);  P.tag = cell(numel(L),1);
    for i = 1:numel(L), p = strsplit(L{i}, sprintf('\t')); P.cond{i} = p{1}; P.tag{i} = p{2}; end
end

function n = spec_name(spec, sweepDir)
    if isfield(spec, 'name'), n = spec.name; else, [~, n] = fileparts(sweepDir); end
end

function r = findRun(sd, fitsSubdir, cond, tag)
    r = [];
    d = dir(fullfile(sd, fitsSubdir, ['*_' tag]));
    d = d([d.isdir]);
    d = d(arrayfun(@(x) isfile(fullfile(x.folder, x.name, 'config_resolved.json')), d));
    if isempty(d), return, end
    [~, o] = sort(string({d.name}));  i = o(end);      % names start with the run timestamp: latest
    dirr = fullfile(d(i).folder, d(i).name);
    cfg = jsondecode(fileread(fullfile(dirr, 'config_resolved.json')));
    man = jsondecode(fileread(fullfile(dirr, 'ase_fit_results_manifest.json')));
    r = struct('condition', cond, 'tag', tag, 'dir', dirr, 'cfgFit', cfg.fit, 'manifest', man, ...
        'aseFiles', {cellstr(string(man.sorted_ASE_Files))}, 'frameUseFile', char(string(cfg.frameUseFile)), ...
        'use', [], 'long', [], 'short', [], 'decision', [], 'decisionFile', '', 'logS', {{}});
    dec = sweepSessionFile(sd, ['ase_motion_decision_' tag '.json']);
    if isempty(dec), dec = fullfile(sd, 'ase_motion_decision.json'); end
    if isfile(dec), r.decision = jsondecode(fileread(dec));  r.decisionFile = dec; end
end

function ctx = subjectContext(subj, sd, runs, opts)
    [taus_raw, ~, TEs, info] = readASEHeader(fullfile(sd, 'ase_hdr.json'));
    nd = numel(taus_raw);  nE = info.nEchos;
    ctx.subject = subj;  ctx.sessDir = sd;
    ctx.info = struct('taus_raw', taus_raw(:), 'TEs', TEs(:), 'repInds', info.repInds, ...
        'zShimInds', info.zShimInds(:), 'nEchos', nE, 'ndTEs', nd, ...
        'sliceThk_m', info.SliceThickness_mm(:) / 1000);
    % frame use and regime frames of every run (the sets scored are made by withCommon)
    for k = 1:numel(runs)
        r = runs{k};
        use = true(nd,1);
        if ~isempty(r.frameUseFile)
            assert(isfile(r.frameUseFile), '%s: frame use file not found: %s', r.condition, r.frameUseFile);
            u = readmatrix(r.frameUseFile, 'FileType', 'text', 'CommentStyle', '#');
            assert(numel(u) == nd, '%s: %s has %d values, the header %d frames.', r.condition, r.frameUseFile, numel(u), nd);
            use = u(:) ~= 0;
        end
        [lo, sh] = regimeFrames(r.manifest, taus_raw, info, use);
        runs{k}.use = use;  runs{k}.long = lo;  runs{k}.short = sh;
    end
    ctx.runs = runs;                                   % with use / long / short filled in
    % regions
    hi = niftiinfo(fullfile(sd, opts.brainMaskName));
    brain = niftiread(hi) > 0;
    ctx.gridSize = size(brain);
    ctx.brainIdx = find(brain);
    R.brain = true(numel(ctx.brainIdx), 1);
    xv = pickFile(sd, opts.xventName);
    if ~isempty(xv)
        tis = brain & double(niftiread(xv)) > 0.5;
        nonTis = brain & ~tis;
        border = tis & imdilate(nonTis, ones(3,3,1));
        R.csfBorder = border(ctx.brainIdx);
    end
    up = hi.Transform.T(3,3) >= 0;                     % slice index grows towards superior
    k = find(squeeze(any(any(brain,1),2)));
    if ~isempty(k)
        zz = repmat(reshape(1:ctx.gridSize(3), 1, 1, []), ctx.gridSize(1), ctx.gridSize(2), 1);
        third = (max(k) - min(k) + 1) / 3;
        if up, inf3 = zz < min(k) + third; else, inf3 = zz > max(k) - third; end
        R.inferior = inf3(ctx.brainIdx);
    end
    ag = pickFile(sd, opts.asegName);
    if ~isempty(ag)                                    % on the 1 mm grid: occupancy per ASE voxel
        occ = asegOccupancy(ag, hi);
        R.wm = occ.wm(ctx.brainIdx) >= 0.5;
        R.cortex = occ.cortex(ctx.brainIdx) >= 0.5;
        R.gm = occ.gm(ctx.brainIdx) >= 0.5;            % cortex + deep GM
        R.bs = occ.bs(ctx.brainIdx) >= 0.5;            % aseg 16
    end
    ctx.regions = R;
    % per run: the voxel-frames a dBCorr condition left out of its fit (F below its cutoff); the
    % residual metrics leave them out for every condition of a comparison set, so z-shim off and on
    % are scored on the same voxel-frames
    ctx.runDrop = cell(1, numel(runs));
    for k = 1:numel(runs)
        r = runs{k};
        if ~(isfield(r.cfgFit, 'dBCorr') && isequal(r.cfgFit.dBCorr, true)), continue, end
        [~, d] = zshimLogF(r, ctx);
        ctx.runDrop{k} = d;
    end
end

function c = withCommon(ctx, idx)
    % ctx with the frames (and z-shim voxel-frames) scored set to those every run in idx uses
    nd = ctx.info.ndTEs;  nE = ctx.info.nEchos;
    [cu, cl, cs] = deal(true(nd,1), true(nd,nE), true(nd,nE));
    drop = {};
    for k = idx(:)'
        r = ctx.runs{k};
        cu = cu & r.use;  cl = cl & r.long;  cs = cs & r.short;
        d = ctx.runDrop{k};
        if isempty(d), continue, end
        if isempty(drop), drop = repmat({false(numel(ctx.brainIdx), nd)}, 1, nE); end
        for e = 1:numel(d), drop{e} = drop{e} | d{e}; end
    end
    c = ctx;  c.commonUse = cu;  c.commonLong = cl;  c.commonShort = cs;  c.zshimDrop = drop;
end

function T = runMetrics(run, ctx, opts, say)
    % every metric of one run on ctx's comparison set
    T = table();
    for m = 1:numel(opts.metrics)
        try
            T = [T; opts.metrics{m}(run, ctx)]; %#ok<AGROW>
        catch ME
            say('  %s %s: %s failed: %s\n', ctx.subject, run.condition, func2str(opts.metrics{m}), ME.message);
        end
    end
end

function T = pairWith(T, R)
    % T's rows with the reference's value of the same metric and region (R, same comparison set)
    % (an empty T stays empty, so it adds no rows; an empty R gives NaN)
    if isempty(T), return, end
    T.refValue = nan(height(T), 1);
    if isempty(R), return, end
    [tf, i] = ismember(T.metric + "|" + T.region, R.metric + "|" + R.region);
    T.refValue(tf) = R.value(i(tf));
end

function f = pickFile(sd, name)
    % the fsrecon name, or the afni route's "_al_ase" version
    f = fullfile(sd, name);
    if isfile(f), return, end
    f = fullfile(sd, strrep(name, '_ase.nii', '_al_ase.nii'));
    if ~isfile(f), f = ''; end
end

function [lo, sh] = regimeFrames(man, taus_raw, info, use)
    % raw frames (ndTEs x nEchos) of each regime fit, from the run's manifest
    nd = numel(taus_raw);  nE = info.nEchos;
    lo = false(nd, nE);  sh = false(nd, nE);
    fe = man.frameEcho(:);  fs = man.frameSrc(:);
    sweep = info.repInds(:);
    mark = @(M, j) markFrames(M, fe(j), fs(j), man.averageReps, taus_raw, sweep);
    % the regime lists include frames the fitter then drops (z-shim block, frame use): keep only
    % the frames it used (usePts_full)
    ok = logical(man.usePts_full(:));
    for j = man.longInds_good(:)', if ok(j), lo = mark(lo, j); end, end
    for j = man.shortInds_good(:)', if ok(j), sh = mark(sh, j); end, end
    lo = lo & use;  sh = sh & use;
end

function M = markFrames(M, e, src, averaged, taus_raw, sweep)
    if averaged                                        % every repetition of this dTE point
        rr = sweep(taus_raw(sweep) == taus_raw(src));
        M(rr, e) = true;
    else
        M(src, e) = true;
    end
end

function run = loadRunData(r, ctx)
    run = ctx.runs{strcmp(cellfun(@(x) x.condition, ctx.runs, 'UniformOutput', false), r.condition)};
    run.logS = cell(1, numel(run.aseFiles));               % the echoes the run used (nEchosUsed)
    for e = 1:numel(run.aseFiles)
        f = run.aseFiles{e};
        assert(isfile(f), '%s: image not found: %s', run.condition, f);
        X = single(niftiread(f));
        X = reshape(X, [], size(X,4));
        Y = double(X(ctx.brainIdx, :));
        Y(Y <= 0) = NaN;
        run.logS{e} = log(Y);
    end
end

%% ===================== summaries =====================
function S = summarize(M, conds)
    [g, cond, met, reg] = findgroups(M.condition, M.metric, M.region);
    q = @(x, p) prctileNaN(x, p);
    S = table(cond, met, reg, splitapply(@(x) nnz(isfinite(x)), M.value, g), ...
        splitapply(@(x) q(x,50), M.value, g), splitapply(@(x) q(x,25), M.value, g), splitapply(@(x) q(x,75), M.value, g), ...
        splitapply(@(x) x(1), M.compare, g), ...
        splitapply(@(x) q(x,50), M.paired, g), splitapply(@(x) q(x,25), M.paired, g), splitapply(@(x) q(x,75), M.paired, g), ...
        'VariableNames', {'condition','metric','region','n','median','p25','p75','compare','pairedMedian','pairedP25','pairedP75'});
    for site = unique(M.site)'
        v = nan(height(S),1);
        for i = 1:height(S)
            x = M.paired(M.condition == S.condition(i) & M.metric == S.metric(i) & M.region == S.region(i) & M.site == site);
            v(i) = q(x, 50);
        end
        S.("pairedMedian_" + site) = v;
    end
    [~, co] = ismember(S.condition, conds);
    S = sortrows(addvars(S, co, 'NewVariableNames', 'o'), {'metric','region','o'});
    S = removevars(S, 'o');
end

function v = prctileNaN(x, p)
    x = x(isfinite(x));
    if isempty(x), v = NaN; else, v = prctile(x, p); end
end

%% ===================== figure =====================
function drawSweep(M, conds, ref, name, file)
    % One panel per main metric: each subject's change against the reference condition and the
    % median per condition (black bar). Every subject has its own colour and marker and the same
    % height within each condition row in every panel; a key maps them to subject IDs.
    % Plain axes, plot and text only, at fixed positions (cluster figure rules).
    panels = {'residualLong','brain'; 'residualShort','brain'; 'residualLong','csfBorder'; 'residualLong','inferior'; ...
              'repMismatch_e1','brain'; 'gzEchoDiff','brain'; 'nExcluded','subject'; 'roiAbsDiff_OEF','roi'};
    % panels with a value that differs somewhere (e.g. no nExcluded panel when nothing is excluded)
    have = cellfun(@(m, r) any(M.metric == m & M.region == r & isfinite(M.paired)) && ...
        range(M.paired(M.metric == m & M.region == r & isfinite(M.paired))) > 0, panels(:,1), panels(:,2));
    panels = panels(have, :);
    if isempty(panels), return, end
    I = sweepMetricInfo();
    subj = unique(M.subject, 'stable');  nS = numel(subj);
    [col, mk] = subjectStyle(nS);
    C.ink = [11 11 11]/255;  C.ink2 = [82 81 78]/255;  C.grid = [0.88 0.88 0.87];
    nC = numel(conds);  nP = size(panels, 1);  nCol = min(4, nP);  nRow = ceil(nP / nCol);
    labW = 330;  pw = 300;  gapX = 40;  rowH = 70 + max(22, 4 + 1.2*nS)*nC;  W = labW + nCol*pw + (nCol-1)*gapX + 30;
    % key: one entry per subject (marker + ID), widths estimated from the longest ID with room for a
    % wider font
    entW = 26 + 8.5*max(strlength(subj));  perRow = max(1, floor((W - 60) / entW));
    keyRows = ceil(nS / perRow);  keyH = 22*keyRows + 26;
    topPx = 50 + keyH + 30;  botPx = 30;
    H = topPx + nRow*rowH + (nRow-1)*60 + botPx;
    f = figure('Visible', 'off', 'Color', 'w', 'Units', 'pixels', 'Position', [0 0 W H]);
    f.Renderer = 'painters';
    annotation(f, 'textbox', [0 (H-40)/H 1 36/H], 'String', sprintf('Calibration sweep %s: metrics per condition (reference %s)', name, ref), ...
        'Interpreter', 'none', 'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'FontSize', 13, 'Color', C.ink);
    kax = axes(f, 'Units', 'pixels', 'Position', [30 H-50-keyH W-60 keyH], 'XLim', [0 W-60], 'YLim', [0 keyH], 'Visible', 'off');
    hold(kax, 'on');
    text(kax, 0, keyH - 8, 'Subjects (the same symbol and the same height within each row in every panel); black bar: median per condition', ...
        'FontSize', 9.5, 'Color', C.ink2, 'VerticalAlignment', 'middle', 'Interpreter', 'none');
    for k = 1:nS
        r = floor((k-1) / perRow);  c = mod(k-1, perRow);
        x = c*entW;  y = keyH - 30 - 22*r;
        plot(kax, x + 8, y, mk{k}, 'MarkerSize', 6, 'MarkerFaceColor', col(k,:), 'MarkerEdgeColor', col(k,:)*0.6);
        text(kax, x + 18, y, char(subj(k)), 'FontSize', 9, 'Color', C.ink, 'VerticalAlignment', 'middle', 'Interpreter', 'none');
    end
    off = 0.7 * ((1:nS) - (nS+1)/2) / max(nS, 1);       % each subject's height within a row
    for p = 1:nP
        cc = mod(p-1, nCol);  row = floor((p-1) / nCol);
        x0 = labW + cc*(pw + gapX);  y0 = H - topPx - (row+1)*rowH - row*60 + 40;
        ax = axes(f, 'Units', 'pixels', 'Position', [x0 y0 pw rowH-40]);  hold(ax, 'on');
        m = panels{p,1};  r = panels{p,2};
        sel = M.metric == m & M.region == r;
        base = regexprep(m, '_e\d+$', '');  ii = find(strcmp(I.metric, base), 1);
        cmp = 'absolute';  unit = '';
        if ~isempty(ii), cmp = I.compare{ii}; unit = I.unit{ii}; end
        scale = 1;  if strcmp(cmp, 'relative'), scale = 100; end
        % drawing order: row banding, grid, zero line -> median bars -> subject markers
        xa = M.paired(sel) * scale;  xa = [xa(isfinite(xa)); 0];   % padded range, 0 included
        pad = 0.06 * max(max(xa) - min(xa), eps(1));
        set(ax, 'XLim', [min(xa) - pad, max(xa) + pad], 'YLim', [0.4 nC+0.6]);
        for c = 2:2:nC                                    % light banding: rows are easier to follow
            patch(ax, [-1e9 1e9 1e9 -1e9], c + [-0.5 -0.5 0.5 0.5], [0.965 0.965 0.96], 'EdgeColor', 'none');
        end
        for t = ax.XTick                                  % grid drawn as lines, so it stays behind the data
            plot(ax, [t t], [0.4 nC+0.6], '-', 'Color', C.grid, 'LineWidth', 0.5);
        end
        if ~strcmp(cmp, 'absolute'), plot(ax, [0 0], [0.4 nC+0.6], '-', 'Color', C.ink2, 'LineWidth', 0.75); end
        for c = 1:nC                                      % medians first: the subjects are drawn on top
            x = M.paired(sel & M.condition == conds(c)) * scale;  xm = median(x(isfinite(x)));
            if ~isempty(xm) && isfinite(xm), plot(ax, xm*[1 1], c + [-0.45 0.45], '-', 'Color', C.ink, 'LineWidth', 2); end
        end
        for c = 1:nC
            sc = sel & M.condition == conds(c);
            for k = 1:nS
                x = M.paired(sc & M.subject == subj(k)) * scale;
                if isempty(x), continue, end
                plot(ax, x, c + off(k) + zeros(size(x)), mk{k}, 'MarkerSize', 4.5, 'MarkerFaceColor', col(k,:), ...
                    'MarkerEdgeColor', col(k,:)*0.6, 'LineWidth', 0.5);
            end
        end
        set(ax, 'YDir', 'reverse', 'XTickMode', 'manual', 'YTick', 1:nC, 'TickDir', 'out', 'Box', 'off', ...
            'FontSize', 9, 'XColor', C.ink2, 'YColor', C.ink2, 'XGrid', 'off', 'Layer', 'top');
        ax.YTickLabel = [];
        if cc == 0                                        % condition names: text at fixed positions in
            lax = axes(f, 'Units', 'pixels', 'Position', [10 y0 labW-18 rowH-40], ...   % their own axes, not
                'XLim', [0 1], 'YLim', [0.4 nC+0.6], 'YDir', 'reverse', 'Visible', 'off');  % tick labels
            for c = 1:nC
                text(lax, 1, c, char(conds(c)), 'HorizontalAlignment', 'right', 'VerticalAlignment', 'middle', ...
                    'FontSize', 9, 'Color', C.ink2, 'Interpreter', 'none');
            end
        end
        switch cmp
            case 'relative',   xl = sprintf('change vs %s (%%)', ref);
            case 'difference', xl = sprintf('change vs %s (%s)', ref, unit);
            otherwise,         xl = unit;
        end
        xlabel(ax, xl, 'Interpreter', 'none');
        title(ax, sprintf('%s  (%s)', m, r), 'Interpreter', 'none', 'FontWeight', 'normal', 'FontSize', 10, 'Color', C.ink);
    end
    exportgraphics(f, file, 'Resolution', 300);  close(f);
end

function drawCoupling(M, ref, name, file)
    % Contrast read as motion, against the anchor window: per parameter, the anchors' motion estimate per
    % ms of dTE (slope), dTE's share of their drift-free variation, and the systematic change across the
    % window (|slope| x window; combined in voxels). Each subject (grey), the median (black line); the
    % reference condition's window dashed. Only when the conditions differ in anchor window.
    % Plain axes, plot and text at fixed positions (cluster figure rules).
    W = M(M.metric == "anchorWindow", {'subject','condition','value'});
    if isempty(W) || numel(unique(W.value)) < 2, return, end
    C.ink = [11 11 11]/255;  C.ink2 = [82 81 78]/255;  C.subj = [0.70 0.70 0.70];
    par = {'dS','dP','dL','pitch','roll','yaw'};  unit = {'mm','mm','mm','deg','deg','deg'};
    rows = {'couplingSlope', 'slope per ms of dTE';  'couplingShare', 'dTE share of the variation (%)';  'couplingSpread', 'change across the window'};
    nC = numel(par) + 1;  pw = 230;  ph = 170;  gapX = 60;  gapY = 75;  x0 = 160;  top = 120;
    Wd = x0 + nC*pw + (nC-1)*gapX + 30;  H = top + 3*ph + 2*gapY + 70;
    f = figure('Visible', 'off', 'Color', 'w', 'Units', 'pixels', 'Position', [0 0 Wd H]);
    f.Renderer = 'painters';
    annotation(f, 'textbox', [0 (H-38)/H 1 34/H], 'String', sprintf(['Sweep %s: anchor motion estimates against dTE ' ...
        '(contrast read as motion), by anchor window; grey: subjects (triangles: beyond the scale), black: median, dashed: %s'], name, ref), ...
        'Interpreter', 'none', 'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'FontSize', 13, 'Color', C.ink);
    refW = W.value(W.condition == ref);  refW = refW(1:min(1, end));
    conds = unique(W.condition);
    xw = arrayfun(@(c) median(W.value(W.condition == c)), conds);
    [xs, o] = sort(xw);  conds = conds(o);
    subj = unique(W.subject);
    y0top = H - top;
    % values of every panel first: comparable panels share their y-limits (each still has its own ticks):
    % the slope row across the parameters, the share row across them, and in the change row the
    % translations together and the rotations together (the combined panel on its own)
    Yall = cell(3, nC);  grp = zeros(3, nC);
    for r = 1:3
        for c = 1:nC
            if c == nC && r < 3, continue, end
            if c < nC, m = string(rows{r,1}) + "_" + par{c}; else, m = "couplingSpread_vox"; end
            Y = nan(numel(subj), numel(conds));
            for i = 1:numel(subj), for j = 1:numel(conds)
                v = M.value(M.metric == m & M.subject == subj(i) & M.condition == conds(j));
                if ~isempty(v), Y(i, j) = v(1); end
            end, end
            if r == 2, Y = 100 * Y; end
            Yall{r, c} = Y;
            if r < 3, grp(r, c) = r;                                   % 1: slopes, 2: shares
            elseif c == nC, grp(r, c) = 5;                             % combined
            elseif strcmp(unit{c}, 'mm'), grp(r, c) = 3;               % translations
            else, grp(r, c) = 4; end                                   % rotations
        end
    end
    lim = nan(5, 2);
    for g = 1:5
        yy = [];  md = [];
        for r = 1:3, for c = 1:nC
            if grp(r, c) ~= g, continue, end
            Y = Yall{r, c};  yy = [yy; Y(isfinite(Y))]; %#ok<AGROW>
            m_ = median(Y, 1, 'omitnan');  md = [md; m_(isfinite(m_))']; %#ok<AGROW>
        end, end
        if isempty(yy), yy = 0; end
        % the bulk (5th-95th percentile of the points), the medians and 0; points beyond: triangles at the edge
        yl = [min([prctile(yy, 5); md; 0]), max([prctile(yy, 95); md; 0])];
        pad = 0.08 * max(diff(yl), eps);  lim(g, :) = [yl(1) - pad, yl(2) + pad];
    end
    for r = 1:3
        for c = 1:nC
            if c == nC && r < 3, continue, end                     % combined: the spread only
            Y = Yall{r, c};  lo = lim(grp(r, c), 1);  hi = lim(grp(r, c), 2);
            ax = axes(f, 'Units', 'pixels', 'Position', [x0 + (c-1)*(pw + gapX), y0top - r*ph - (r-1)*gapY, pw, ph]);  hold(ax, 'on');
            md = median(Y, 1, 'omitnan');
            Yc = min(max(Y, lo), hi);  Yc(isnan(Y)) = NaN;          % (max / min ignore NaN: keep it missing)
            for i = 1:numel(subj), plot(ax, xs, Yc(i, :), '-', 'Color', C.subj, 'LineWidth', 0.5); end
            inR = Y >= lo & Y <= hi;
            [ii, jj] = find(inR);  plot(ax, xs(jj), Y(sub2ind(size(Y), ii, jj)), 'o', 'Color', C.subj, 'MarkerSize', 2.5, 'MarkerFaceColor', C.subj);
            [~, jj] = find(Y > hi);  if ~isempty(jj), plot(ax, xs(jj), hi*ones(size(jj)), '^', 'Color', C.ink2, 'MarkerSize', 4, 'MarkerFaceColor', C.subj); end
            [~, jj] = find(Y < lo);  if ~isempty(jj), plot(ax, xs(jj), lo*ones(size(jj)), 'v', 'Color', C.ink2, 'MarkerSize', 4, 'MarkerFaceColor', C.subj); end
            plot(ax, xs, md, '-o', 'Color', C.ink, 'LineWidth', 2, 'MarkerSize', 4, 'MarkerFaceColor', C.ink);
            set(ax, 'XLim', [min(xs) max(xs)] + [-1 1]*0.04*max(max(xs) - min(xs), 1), 'YLim', [lo hi], ...
                'XTick', xs, 'TickDir', 'out', 'Box', 'off', 'FontSize', 8.5, 'XColor', C.ink2, 'YColor', C.ink2);
            plot(ax, ax.XLim, [0 0], '-', 'Color', C.ink2, 'LineWidth', 0.5);
            if ~isempty(refW), plot(ax, refW*[1 1], ax.YLim, '--', 'Color', C.ink2, 'LineWidth', 0.8); end
            if r == 3, xlabel(ax, 'anchor window (ms)'); end
            if c < nC
                lab = par{c};  u = unit{c};
                switch r
                    case 1, yl_ = sprintf('%s/ms', u);
                    case 2, yl_ = '%';
                    otherwise, yl_ = u;
                end
            else
                lab = 'combined (approx.)';  yl_ = 'voxels';
            end
            ylabel(ax, yl_);
            if r == 1 || c == nC
                text(ax, 0.5, 1.04, lab, 'Units', 'normalized', 'HorizontalAlignment', 'center', 'VerticalAlignment', 'bottom', ...
                    'FontSize', 11, 'Color', C.ink, 'Interpreter', 'none', 'Clipping', 'off');
            end
        end
    end
    lax = axes(f, 'Units', 'pixels', 'Position', [0 0 x0 y0top], 'XLim', [0 x0], 'YLim', [0 y0top], 'Visible', 'off');
    for r = 1:3
        text(lax, 30, y0top - (r-1)*(ph + gapY) - ph/2, rows{r,2}, 'Rotation', 90, 'HorizontalAlignment', 'center', ...
            'FontSize', 10, 'Color', C.ink, 'Interpreter', 'none');
    end
    print(f, file, '-dpng', '-r200');  close(f);
end

function [col, mk] = subjectStyle(n)
    % distinct colour x marker per subject: 12 colours, then the next marker shape
    P = [31 119 180; 255 127 14; 44 160 44; 214 39 40; 148 103 189; 140 86 75; 227 119 194; 127 127 127; ...
         188 189 34; 23 190 207; 0 0 128; 128 128 0] / 255;
    shapes = {'o','s','^','d','v'};
    col = zeros(n, 3);  mk = cell(n, 1);
    for k = 1:n
        col(k,:) = P(1 + mod(k-1, size(P,1)), :);
        mk{k} = shapes{1 + mod(floor((k-1) / size(P,1)), numel(shapes))};
    end
end
