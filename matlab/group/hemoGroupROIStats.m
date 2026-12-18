function res = hemoGroupROIStats(allSubjDir, covTableFile, outDir, opts)
% Group statistics on per-subject ROI tables (ase_fit_results_ROI_Stats.csv), one linear model
% per ROI and stat:   value ~ 1 + covariates.
%
% Subjects: the covariate table defines who is in the analysis. Every uncommented row that
% passes opts.select is used if its fit can be found. Problems are reported, not fatal:
%   - a selected subject with no folder, no matching fit run, no ROI table, or a missing
%     covariate value is left out (reason in group_subjects.csv and the report);
%   - a subject folder in allSubjDir with a matching fit run but no row in the table is
%     listed as "not in covariate table" (warning), since it may have been left out by mistake.
%
% Fit run per subject: findFitRun(<subj>/<fitsSubdir>, opts.fitTag), i.e. the latest run
% tagged opts.fitTag (aseFit.sh --tag), or the latest run of any kind when no tag is given.
% The "fit" sections of the chosen runs' config_resolved.json must match (opts.settingsCheck),
% ignoring output-only keys (opts.ignoreFitKeys).
%
% Model: numeric covariates are centred on the mean of the subjects in the analysis, so
% adjMean is the ROI mean at the cohort's mean covariate values (averaged over the categorical
% covariates' observed mix). Text columns, and numeric columns named in opts.categorical, are
% categorical (reference level = first in sorted order). An ROI value is used when it is finite
% and its nVox >= opts.minVox. ROIs with fewer than max(opts.minN, nCoefficients+2) usable
% subjects get NaN results. q = Benjamini-Hochberg FDR across ROIs, per stat and term.
%
% Regional sources (docs/regional-sources.md; hemoRegionStats.sh): a stat named <source>.<measure>
% (ncrc.bER_z) is read from each subject's <session>/<source>/tables/<source>_ROI_Stats.csv (its
% nVox for minVox) and is named <source>_<measure> in the results. opts.regionalCovariates adds such
% measures to every model as a covariate with a value per subject and region (that region's value),
% centred per region on the subjects in its model; a row without it is left out of that region's
% models. A stat is never its own covariate (ncrc.bER_z as a stat is modelled without it).
%
% Derived measures (docs/derived-measures.md; settings group.derived, checked by lib/hemoDerived.py): a stat
% named in opts.derived (a JSON file from hemoDerived.py resolve) is computed per subject and region from its
% inputs: fit ROI-table columns, regional-source columns and numeric covariate-table columns (one value per
% subject), by the expression in postfix order. Missing when any input is; its nVox (for minVox) is the
% smallest of its fit and source inputs' (a source column's <measure>_nFinite where the table has it).
%
% Outputs in outDir:
%   group_ROI_Stats.csv  one row per ROI (row names = ROI names, like the per-subject tables);
%                        columns <stat>_n, _mean, _sd, _adjMean, and <stat>_<term>_beta/_se/_t/_p/_q
%                        for each model term. Can be painted with hemoPaintROIStats.
%   group_ROI_long.csv   every value used: subject x ROI x stat, with nVox and the covariates; also the
%                        columns the plots color and mark by (opts.colorBy, opts.markerBy) and, with
%                        opts.subsetLine, inSubset (1 = the subject passes that filter)
%   group_ROI_wide.csv   the same subjects, one row per subject x ROI: the covariate table's columns, each
%                        fit stat in a column, and every measure (mean) of each regional source used, also
%                        those not modelled, named <source>_<measure>; read from the tables the run used,
%                        before minVox (the values as the tables give them); with opts.wideTable also chosen
%                        fit or source table columns under new names and 1/0 region flags (at the end, in
%                        that order) and covariate values relabelled (group.wideTable; models keep the coding)
%   group_subjects.csv   every selected subject: included or not (reason), fit run, covariates
%   group_report.txt     inputs, cohort, exclusions, settings check, centring values, ROI counts
    arguments
        allSubjDir {mustBeTextScalar}
        covTableFile {mustBeTextScalar}
        outDir {mustBeTextScalar}
        opts.select = strings(0,1)            % filters, see applyCovFilters (ANDed)
        opts.covariates = strings(0,1)        % covariate table columns used as covariates
        opts.categorical = strings(0,1)       % numeric columns to treat as categorical (e.g. sex)
        opts.stats = ["OEF","R2P","vCBV"]
        opts.regionalCovariates = strings(0,1) % <source>.<measure>: per-region covariates
        opts.derived (1,1) string = ""        % JSON of derived measures (hemoDerived.py resolve); "" = none
        opts.fitTag = ""
        opts.tag = ""                         % this group run's label (hemoGroupStats.sh --tag): manifest and report
        opts.fitsSubdir = "ase/fits"          % relative to each session folder (aseSessionRoot)
        opts.tableName = "ase_fit_results_ROI_Stats.csv"
        opts.minVox (1,1) double = 0
        opts.minN (1,1) double = 5
        opts.settingsCheck {mustBeMember(opts.settingsCheck,["error","warn","off"])} = "error"
        opts.ignoreFitKeys = ["verbose","fitOutputs","overwriteOpts","writeOpts","writeRawMaps","saveSorted"]   % output choices (the last three: runs before 2026-12-14)
        opts.colorBy (1,1) string = ""       % covariate-table column the plots color points by ("" = one color)
        opts.markerBy (1,1) string = ""       % column the plots choose marker shapes by ("" = circles)
        opts.subsetLine (1,1) string = ""     % filter (as select): the plots add the model on these subjects
        opts.wideTable (1,1) string = ""      % JSON of the wide table's extra columns (hemoWideTable.py resolve); "" = none
        opts.overwrite (1,1) logical = false
        opts.verbose (1,1) logical = true
    end
    allSubjDir = string(allSubjDir);  outDir = string(outDir);
    covs = toStrings(opts.covariates);  catCols = toStrings(opts.categorical);
    statsGiven = toStrings(opts.stats);
    [stats, statSrc, statMeas] = parseMeasures(statsGiven, "stats");
    [rcNames, rcSrc, rcMeas] = parseMeasures(toStrings(opts.regionalCovariates), "regionalCovariates");
    D = struct();
    if strlength(opts.derived) > 0, D = jsondecode(fileread(opts.derived)); end
    WT = struct('columns', [], 'regionFlags', [], 'recode', [], 'rename', []);
    if strlength(opts.wideTable) > 0, WT = jsondecode(fileread(opts.wideTable)); end
    isDer = strlength(statSrc) == 0 & arrayfun(@(s) isfield(D, s), stats);
    derSrc = strings(0,1);
    for s = stats(isDer).'
        in = D.(s).inputs;
        derSrc = [derSrc; string({in(string({in.kind}) == "source").source}).']; %#ok<AGROW>
    end
    wtSrc = strings(0,1);                          % sources named by group.wideTable.columns (ncrc.nVox)
    for k = 1:numel(WT.columns), wtSrc(end+1,1) = string(WT.columns(k).source); end %#ok<AGROW>
    srcUsed = unique([statSrc(strlength(statSrc) > 0); rcSrc; derSrc; wtSrc(strlength(wtSrc) > 0)], 'stable');
    fitStats = stats(strlength(statSrc) == 0 & ~isDer);
    select = string(opts.select);  select = select(:);   % filters contain commas: never split
    v = opts.verbose;
    assert(isfolder(allSubjDir), 'allSubjDir not found: %s', allSubjDir);
    assert(~isempty(stats), 'No stats requested.');
    assert(numel(unique(stats)) == numel(stats), 'A stat is listed twice: %s.', strjoin(statsGiven, ', '));
    % tables/ (stats, long, subjects), the report and group_manifest.json at the top (docs/outputs.md, Group runs)
    outFiles = [fullfile(outDir, "tables", ["group_ROI_Stats.csv","group_ROI_long.csv","group_subjects.csv"]), ...
                fullfile(outDir, "group_report.txt"), fullfile(outDir, "tables", "group_ROI_wide.csv")];
    if ~opts.overwrite && any(isfile(outFiles))
        error('Output already exists in %s (set overwrite to replace it).', outDir);
    end
    report = strings(0,1);
    addR = @(varargin) sprintf(varargin{:});

    %% ---- covariate table and selection ----
    [C, cinfo] = readCovTable(covTableFile);
    [keep, fdesc] = applyCovFilters(C, select);
    vn = string(C.Properties.VariableNames);
    covVar = strings(size(covs));
    for k = 1:numel(covs)
        hit = find(strcmpi(vn, covs(k)) | strcmpi(vn, matlab.lang.makeValidName(covs(k))), 1);
        assert(~isempty(hit), 'Covariate "%s" is not a column of %s (columns: %s).', ...
            covs(k), covTableFile, strjoin(vn(2:end), ', '));
        assert(hit > 1, 'The subject ID column cannot be a covariate.');
        covVar(k) = vn(hit);
    end
    for k = 1:numel(catCols)
        hit = find(strcmpi(vn, catCols(k)) | strcmpi(vn, matlab.lang.makeValidName(catCols(k))), 1);
        assert(~isempty(hit), 'Categorical column "%s" is not in %s.', catCols(k), covTableFile);
        catCols(k) = vn(hit);
    end
    isCat = ismember(covVar, catCols) | arrayfun(@(c) ~isnumeric(C.(c)), covVar);
    clash = intersect(lower(rcNames), lower(vn));
    assert(isempty(clash), 'Regional covariate name %s is also a column of %s.', strjoin(clash, ', '), covTableFile);
    % plot columns (checked here, before any work): written to the long table for the viewer and figures
    plotCols = strings(0,1);
    for nm = [opts.colorBy, opts.markerBy]
        if strlength(nm) == 0, continue; end
        hit = find(strcmpi(vn, nm) | strcmpi(vn, matlab.lang.makeValidName(nm)), 1);
        assert(~isempty(hit) && hit > 1, 'Plot column "%s" (colorBy / markerBy) is not a column of %s (columns: %s).', ...
            nm, covTableFile, strjoin(vn(2:end), ', '));
        plotCols(end+1,1) = vn(hit); %#ok<AGROW>
    end
    plotCols = unique(plotCols, 'stable');
    clash = intersect(lower(stats(isDer)), lower(vn));
    assert(isempty(clash), 'Derived measure name %s is also a column of %s.', strjoin(clash, ', '), covTableFile);
    % derived measures' covariate inputs (cov.<column>): numeric columns of the table
    derCov = struct();                               % derived stat -> covariate column per input ("" otherwise)
    for s = stats(isDer).'
        in = D.(s).inputs;  cc = strings(numel(in),1);
        for k = find(string({in.kind}) == "cov")
            hit = find(strcmpi(vn, in(k).column) | strcmpi(vn, matlab.lang.makeValidName(in(k).column)), 1);
            assert(~isempty(hit) && hit > 1, 'Derived measure %s: %s is not a column of %s (columns: %s).', ...
                s, in(k).name, covTableFile, strjoin(vn(2:end), ', '));
            assert(isnumeric(C.(vn(hit))), 'Derived measure %s: %s is not numeric.', s, in(k).name);
            cc(k) = vn(hit);
        end
        derCov.(s) = cc;
    end
    inSubsetAll = [];
    if strlength(strtrim(opts.subsetLine)) > 0
        inSubsetAll = applyCovFilters(C, opts.subsetLine);       % errors on a bad filter or column
    end

    S = C(keep, :);
    nSel = height(S);
    subj = struct('id',S.subject, 'included',true(nSel,1), 'reason',strings(nSel,1), 'runDir',strings(nSel,1));
    if v, fprintf('%d of %d subject(s) in %s pass the selection.\n', nSel, height(C), covTableFile); end

    % missing covariate values
    for k = 1:numel(covVar)
        miss = ismissing(S.(covVar(k)));
        for i = find(miss & subj.included).'
            subj.included(i) = false;  subj.reason(i) = "missing covariate " + covVar(k);
        end
    end

    %% ---- find fit runs and read tables ----
    tbls = cell(nSel,1);  fitCfg = cell(nSel,1);
    srcT = repmat({struct()}, nSel, 1);          % per subject: source -> its region table
    srcFile = strings(nSel, numel(srcUsed));      % "" = the subject has no table of that source
    for i = 1:nSel
        if ~subj.included(i), continue; end
        sdir = aseSessionRoot(allSubjDir, subj.id(i));
        if ~isfolder(sdir)
            subj.included(i) = false;  subj.reason(i) = "no session folder";  continue
        end
        [runDir, rinfo] = findFitRun(fullfile(sdir, opts.fitsSubdir), opts.fitTag);
        if strlength(runDir) == 0
            subj.included(i) = false;  subj.reason(i) = rinfo.reason;  continue
        end
        subj.runDir(i) = runDir;
        tf = fullfile(runDir, "tables", opts.tableName);       % runs since 2026-12-14: tables/
        if ~isfile(tf), tf = fullfile(runDir, opts.tableName); end   % older runs: flat
        if ~isfile(tf)
            subj.included(i) = false;  subj.reason(i) = "no " + opts.tableName + " in " + runDir;  continue
        end
        t = readtable(tf, 'ReadRowNames', true, 'VariableNamingRule', 'preserve');
        missStats = setdiff(fitStats, string(t.Properties.VariableNames), 'stable');
        if ~isempty(fitStats) && numel(missStats) == numel(fitStats)
            subj.included(i) = false;  subj.reason(i) = "ROI table has none of the stats";  continue
        end
        for k = 1:numel(srcUsed)
            sf = fullfile(sdir, srcUsed(k), "tables", srcUsed(k) + "_ROI_Stats.csv");
            if isfile(sf)
                srcT{i}.(srcUsed(k)) = readtable(sf, 'ReadRowNames', true, 'VariableNamingRule', 'preserve');
                srcFile(i,k) = sf;
            end
        end
        if opts.minVox > 0 && ~ismember("nVox", string(t.Properties.VariableNames))
            error('minVox is set but %s has no nVox column.', tf);
        end
        if ~isempty(missStats)
            report(end+1,1) = addR('Warning: %s: ROI table lacks %s (treated as missing).', ...
                subj.id(i), strjoin(missStats, ', ')); %#ok<AGROW>
        end
        tbls{i} = t;
        cf = fullfile(runDir, 'config_resolved.json');
        if isfile(cf)
            c = jsondecode(fileread(cf));
            if isfield(c, 'fit'), fitCfg{i} = c.fit; end
        end
    end

    %% ---- subjects with fits that are not in the table ----
    listed = [C.subject; cinfo.commented];
    unlisted = strings(0,1);
    for id = aseSessionRoot(allSubjDir).'
        if ismember(id, listed), continue; end
        if strlength(findFitRun(fullfile(aseSessionRoot(allSubjDir, id), opts.fitsSubdir), opts.fitTag)) > 0
            unlisted(end+1,1) = id; %#ok<AGROW>
        end
    end
    commentedWithFit = strings(0,1);
    for id = cinfo.commented.'
        if isfolder(aseSessionRoot(allSubjDir, id)) && ...
                strlength(findFitRun(fullfile(aseSessionRoot(allSubjDir, id), opts.fitsSubdir), opts.fitTag)) > 0
            commentedWithFit(end+1,1) = id; %#ok<AGROW>
        end
    end

    %% ---- settings check ----
    inc = find(subj.included);
    settingsMsg = strings(0,1);
    if opts.settingsCheck ~= "off" && ~isempty(inc)
        noCfg = inc(cellfun(@isempty, fitCfg(inc)));
        if ~isempty(noCfg)
            settingsMsg(end+1,1) = "no config_resolved.json (fit section) for: " + strjoin(subj.id(noCfg), ', ');
        end
        have = setdiff(inc, noCfg, 'stable');
        if numel(have) > 1
            keys = strings(0,1);
            for i = have.', keys = union(keys, string(fieldnames(fitCfg{i}))); end
            keys = setdiff(keys, toStrings(opts.ignoreFitKeys));
            for key = keys.'
                enc = strings(numel(have),1);
                for j = 1:numel(have)
                    f = fitCfg{have(j)};
                    if isfield(f, key), enc(j) = string(jsonencode(f.(key))); else, enc(j) = "<absent>"; end
                end
                [u,~,g] = unique(enc);
                if numel(u) > 1
                    parts = strings(numel(u),1);
                    for m = 1:numel(u)
                        parts(m) = u(m) + " (" + strjoin(subj.id(have(g==m)), ', ') + ")";
                    end
                    settingsMsg(end+1,1) = "fit." + key + " differs: " + strjoin(parts, '; '); %#ok<AGROW>
                end
            end
        end
        if ~isempty(settingsMsg)
            msg = sprintf('Fit settings differ between subjects:\n  %s', strjoin(settingsMsg, newline + "  "));
            if opts.settingsCheck == "error"
                error('%s\n(Refit with the same settings, choose runs with --fitTag, or set settingsCheck to "warn".)', msg);
            else
                warning('%s', msg);
            end
        end
    end

    %% ---- long table ----
    inc = find(subj.included);
    assert(~isempty(inc), 'No subjects left to analyse. Reasons:\n  %s', ...
        strjoin(subj.id + ": " + subj.reason, newline + "  "));
    roiNames = strings(0,1);
    for i = inc.'
        roiNames = union(roiNames, string(tbls{i}.Properties.RowNames), 'stable');
        for f = string(fieldnames(srcT{i})).', roiNames = union(roiNames, string(srcT{i}.(f).Properties.RowNames), 'stable'); end
    end
    L = cell(numel(inc),1);
    for j = 1:numel(inc)
        i = inc(j);
        parts = cell(numel(stats),1);
        for s = 1:numel(stats)
            if isDer(s)
                [rn, val, nv] = derivedValues(D.(stats(s)), derCov.(stats(s)), tbls{i}, srcT{i}, S(i,:));
                parts{s} = table(repmat(subj.id(i),numel(rn),1), rn, repmat(stats(s),numel(rn),1), val, nv, ...
                    'VariableNames', {'subject','roi','stat','value','nVox'});
                continue
            elseif strlength(statSrc(s)) == 0
                t = tbls{i};  col = stats(s);
            elseif isfield(srcT{i}, statSrc(s))
                t = srcT{i}.(statSrc(s));  col = statMeas(s);
            else
                continue                                   % no table of that source: no values
            end
            rn = string(t.Properties.RowNames);
            nv = NaN(numel(rn),1);
            if ismember("nVox", string(t.Properties.VariableNames)), nv = t.nVox; end
            if ismember(col, string(t.Properties.VariableNames)), val = t.(col); else, val = NaN(numel(rn),1); end
            parts{s} = table(repmat(subj.id(i),numel(rn),1), rn, repmat(stats(s),numel(rn),1), double(val), nv, ...
                'VariableNames', {'subject','roi','stat','value','nVox'});
        end
        L{j} = vertcat(parts{:});
    end
    L = vertcat(L{:});
    assert(~isempty(L), 'No values of %s for the included subjects.', strjoin(statsGiven, ', '));
    % regional covariates: each subject's value of the same region (NaN where it has none)
    for k = 1:numel(rcNames)
        R0 = cell(numel(inc),1);
        for j = 1:numel(inc)
            i = inc(j);
            if ~isfield(srcT{i}, rcSrc(k)), continue; end
            t = srcT{i}.(rcSrc(k));
            if ~ismember(rcMeas(k), string(t.Properties.VariableNames)), continue; end
            rn = string(t.Properties.RowNames);
            R0{j} = table(repmat(subj.id(i),numel(rn),1), rn, double(t.(rcMeas(k))), 'VariableNames', {'subject','roi',char(rcNames(k))});
        end
        R0 = vertcat(R0{:});
        if isempty(R0), R0 = table(strings(0,1), strings(0,1), zeros(0,1), 'VariableNames', {'subject','roi',char(rcNames(k))}); end
        L.(rcNames(k)) = NaN(height(L),1);
        [hit, loc] = ismember(L.subject + "|" + L.roi, R0.subject + "|" + R0.roi);
        L.(rcNames(k))(hit) = R0.(rcNames(k))(loc(hit));
    end
    Ccov = S(inc, ["subject", covVar(:).']);
    L = join(L, Ccov, 'Keys', 'subject');

    %% ---- covariates: centring and categorical coding ----
    centers = NaN(numel(covVar),1);
    for k = 1:numel(covVar)
        if isCat(k)
            L.(covVar(k)) = removecats(categorical(string(L.(covVar(k)))));
        else
            centers(k) = mean(Ccov.(covVar(k)));
            L.(covVar(k)) = L.(covVar(k)) - centers(k);
        end
    end

    %% ---- per-ROI models ----
    % expected coefficient names (fitlm naming): numeric -> name; categorical -> name_level for
    % each non-reference level present in the cohort
    expTerms = strings(0,1);
    for k = 1:numel(covVar)
        if isCat(k)
            lv = string(categories(L.(covVar(k))));
            expTerms = [expTerms; matlab.lang.makeValidName(covVar(k) + "_" + lv(2:end))]; %#ok<AGROW>
        else
            expTerms(end+1,1) = covVar(k); %#ok<AGROW>
        end
    end
    formula = "value ~ 1";
    if ~isempty(covVar), formula = formula + " + " + strjoin(covVar, " + "); end
    baseTerms = expTerms;  baseFormula = formula;
    nR = numel(roiNames);
    out = table('RowNames', cellstr(roiNames));
    termCols = struct();       % per stat: list of term names seen
    roiNotes = strings(0,1);
    ws = warning('off', 'stats:LinearModel:RankDefDesignMat');
    cleanupWarn = onCleanup(@() warning(ws));
    for s = 1:numel(stats)
        st = stats(s);
        rcUse = rcNames(rcNames ~= st);              % a stat is not its own covariate
        expTerms = [baseTerms; rcUse];
        formula = baseFormula;
        if ~isempty(rcUse), formula = formula + " + " + strjoin(rcUse, " + "); end
        n = zeros(nR,1);  mu = NaN(nR,1);  sd = NaN(nR,1);  adj = NaN(nR,1);
        coef = struct();       % term -> [beta se t p] per ROI; every expected term gets a column
        for tn = expTerms.', coef.(tn) = NaN(nR,4); end
        Ls = L(L.stat == st, :);
        for r = 1:nR
            d = Ls(Ls.roi == roiNames(r), :);
            use = isfinite(d.value);
            if opts.minVox > 0, use = use & d.nVox >= opts.minVox; end
            for rc = rcUse.', use = use & isfinite(d.(rc)); end
            d = d(use, :);
            for rc = rcUse.', d.(rc) = d.(rc) - mean(d.(rc)); end   % centred per region
            n(r) = height(d);
            if n(r) > 0, mu(r) = mean(d.value); end
            if n(r) > 1, sd(r) = std(d.value); end
            nCoef = 1 + numel(rcUse);
            for k = 1:numel(covVar)
                if isCat(k), nCoef = nCoef + max(numel(categories(removecats(d.(covVar(k))))) - 1, 0);
                else, nCoef = nCoef + 1; end
            end
            if n(r) < max(opts.minN, nCoef + 2)
                if n(r) > 0
                    roiNotes(end+1,1) = sprintf('%s / %s: n = %d, below the minimum %d (no model).', ...
                        st, roiNames(r), n(r), max(opts.minN, nCoef + 2)); %#ok<AGROW>
                end
                continue
            end
            for k = find(isCat).', d.(covVar(k)) = removecats(d.(covVar(k))); end
            mdl = fitlm(d, char(formula));
            if mdl.NumEstimatedCoefficients < mdl.NumCoefficients
                roiNotes(end+1,1) = sprintf('%s / %s: rank-deficient design (no model).', st, roiNames(r)); %#ok<AGROW>
                continue
            end
            dc = d;
            for k = find(~isCat).', dc.(covVar(k)) = zeros(height(dc),1); end
            for rc = rcUse.', dc.(rc) = zeros(height(dc),1); end
            adj(r) = mean(predict(mdl, dc));
            ct = mdl.Coefficients;
            names = string(ct.Properties.RowNames);
            for m = 1:numel(names)
                if names(m) == "(Intercept)", continue; end
                key = matlab.lang.makeValidName(names(m));
                if ~isfield(coef, key), coef.(key) = NaN(nR,4); end
                coef.(key)(r,:) = [ct.Estimate(m), ct.SE(m), ct.tStat(m), ct.pValue(m)];
            end
        end
        out.(st + "_n") = n;  out.(st + "_mean") = mu;  out.(st + "_sd") = sd;  out.(st + "_adjMean") = adj;
        terms = string(fieldnames(coef));
        termCols.(st) = terms;
        for m = 1:numel(terms)
            c = coef.(terms(m));
            out.(st + "_" + terms(m) + "_beta") = c(:,1);
            out.(st + "_" + terms(m) + "_se")   = c(:,2);
            out.(st + "_" + terms(m) + "_t")    = c(:,3);
            out.(st + "_" + terms(m) + "_p")    = c(:,4);
            out.(st + "_" + terms(m) + "_q")    = bhFDR(c(:,4));
        end
    end

    %% ---- write ----
    if ~isfolder(fullfile(outDir, "tables")), mkdir(fullfile(outDir, "tables")); end
    writetable(out, outFiles(1), 'WriteRowNames', true);
    Lw = L;
    for k = find(~isCat).', Lw.(covVar(k)) = Lw.(covVar(k)) + centers(k); end   % write raw values
    extra = setdiff(plotCols, covVar, 'stable');                  % plot columns that are not covariates
    if ~isempty(extra), Lw = join(Lw, S(inc, ["subject", extra(:).']), 'Keys', 'subject'); end
    if ~isempty(inSubsetAll)
        sub = C.subject(inSubsetAll);
        Lw.inSubset = double(ismember(Lw.subject, sub));
    end
    writetable(Lw, outFiles(2));
    ST = table(subj.id, subj.included, subj.reason, subj.runDir, 'VariableNames', {'subject','included','reason','runDir'});
    for k = 1:numel(srcUsed), ST.(srcUsed(k) + "Table") = srcFile(:,k); end
    ST = [ST, S(:, 2:end)];
    writetable(ST, outFiles(3));
    [W, wideNote] = wideTable(inc, subj.id, tbls, srcT, srcUsed, fitStats, stats(~isDer), statSrc(~isDer), statMeas(~isDer), S(inc, :), WT);
    for s = stats(isDer).'                                     % derived values as computed (before minVox)
        Ld = L(L.stat == s, :);
        W.(s) = NaN(height(W),1);
        [hit, loc] = ismember(W.subject + "|" + W.roi, Ld.subject + "|" + Ld.roi);
        W.(s)(hit) = Ld.value(loc(hit));
    end
    [W, wtNotes] = wideTableExtras(W, WT);
    writetable(W, outFiles(5));
    if strlength(wideNote) > 0, report(end+1,1) = wideNote; end
    report = [report; wtNotes];

    R = strings(0,1);
    R(end+1,1) = "ASE group ROI statistics";
    R(end+1,1) = "created:        " + string(datetime('now','Format','yyyy-MM-dd HH:mm:ss'));
    R(end+1,1) = "allSubjDir:     " + allSubjDir;
    R(end+1,1) = "covariate table: " + string(covTableFile);
    if strlength(string(opts.tag)) > 0, R(end+1,1) = "group run tag:  " + string(opts.tag); end
    R(end+1,1) = "fits:           <subj>/" + opts.fitsSubdir + ", tag: " + tern(strlength(string(opts.fitTag)) > 0, string(opts.fitTag), "(none: latest run)");
    R(end+1,1) = "ROI table:      " + opts.tableName;
    R(end+1,1) = "stats:          " + strjoin(statsGiven, ', ');
    R(end+1,1) = "model:          " + baseFormula + strjoin(" + " + rcNames(:).', "");
    if ~isempty(rcNames)
        R(end+1,1) = "regional covariates: " + strjoin(rcNames, ', ') + " (centred per region; a stat is not its own covariate)";
    end
    for s = stats(isDer).'
        d = D.(s);
        R(end+1,1) = "derived:        " + s + " = " + string(d.expr) + tern(strlength(string(d.doc)) > 0, "  (" + string(d.doc) + ")", ""); %#ok<AGROW>
        for k = 1:numel(d.inputs)
            R(end+1,1) = "                  " + string(d.inputs(k).name) + ": " + string(d.inputs(k).meaning); %#ok<AGROW>
        end
    end
    R(end+1,1) = "minVox: " + opts.minVox + ", minN: " + opts.minN + ", settings check: " + opts.settingsCheck;
    R(end+1,1) = "";
    R(end+1,1) = "Selection (" + height(C) + " uncommented rows):";
    if isempty(fdesc), R(end+1,1) = "  (no filters: all rows)"; else, R = [R; "  " + fdesc]; end
    R(end+1,1) = "  selected: " + nSel + ", included: " + nnz(subj.included);
    if ~isempty(cinfo.commented)
        R(end+1,1) = "  commented-out rows (skipped): " + strjoin(cinfo.commented, ', ');
    end
    R(end+1,1) = "";
    R(end+1,1) = "Covariates:";
    if isempty(covVar), R(end+1,1) = "  (none)"; end
    for k = 1:numel(covVar)
        if isCat(k)
            lv = categories(L.(covVar(k)));
            R(end+1,1) = "  " + covVar(k) + ": categorical, levels " + strjoin(string(lv), ', ') + ...
                " (reference " + string(lv{1}) + ")"; %#ok<AGROW>
        else
            x = Ccov.(covVar(k));
            R(end+1,1) = sprintf('  %s: numeric, centred on %.4g (range %.4g to %.4g)', covVar(k), centers(k), min(x), max(x)); %#ok<AGROW>
        end
    end
    R(end+1,1) = "";
    R(end+1,1) = "Subjects:";
    for i = 1:nSel
        if subj.included(i)
            R(end+1,1) = "  + " + subj.id(i) + "  " + subj.runDir(i); %#ok<AGROW>
        else
            R(end+1,1) = "  - " + subj.id(i) + "  EXCLUDED: " + subj.reason(i); %#ok<AGROW>
        end
    end
    if ~isempty(unlisted)
        R(end+1,1) = "";
        R(end+1,1) = "Warning: subject folder(s) with a matching fit run but no row in the covariate table:";
        R(end+1,1) = "  " + strjoin(unlisted, ', ');
    end
    if ~isempty(commentedWithFit)
        R(end+1,1) = "";
        R(end+1,1) = "Note: commented-out subject(s) that do have a matching fit run: " + strjoin(commentedWithFit, ', ');
    end
    R(end+1,1) = "";
    R(end+1,1) = "Settings check:";
    if opts.settingsCheck == "off", R(end+1,1) = "  off";
    elseif isempty(settingsMsg), R(end+1,1) = "  all included runs have the same fit settings";
    else, R = [R; "  WARNING: " + settingsMsg];
    end
    if ~isempty(srcUsed)
        R(end+1,1) = "";
        R(end+1,1) = "Regional sources (<session>/<source>/tables/<source>_ROI_Stats.csv):";
        incl = subj.included;
        for k = 1:numel(srcUsed)
            have = incl & strlength(srcFile(:,k)) > 0;
            R(end+1,1) = sprintf('  %s: %d of %d included subjects have a table', srcUsed(k), nnz(have), nnz(incl)); %#ok<AGROW>
            if any(incl & ~have)
                R(end+1,1) = "    without (left out of models using it): " + strjoin(subj.id(incl & ~have), ', '); %#ok<AGROW>
            end
        end
    end
    if ~isempty(report), R(end+1,1) = ""; R = [R; report]; end
    R(end+1,1) = "";
    for s = 1:numel(stats)
        st = stats(s);
        nm = out.(st + "_n");
        R(end+1,1) = sprintf('%s: %d ROIs, %d with a model; subjects per ROI %d to %d', st, nR, ...
            nnz(isfinite(out.(st + "_adjMean"))), min(nm), max(nm)); %#ok<AGROW>
        for term = termCols.(st).'
            q = out.(st + "_" + term + "_q");
            R(end+1,1) = sprintf('  %s: %d ROI(s) with q < 0.05', term, nnz(q < 0.05)); %#ok<AGROW>
        end
    end
    if ~isempty(roiNotes)
        R(end+1,1) = "";
        R(end+1,1) = "ROIs without a model:";
        R = [R; "  " + roiNotes];
    end
    writelines(R, outFiles(4));
    manFile = writeGroupManifest(outDir, outFiles, allSubjDir, covTableFile, opts, subj, settingsMsg, srcUsed, srcFile, D, stats(isDer));
    if v, fprintf('%s\n', strjoin(R, newline)); fprintf('Wrote %s\n', strjoin([outFiles, manFile], ', ')); end

    res = struct('table', out, 'long', Lw, 'wide', W, 'subjects', ST, 'unlisted', unlisted, ...
        'settingsMsg', settingsMsg, 'centers', centers, 'covariates', covVar, 'files', outFiles);
end

function [W, note] = wideTable(inc, ids, tbls, srcT, srcUsed, fitStats, stats, statSrc, statMeas, Cinc, WT)
% group_ROI_wide.csv: one row per included subject and ROI (the ROIs of its fit and source tables): the
% covariate table's columns, the fit stats, then the source stats asked for and every other measure of each
% source used (a source measure M is a column whose M_med is also there: the mean; its _med only if asked)
    cols = strings(0,1);  from = strings(0,1);  meas = strings(0,1);
    for s = 1:numel(fitStats), cols(end+1,1) = fitStats(s); from(end+1,1) = ""; meas(end+1,1) = fitStats(s); end %#ok<AGROW>
    for s = find(strlength(statSrc) > 0).'
        cols(end+1,1) = stats(s); from(end+1,1) = statSrc(s); meas(end+1,1) = statMeas(s); %#ok<AGROW>
    end
    for k = 1:numel(srcUsed)
        found = strings(0,1);
        for i = inc.'
            if ~isfield(srcT{i}, srcUsed(k)), continue; end
            vn = string(srcT{i}.(srcUsed(k)).Properties.VariableNames);
            found = union(found, vn(ismember(vn + "_med", vn)), 'stable');
        end
        for m = found.'
            nm = srcUsed(k) + "_" + m;
            if ~ismember(nm, cols), cols(end+1,1) = nm; from(end+1,1) = srcUsed(k); meas(end+1,1) = m; end %#ok<AGROW>
        end
    end
    for k = 1:numel(WT.columns)                    % group.wideTable.columns: fit or source table columns, renamed
        nm = string(WT.columns(k).name);
        if ismember(lower(nm), lower(cols))
            error('group.wideTable.columns: %s is already a column of the wide table', nm);
        end
        cols(end+1,1) = nm; from(end+1,1) = string(WT.columns(k).source); meas(end+1,1) = string(WT.columns(k).column); %#ok<AGROW>
    end
    parts = cell(numel(inc),1);
    for j = 1:numel(inc)
        i = inc(j);
        rn = string(tbls{i}.Properties.RowNames);
        for f = string(fieldnames(srcT{i})).', rn = union(rn, string(srcT{i}.(f).Properties.RowNames), 'stable'); end
        T = table(repmat(string(ids(i)), numel(rn), 1), rn, 'VariableNames', {'subject','roi'});
        for c = 1:numel(cols)
            v = NaN(numel(rn),1);
            if strlength(from(c)) == 0, t = tbls{i};
            elseif isfield(srcT{i}, from(c)), t = srcT{i}.(from(c));
            else, t = [];
            end
            if ~isempty(t) && ismember(meas(c), string(t.Properties.VariableNames))
                [hit, loc] = ismember(rn, string(t.Properties.RowNames));
                x = double(t.(meas(c)));  v(hit) = x(loc(hit));
            end
            T.(cols(c)) = v;
        end
        parts{j} = T;
    end
    W = vertcat(parts{:});
    covCols = string(Cinc.Properties.VariableNames(2:end));
    clash = intersect(lower(covCols), lower(["roi"; cols]));
    note = "";
    if ~isempty(clash)
        keep = ~ismember(lower(covCols), clash);
        note = "Note: group_ROI_wide.csv leaves out covariate-table column(s) named like a measure: " + strjoin(covCols(~keep), ', ');
        covCols = covCols(keep);
    end
    Cw = Cinc(:, ["subject", covCols]);  Cw.subject = string(Cw.subject);
    W = join(W, Cw, 'Keys', 'subject');
    W = W(:, ["subject", "roi", covCols, cols(:).']);
end

function [W, notes] = wideTableExtras(W, WT)
% group.wideTable: rows of dropped regions left out, region flags (1/0), relabelled covariate values, the extra
% columns moved to the end (columns, then flags, in the settings' order), the label code after the region
% column, then columns renamed; notes for the report
    notes = strings(0,1);
    extra = strings(0,1);
    if isfield(WT, 'dropRegions') && ~isempty(WT.dropRegions.patterns)
        drop = false(height(W),1);
        for p = string(WT.dropRegions.patterns(:)).'
            m = wildMatch(W.roi, p);
            if ~any(m)
                notes(end+1,1) = "Note: group.wideTable.dropRegions: no region matches " + p; %#ok<AGROW>
            end
            drop = drop | m;
        end
        W(drop,:) = [];
    end
    for k = 1:numel(WT.columns)
        nm = string(WT.columns(k).name);
        extra(end+1,1) = nm; %#ok<AGROW>
        if all(isnan(W.(nm)))
            src = string(WT.columns(k).source);
            notes(end+1,1) = "Note: group.wideTable.columns." + nm + ": no " + tern(strlength(src) > 0, src + " table", ...
                "fit table") + " has column " + string(WT.columns(k).column) + " (all NaN)"; %#ok<AGROW>
        end
    end
    for k = 1:numel(WT.regionFlags)
        nm = string(WT.regionFlags(k).name);
        if ismember(lower(nm), lower(string(W.Properties.VariableNames)))
            error('group.wideTable.regionFlags: %s is already a column of the wide table', nm);
        end
        pats = string(WT.regionFlags(k).patterns);
        hit = false(height(W),1);
        for p = pats(:).'
            m = wildMatch(W.roi, p);
            if ~any(m)
                notes(end+1,1) = "Note: group.wideTable.regionFlags." + nm + ": no region matches " + p; %#ok<AGROW>
            end
            hit = hit | m;
        end
        W.(nm) = double(hit);
        extra(end+1,1) = nm; %#ok<AGROW>
    end
    for k = 1:numel(WT.recode)
        c = string(WT.recode(k).column);
        if ~ismember(c, string(W.Properties.VariableNames))
            notes(end+1,1) = "Note: group.wideTable.recode: no column " + c + " in the wide table"; %#ok<AGROW>
            continue
        end
        v = W.(c);
        if isnumeric(v) || islogical(v), sv = string(v); else, sv = string(v); end
        out = sv;
        pr = WT.recode(k).pairs;
        for j = 1:numel(pr)
            out(sv == string(pr(j).from)) = string(pr(j).to);
        end
        W.(c) = out;
    end
    if ~isempty(extra)                            % at the end
        vn = string(W.Properties.VariableNames);
        W = W(:, [vn(~ismember(vn, extra)), extra(:).']);
    end
    if isfield(WT, 'labelCode') && ~isempty(WT.labelCode)   % after the region column
        nm = string(WT.labelCode(1).name);
        vn = string(W.Properties.VariableNames);
        if ismember(lower(nm), lower(vn))
            error('group.wideTable.labelCode: %s is already a column of the wide table', nm);
        end
        [hit, loc] = ismember(W.roi, string(WT.labelCode(1).regions));
        codes = double(WT.labelCode(1).codes(:));
        c = NaN(height(W),1);  c(hit) = codes(loc(hit));
        if any(~hit)
            notes(end+1,1) = "Note: group.wideTable.labelCode: no code in " + strjoin(string(WT.labelCode(1).luts), ', ') + ...
                " for " + strjoin(unique(W.roi(~hit)).', ', '); %#ok<AGROW>
        end
        W.(nm) = c;
        r = find(vn == "roi");
        W = W(:, [vn(1:r), nm, vn(r+1:end)]);
    end
    if isfield(WT, 'rename')                      % last, so every other key uses the usual names
        for k = 1:numel(WT.rename)
            a = string(WT.rename(k).from);  b = string(WT.rename(k).to);
            vn = string(W.Properties.VariableNames);
            if ~ismember(a, vn)
                notes(end+1,1) = "Note: group.wideTable.rename: no column " + a + " in the wide table"; %#ok<AGROW>
                continue
            end
            if ismember(lower(b), lower(vn(vn ~= a)))
                error('group.wideTable.rename: %s -> %s: the wide table already has a column %s', a, b, b);
            end
            W = renamevars(W, a, b);
        end
    end
    if isfield(WT, 'order') && ~isempty(WT.order)  % after rename: the names as written
        [W, n] = orderColumns(W, string(WT.order));
        notes = [notes; n];
    end
end

function [W, notes] = orderColumns(W, ord)
% columns in the order named; "*" stands for every column not named, in its current order (none: at the end)
    notes = strings(0,1);
    vn = string(W.Properties.VariableNames);
    named = ord(ord ~= "*");
    gone = named(~ismember(named, vn));
    if ~isempty(gone)
        notes(end+1,1) = "Note: group.wideTable.order: no column " + strjoin(gone, ', ') + " in the wide table";
    end
    rest = vn(~ismember(vn, named));
    if ~any(ord == "*"), ord(end+1) = "*"; end
    out = strings(1,0);
    for o = reshape(ord, 1, [])
        if o == "*", out = [out, rest]; %#ok<AGROW>
        elseif ismember(o, vn), out = [out, o]; %#ok<AGROW>
        end
    end
    W = W(:, cellstr(out));
end

function m = wildMatch(names, pattern)
% names matching a region pattern (* any text, ? one character), whole name
    m = ~cellfun(@isempty, regexp(cellstr(names), "^" + regexptranslate('wildcard', pattern) + "$", 'once'));
end

function manFile = writeGroupManifest(outDir, outFiles, allSubjDir, covTableFile, opts, subj, settingsMsg, srcUsed, srcFile, D, derNames)
% group_manifest.json: what the run is made of, every path absolute (painting adds "painted")
    abs = @(p) string(absPath(char(p)));
    man = struct();
    man.kind = "group";
    man.created = string(datetime('now','Format','yyyy-MM-dd HH:mm:ss'));
    man.allSubjDir = abs(allSubjDir);
    man.covTable = abs(covTableFile);
    man.fitTag = string(opts.fitTag);
    man.tag = string(opts.tag);
    man.settings = struct('select', {cellstr(string(opts.select))}, 'covariates', {cellstr(toStrings(opts.covariates))}, ...
        'categorical', {cellstr(toStrings(opts.categorical))}, 'stats', {cellstr(toStrings(opts.stats))}, ...
        'regionalCovariates', {cellstr(toStrings(opts.regionalCovariates))}, ...
        'minVox', opts.minVox, 'minN', opts.minN, 'settingsCheck', string(opts.settingsCheck), ...
        'fitsSubdir', string(opts.fitsSubdir), 'tableName', string(opts.tableName));
    man.settingsCheck = string(settingsMsg);
    man.plot = struct('colorBy', string(opts.colorBy), 'markerBy', string(opts.markerBy), ...
        'subsetLine', string(opts.subsetLine));                   % the plots' defaults (group_ROI_long.csv columns)
    man.tables = struct('stats', abs(outFiles(1)), 'long', abs(outFiles(2)), 'subjects', abs(outFiles(3)), ...
        'wide', abs(outFiles(5)));
    man.report = abs(outFiles(4));
    runs = strings(0,1);  ids = strings(0,1);
    for i = 1:numel(subj.id)
        if subj.included(i), ids(end+1,1) = string(subj.id(i)); runs(end+1,1) = abs(subj.runDir(i)); end %#ok<AGROW>
    end
    man.fitRuns = struct('subject', cellstr(ids), 'run', cellstr(runs));
    st = struct('subject', {}, 'source', {}, 'table', {});           % the regional-source tables used
    for i = 1:numel(subj.id)
        if ~subj.included(i), continue; end
        for k = 1:numel(srcUsed)
            if strlength(srcFile(i,k)) > 0
                st(end+1) = struct('subject', char(subj.id(i)), 'source', char(srcUsed(k)), 'table', char(abs(srcFile(i,k)))); %#ok<AGROW>
            end
        end
    end
    man.sourceTables = st;
    der = struct('name', {}, 'expr', {}, 'doc', {}, 'inputs', {});   % each derived measure and what its names meant
    for s = derNames(:).'
        d = D.(s);
        in = struct('name', {}, 'meaning', {}, 'sourceDoc', {});
        for k = 1:numel(d.inputs)
            in(end+1) = struct('name', char(d.inputs(k).name), 'meaning', char(d.inputs(k).meaning), ...
                'sourceDoc', char(d.inputs(k).sourceDoc)); %#ok<AGROW>
        end
        der(end+1) = struct('name', char(s), 'expr', char(d.expr), 'doc', char(d.doc), 'inputs', in); %#ok<AGROW>
    end
    man.derived = der;
    if strlength(opts.wideTable) > 0, man.wideTable = jsondecode(fileread(opts.wideTable)); end
    manFile = fullfile(string(outDir), "group_manifest.json");
    writelines(string(jsonencode(man, 'PrettyPrint', true)), manFile);
end

function p = absPath(p)
% p as an absolute path (relative ones from the current folder); empty stays empty
    if isempty(p), return, end
    if ~(startsWith(p, filesep) || ~isempty(regexp(p, '^[A-Za-z]:[\\/]', 'once')))
        p = fullfile(pwd, p);
    end
    p = char(java.io.File(p).toPath().normalize().toString());   % links kept as given
end

function [rn, val, nv] = derivedValues(d, covCol, t, srcTi, covRow)
% One subject's values of a derived measure: per region (the rows of its fit table and of the sources it
% uses), each input's value (NaN where the region or the table is absent), combined by d.postfix; nv is the
% smallest nVox of the fit and source inputs (a source column's <measure>_nFinite, else the table's nVox).
    in = d.inputs;  nIn = numel(in);
    rn = string(t.Properties.RowNames);
    for k = 1:nIn
        if in(k).kind == "source" && isfield(srcTi, in(k).source)
            rn = union(rn, string(srcTi.(in(k).source).Properties.RowNames), 'stable');
        end
    end
    nR = numel(rn);  X = cell(1, nIn);  cnt = NaN(nR, nIn);
    for k = 1:nIn
        switch string(in(k).kind)
            case "cov"
                x = double(covRow.(covCol(k)));
                if isempty(x) || ismissing(x), x = NaN; end
                X{k} = repmat(x, nR, 1);
            otherwise
                tk = [];  col = string(in(k).column);
                if in(k).kind == "fit", tk = t;
                elseif isfield(srcTi, in(k).source), tk = srcTi.(in(k).source);
                end
                X{k} = NaN(nR,1);
                if isempty(tk), continue; end
                vnk = string(tk.Properties.VariableNames);
                [hit, loc] = ismember(rn, string(tk.Properties.RowNames));
                if ismember(col, vnk), x = double(tk.(col)); X{k}(hit) = x(loc(hit)); end
                cc = "nVox";
                if in(k).kind == "source" && ismember(regexprep(col, "_med$", "") + "_nFinite", vnk)
                    cc = regexprep(col, "_med$", "") + "_nFinite";
                end
                if ismember(cc, vnk), x = double(tk.(cc)); cnt(hit,k) = x(loc(hit)); end
        end
    end
    val = evalPostfix(string(d.postfix), X, nR);
    isReg = string({in.kind}) ~= "cov";
    nv = min(cnt(:, isReg), [], 2);                 % NaN if any region input has no count
end

function v = evalPostfix(code, X, nR)
% The expression in postfix order: numbers, $k (input k), + - * / ^ and neg (unary minus), elementwise
    st = cell(0,1);
    for tok = code(:).'
        if startsWith(tok, "$")
            st{end+1} = X{str2double(extractAfter(tok, 1))}; %#ok<AGROW>
        elseif tok == "neg"
            st{end} = -st{end};
        elseif ismember(tok, ["+","-","*","/","^"])
            b = st{end};  a = st{end-1};  st(end) = [];
            switch tok
                case "+", st{end} = a + b;
                case "-", st{end} = a - b;
                case "*", st{end} = a .* b;
                case "/", st{end} = a ./ b;
                case "^", st{end} = a .^ b;
            end
        else
            x = str2double(tok);
            assert(isfinite(x), 'Derived measure: cannot read the number "%s".', tok);
            st{end+1} = x; %#ok<AGROW>
        end
    end
    assert(isscalar(st), 'Derived measure: malformed expression.');
    v = double(st{1}) + zeros(nR, 1);
    v(~isfinite(v)) = NaN;                           % 0/0, x/0: missing, not infinite
end

function [names, src, meas] = parseMeasures(x, what)
% "OEF" -> fit column (src ""); "ncrc.bER_z" -> source ncrc, measure bER_z, named ncrc_bER_z
    names = x;  src = strings(size(x));  meas = strings(size(x));
    for k = 1:numel(x)
        tok = regexp(x(k), '^([A-Za-z][A-Za-z0-9]*)\.([A-Za-z][A-Za-z0-9_]*)$', 'tokens', 'once');
        if ~isempty(tok)
            src(k) = tok(1);  meas(k) = tok(2);  names(k) = tok(1) + "_" + tok(2);
        elseif what == "regionalCovariates"
            error('regionalCovariates: "%s" is not <source>.<measure> (e.g. ncrc.bER_z).', x(k));
        elseif contains(x(k), ".")
            error('stats: "%s" is not <source>.<measure> (letters and digits, then letters, digits and _).', x(k));
        end
    end
end

function s = toStrings(x)
    if isempty(x), s = strings(0,1); return; end
    s = string(x);  s = s(:);
    if isscalar(s) && contains(s, ","), s = strtrim(split(s, ",")); end
    s = s(strlength(s) > 0);
end

function out = tern(c, a, b)
    if c, out = a; else, out = b; end
end
