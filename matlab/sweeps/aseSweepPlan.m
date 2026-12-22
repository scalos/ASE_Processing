function P = aseSweepPlan(specFile, opts)
% aseSweepPlan  Expand a calibration sweep spec into units for aseSweep.sh
% (docs/calibration-sweep-plan.md).
%
%   P = aseSweepPlan('calibration/sweeps/s1.json', 'allSubjDir', '/path/to/ase')
%
% A unit is one condition fitted for a list of subjects: one aseFit.sh call with the run tag
% sw-<sweep>-<condition>. This function only plans; aseSweep.sh runs the units.
%
% Spec (JSON):
%   name                  sweep name: letters, digits, ".", "_", "-"
%   description           free text (optional)
%   subjects              list of subject IDs (optional; default: first column of dataList)
%   dataList              session list file in allSubjDir (default: paths.dataList of the config; empty: every
%                         session folder), used without subjects
%   expectedSecPerSubject time per subject for the ETA until one is measured (default 60)
%   reference             condition the metrics compare against (aseSweepCollect; default: the first)
%   aseFitArgs            extra aseFit.sh arguments for every unit, e.g. ["--segLUTs", "%ALLSUBJDIR%/x.txt"]
%                         (%ALLSUBJDIR% is replaced by allSubjDir, %REPO% by this repository)
%   baseline              {"fit": {...}}: fit overrides shared by every condition
%   conditions            [{"name": "...", "fit": {...}}, ...]: fit overrides merged onto the baseline
%                         (nested blocks such as "quality" merge key by key)
%   grid                  [{"key": "dBCorr", "values": [false, true]},
%                          {"key": "quality.vcbvZ_max", "values": [3, 5]}]: every combination becomes
%                         a condition named <key>-<value>[_<key>-<value>...] (last part of the key);
%                         with "conditions" as well, the grid is crossed with each of them
%                         (names <condition>_<grid part>), except conditions with "crossGrid": false,
%                         which are kept as they are (e.g. a grid plus a few standalone conditions)
%   analysis              "sensitivity": a sensitivity sweep (aseSweepSensitivity.m collects it: how ROI
%                         values move with the settings, not which condition is better), with
%   axes                  [{"key": "tCrit_buffer[1]", "values": [3,4,5], "name": "short"}, ...]: fit
%                         settings to vary, every combination a condition named <name>-<value>_...
%                         (name: default the key's last part, with the element number). key: a fit
%                         setting (dots for nested ones), or one element of an array setting with [k]
%                         (1-based; the rest of the array from the baseline or the config). Not with
%                         conditions or grid. reference: a condition name; default the combination at
%                         the baseline / config values, if it is in the grid.
%   motion                in baseline and conditions, next to "fit": motion decision settings, with
%                         the config's key names (motionThreshLow, motionJumpRule, motionJumpThresh,
%                         motionJumpTransMM, motionJumpRotRad, motionJumpAction, motionThreshHigh,
%                         motionHighAction, motionRepDropFrac, motionAnchorMaxDTE); grid keys "motion.<key>". Defaults
%                         come from the config's "pipeline" section. If any condition or the baseline
%                         has a motion block, every condition of the sweep is decided again from the
%                         session's anchor registration (aseSweepMotionDecide) and fitted on its own
%                         frame use and image set (aseSweep.sh). A motionAnchorMaxDTE other than the
%                         session's registers that window's anchors again (aseSweep.sh, per subject and
%                         window) and builds its own corrected set (corr-w<window>). motionApplyInterp
%                         (a different resampling of every set) is refused.
%
% Writes, in <allSubjDir>/<sweepRoot>/<name>/:
%   spec.json                 the spec as given (each plan overwrites it)
%   plan.tsv                  condition, tag, number of subjects, fit overrides (compact JSON)
%   units/<cond>.subjects     the unit's subjects, one per line
%   units/<cond>.args         the unit's aseFit.sh arguments, one per line
%   units/<cond>.motion       motion sweeps: the condition's resolved motion settings (key=value)
%   sweep.env                 name, expectedSecPerSubject, units, motion (0/1), analysis, reference
%   axes.tsv                  sensitivity sweeps: condition and its value on each axis
% A condition whose overrides differ from the existing plan.tsv under the same name is an error:
% its existing runs (same tag) would no longer match. Rename the condition, or remove its runs and
% the plan first. Settings that only choose what a fit writes (fitOutputs, overwriteOpts; the older
% writeOpts, writeRawMaps, saveSorted) may change: they leave the runs' values as they are.
%
% opts: allSubjDir (default: spec.allSubjDir, then paths.allSubjDir of the config), config (a merged
% settings file or a study file; default: the default study file, see hemoLoadConfig), sweepRoot
% (default: paths.sweepRoot of the config), only (condition names to keep),
% infoFile (write sweepDir, allSubjDir, name and sweepRel as key=value lines, for aseSweep.sh),
% write (false: plan without writing), repo (the repository that %REPO% and the default config refer
% to; default: the one holding this file, which a compiled build does not know).
    arguments
        specFile (1,:) char
        opts.allSubjDir (1,:) char = ''
        opts.config (1,:) char = ''
        opts.sweepRoot (1,:) char = ''
        opts.only string = strings(0,1)
        opts.infoFile (1,:) char = ''
        opts.write (1,1) logical = true
        opts.repo (1,:) char = ''
    end
    repo = opts.repo;
    if isempty(repo), repo = fileparts(fileparts(fileparts(mfilename('fullpath')))); end   % repo (matlab/<area>/<file>)
    spec = jsondecode(fileread(specFile));
    txtSpec = fileread(specFile);

    % ---------- name and allSubjDir ----------
    assert(isfield(spec, 'name') && isValidName(spec.name), ...
        'Spec %s: "name" must be letters, digits, ".", "_" or "-".', specFile);
    [cfg, cfgFile] = hemoLoadConfig(opts.config);   % merged settings (empty: the default study file)
    root = opts.allSubjDir;
    if isempty(root) && isfield(spec, 'allSubjDir'), root = spec.allSubjDir; end
    if isempty(root), root = cfg.paths.allSubjDir; end
    assert(isfolder(root), 'allSubjDir not found: %s', root);
    if isempty(opts.sweepRoot), opts.sweepRoot = cfg.paths.sweepRoot; end
    sweepDir = fullfile(root, opts.sweepRoot, spec.name);

    % ---------- subjects ----------
    if isfield(spec, 'subjects') && ~isempty(spec.subjects)
        subj = cellstr(string(spec.subjects));
    else
        dl = cfg.paths.dataList;  if isfield(spec, 'dataList'), dl = spec.dataList; end
        if isempty(dl)                                   % every session folder (sub-*/ses-*)
            subj = cellstr(aseSessionRoot(root));
        else
            if ~startsWith(dl, filesep), dl = fullfile(root, dl); end
            L = strtrim(splitlines(fileread(dl)));
            L = L(~startsWith(L, '#') & strlength(L) > 0);
            subj = cellfun(@strtok, L, 'UniformOutput', false);
        end
    end
    subj = subj(:);
    assert(~isempty(subj), 'Spec %s: no subjects.', specFile);

    % ---------- conditions ----------
    base = struct();  baseMot = struct();
    if isfield(spec, 'baseline')
        refusePipeline(spec.baseline);
        base = getBlock(spec.baseline, 'fit');  baseMot = checkMotion(getBlock(spec.baseline, 'motion'));
    end
    conds = struct('name', {}, 'fit', {}, 'motion', {});  alone = false(0,1);
    if isfield(spec, 'conditions')
        C = spec.conditions;  if isstruct(C), C = num2cell(C); end
        for k = 1:numel(C)
            c = C{k};  refusePipeline(c);
            assert(isfield(c, 'name') && isValidName(c.name), 'Condition %d: invalid or missing "name".', k);
            conds(end+1) = struct('name', c.name, 'fit', getBlock(c, 'fit'), ...
                'motion', checkMotion(getBlock(c, 'motion'))); %#ok<AGROW>
            alone(end+1,1) = isfield(c, 'crossGrid') && isequal(c.crossGrid, false); %#ok<AGROW>
        end
    end
    axNames = {};  axVals = zeros(0,0);  analysis = 'compare';  refName = '';
    if isfield(spec, 'analysis'), analysis = char(spec.analysis); end
    assert(any(strcmp(analysis, {'compare','sensitivity'})), 'analysis must be "compare" or "sensitivity" (got %s).', analysis);
    if isfield(spec, 'axes') && ~isempty(spec.axes)
        assert(strcmp(analysis, 'sensitivity'), 'axes need "analysis": "sensitivity".');
        assert(isempty(conds) && ~(isfield(spec, 'grid') && ~isempty(spec.grid)), 'axes cannot be combined with conditions or grid.');
        [conds, axNames, axVals, refName] = axisConditions(spec.axes, base, cfg);
    end
    assert(~strcmp(analysis, 'sensitivity') || ~isempty(axNames), 'A sensitivity sweep needs axes.');
    if isfield(spec, 'reference') && ~isempty(axNames), refName = char(spec.reference); end
    if isfield(spec, 'grid') && ~isempty(spec.grid)
        G = gridConditions(spec.grid);
        keep = conds(alone);  conds = conds(~alone);           % crossGrid false: kept as they are
        if isempty(conds)
            conds = [G, keep];
        else                                               % cross the named conditions with the grid
            X = struct('name', {}, 'fit', {}, 'motion', {});
            for a = 1:numel(conds)
                for b = 1:numel(G)
                    X(end+1) = struct('name', [conds(a).name '_' G(b).name], ...
                        'fit', mergeStruct(conds(a).fit, G(b).fit), ...
                        'motion', mergeStruct(conds(a).motion, G(b).motion)); %#ok<AGROW>
                end
            end
            conds = [X, keep];
        end
    end
    if isempty(conds), conds = struct('name', 'baseline', 'fit', struct(), 'motion', struct()); end
    for k = 1:numel(conds), checkMotion(conds(k).motion); end
    isMotion = ~isempty(fieldnames(baseMot)) || any(arrayfun(@(c) ~isempty(fieldnames(c.motion)), conds));
    motDefault = struct();
    if isMotion
        for key = motionKeys()
            assert(isfield(cfg.ase.preproc, key{1}), 'Config %s has no ase.preproc.%s (needed for motion sweeps).', cfgFile, key{1});
            motDefault.(key{1}) = cfg.ase.preproc.(key{1});
        end
        motDefault.motionApplyInterp = cfg.ase.preproc.motionApplyInterp;
    end
    names = {conds.name};
    [u, ~, j] = unique(names);
    dup = u(accumarray(j(:), 1) > 1);
    assert(isempty(dup), 'Duplicate condition names: %s', strjoin(dup, ', '));
    if ~isempty(opts.only)
        bad = setdiff(cellstr(opts.only), names);
        assert(isempty(bad), 'Unknown condition(s) in only: %s', strjoin(bad, ', '));
        sel = ismember(names, cellstr(opts.only));
        conds = conds(sel);
        if ~isempty(axNames), axVals = axVals(sel, :); end
    end
    if ~isempty(axNames)
        assert(any(strcmp({conds.name}, refName)) || ~isempty(opts.only), ...
            'Sensitivity sweep: no reference condition (%s): set "reference", or include the baseline values in the axes.', refName);
    end

    % ---------- units ----------
    extra = {};
    if isfield(spec, 'aseFitArgs'), extra = cellstr(string(spec.aseFitArgs)); end
    extra = strrep(strrep(extra(:)', '%ALLSUBJDIR%', root), '%REPO%', repo);
    secPer = 60;  if isfield(spec, 'expectedSecPerSubject'), secPer = spec.expectedSecPerSubject; end
    nC = numel(conds);
    U = struct('name', {}, 'tag', {}, 'fit', {}, 'motion', {}, 'overrides', {}, 'args', {});
    for k = 1:nC
        fit = mergeStruct(base, conds(k).fit);
        tag = sprintf('sw-%s-%s', spec.name, conds(k).name);
        args = {'--tag', tag};
        f = sort(fieldnames(fit));
        for i = 1:numel(f)
            args = [args, {'--fit', sprintf('%s=%s', f{i}, jsonencode(fit.(f{i})))}]; %#ok<AGROW>
        end
        mot = struct();  ov = canonicalJson(fit);
        if isMotion                                        % own decision, frame use and image set
            movr = mergeStruct(baseMot, conds(k).motion);
            mot = mergeStruct(motDefault, movr);
            ov = canonicalJson(struct('fit', fit, 'motion', movr));
            sub = ['sweeps/' spec.name '/'];                % the sweep's folder in each session
            args = [args, {'--aseProcName', [sub 'ase_e%ECHO%_proc_' tag '.nii.gz'], ...
                '--frameUseName', [sub 'ase_frame_use_' tag '.1D']}]; %#ok<AGROW>
        end
        U(k) = struct('name', conds(k).name, 'tag', tag, 'fit', fit, 'motion', mot, ...
            'overrides', ov, 'args', {[args, extra]});
    end

    % ---------- tags must be unique across the sweeps of allSubjDir ----------
    % (sweep a / condition b-c and sweep a-b / condition c would both be sw-a-b-c, and each would take
    % the other's runs as its own)
    others = dir(fullfile(root, opts.sweepRoot, '*', 'plan.tsv'));
    for i = 1:numel(others)
        [~, on] = fileparts(others(i).folder);
        if strcmp(on, spec.name), continue, end
        o = readPlan(fullfile(others(i).folder, 'plan.tsv'));
        clash = intersect({U.tag}, o.tag);
        assert(isempty(clash), 'Tag(s) %s already belong to sweep %s; rename the sweep or the condition(s).', ...
            strjoin(clash, ', '), on);
    end
    if isMotion                                        % links would clash with the image-set names
        nm = {U.name};
        bad = nm(ismember(nm, {'corr','raw'}) | startsWith(nm, 'corr-w'));
        assert(isempty(bad), 'Condition name(s) %s are reserved in motion sweeps (image sets: corr, corr-w<window>, raw).', strjoin(bad, ', '));
    end

    % ---------- changed conditions ----------
    planFile = fullfile(sweepDir, 'plan.tsv');
    if isfile(planFile)
        old = readPlan(planFile);
        for k = 1:numel(U)
            i = find(strcmp(old.cond, U(k).name), 1);
            if ~isempty(i) && ~strcmp(fittedPart(old.overrides{i}), fittedPart(U(k).overrides))
                error(['Condition %s changed since the last plan of sweep %s (its runs with tag %s would no ' ...
                    'longer match).\n  before: %s\n  now:    %s\nRename the condition, or remove its runs and ' ...
                    'the plan first.'], U(k).name, spec.name, U(k).tag, old.overrides{i}, U(k).overrides);
            end
        end
    end

    P = struct('name', spec.name, 'sweepDir', sweepDir, 'allSubjDir', root, 'subjects', {subj}, ...
        'units', U, 'expectedSecPerSubject', secPer);
    if ~opts.write, return, end

    % ---------- write ----------
    ud = fullfile(sweepDir, 'units');
    if ~isfolder(ud), mkdir(ud); end
    if ~isfolder(fullfile(sweepDir, 'logs')), mkdir(fullfile(sweepDir, 'logs')); end
    writeText(fullfile(sweepDir, 'spec.json'), txtSpec);
    % plan.tsv keeps conditions of earlier plans (e.g. a run with "only"), updated or added
    rows = {};
    if isfile(planFile)
        old = readPlan(planFile);
        keep = ~ismember(old.cond, {U.name});
        for i = find(keep(:)')
            rows{end+1} = sprintf('%s\t%s\t%d\t%s', old.cond{i}, old.tag{i}, old.nSubj(i), old.overrides{i}); %#ok<AGROW>
        end
    end
    for k = 1:numel(U)
        rows{end+1} = sprintf('%s\t%s\t%d\t%s', U(k).name, U(k).tag, numel(subj), U(k).overrides); %#ok<AGROW>
        writeText(fullfile(ud, [U(k).name '.subjects']), [strjoin(subj', newline) newline]);
        writeText(fullfile(ud, [U(k).name '.args']), [strjoin(U(k).args, newline) newline]);
        if isMotion
            m = U(k).motion;  f = fieldnames(m);
            kvs = cellfun(@(x) sprintf('%s=%s', x, valueText(m.(x))), f, 'UniformOutput', false);
            writeText(fullfile(ud, [U(k).name '.motion']), [strjoin(kvs', newline) newline]);
        end
    end
    writeText(planFile, [strjoin([{'condition	tag	nSubjects	fitOverrides'}, rows], newline) newline]);
    order = {U.name};
    writeText(fullfile(sweepDir, 'sweep.env'), sprintf(['name=%s\nexpectedSecPerSubject=%g\nnUnits=%d\n' ...
        'nSubjects=%d\nunits=%s\nmotion=%d\nanalysis=%s\nreference=%s\n'], spec.name, secPer, numel(U), numel(subj), ...
        strjoin(order, ','), isMotion, analysis, refName));
    if ~isempty(axNames)                                   % the axis values of every condition
        L = [strjoin([{'condition'}, axNames], sprintf('\t')); arrayfun(@(k) ...
            strjoin([{U(k).name}, arrayfun(@(x) sprintf('%.10g', x), axVals(k,:), 'UniformOutput', false)], sprintf('\t')), ...
            (1:numel(U))', 'UniformOutput', false)];
        writeText(fullfile(sweepDir, 'axes.tsv'), [strjoin(L', newline) newline]);
    end
    if ~isempty(opts.infoFile)
        writeText(opts.infoFile, sprintf('sweepDir=%s\nallSubjDir=%s\nname=%s\nsweepRel=%s\n', ...
            sweepDir, root, spec.name, [opts.sweepRoot '/' spec.name]));
    end
    fprintf('Planned sweep %s: %d unit(s) x %d subject(s) in %s\n', spec.name, numel(U), numel(subj), sweepDir);
end

%% ---------- helpers ----------
function tf = isValidName(s)
    tf = (ischar(s) || isStringScalar(s)) && ~isempty(regexp(char(s), '^[A-Za-z0-9._-]+$', 'once'));
end

function b = getBlock(s, f)
    if isfield(s, f) && ~isempty(s.(f)), b = s.(f); else, b = struct(); end
    assert(isstruct(b) && isscalar(b), 'A "%s" block must be a JSON object.', f);
end

function refusePipeline(s)
    assert(~isfield(s, 'pipeline'), 'Use a "motion" block for motion settings (a "pipeline" block is not supported).');
end

function k = motionKeys()
    k = {'motionThreshLow','motionJumpRule','motionJumpThresh','motionJumpTransMM','motionJumpRotRad', ...
         'motionJumpAction','motionThreshHigh','motionHighAction','motionRepDropFrac','motionAnchorMaxDTE'};
end

function m = checkMotion(m)
    f = fieldnames(m);
    bad = setdiff(f, motionKeys());
    assert(isempty(bad), ['Motion setting(s) not allowed in a sweep: %s. Allowed: %s (motionApplyInterp ' ...
        'would need every image set resampled again).'], strjoin(bad, ', '), strjoin(motionKeys(), ', '));
    for i = 1:numel(f)
        v = m.(f{i});
        switch f{i}
            case 'motionJumpRule', ok = any(strcmp(v, {'displacement','parameters'}));
            case {'motionJumpAction','motionHighAction'}, ok = any(strcmp(v, {'correct','exclude'}));
            otherwise, ok = isnumeric(v) && isscalar(v) && v >= 0;
        end
        assert(ok, 'Invalid value for motion setting %s.', f{i});
    end
end

function [C, names, V, ref] = axisConditions(A, base, cfg)
    % every combination of the axes' values; V(k, a) the value of condition k on axis a
    if isstruct(A), A = num2cell(A); end
    nA = numel(A);  names = cell(1, nA);  keys = cell(1, nA);  idx = zeros(1, nA);  vals = cell(1, nA);  dflt = nan(1, nA);
    for a = 1:nA
        e = A{a};
        assert(isfield(e, 'key') && isfield(e, 'values'), 'Axis %d needs "key" and "values".', a);
        % (MATLAB drops a group nested in a non-capturing one: capture "[k]" whole)
        t = regexp(char(e.key), '^([A-Za-z]\w*(?:\.[A-Za-z]\w*)*)(\[\d+\])?$', 'tokens', 'once');
        assert(~isempty(t), 'Axis %d: invalid key %s (a fit setting, or setting[k]).', a, e.key);
        keys{a} = strsplit(t{1}, '.');
        if numel(t) > 1 && ~isempty(t{2}), idx(a) = str2double(t{2}(2:end-1)); end
        v = e.values;  assert(isnumeric(v) && ~isempty(v), 'Axis %d: values must be numbers.', a);
        vals{a} = v(:)';
        nm = keys{a}{end};  if idx(a) > 0, nm = sprintf('%s%d', nm, idx(a)); end
        if isfield(e, 'name') && ~isempty(e.name), nm = char(e.name); end
        assert(isValidName(nm), 'Axis %d: invalid name %s.', a, nm);
        names{a} = nm;
        d = getNested(base, keys{a});
        if isempty(d) && isfield(cfg, 'ase') && isfield(cfg.ase, 'fit'), d = getNested(cfg.ase.fit, keys{a}); end
        if idx(a) > 0
            assert(isnumeric(d) && numel(d) >= idx(a), ['Axis %d (%s): the baseline or config value of %s must be ' ...
                'an array with at least %d elements.'], a, e.key, t{1}, idx(a));
            d = d(idx(a));
        end
        if isnumeric(d) && isscalar(d), dflt(a) = d; end
    end
    assert(numel(unique(names)) == nA, 'Axis names must differ.');
    grids = cell(1, nA);  [grids{:}] = ndgrid(vals{:});
    V = cell2mat(cellfun(@(g) g(:), grids, 'UniformOutput', false));
    C = struct('name', {}, 'fit', {}, 'motion', {});  ref = '';
    for k = 1:size(V, 1)
        f = struct();  parts = cell(1, nA);
        for a = 1:nA
            if idx(a) > 0                                   % one element of an array setting
                arr = getNested(f, keys{a});
                if isempty(arr), arr = getNested(base, keys{a}); end
                if isempty(arr), arr = getNested(cfg.ase.fit, keys{a}); end
                arr = reshape(arr, 1, []);  arr(idx(a)) = V(k, a);
                f = setNested(f, keys{a}, arr);
            else
                f = setNested(f, keys{a}, V(k, a));
            end
            parts{a} = sprintf('%s-%s', names{a}, valueText(V(k, a)));
        end
        C(k) = struct('name', strjoin(parts, '_'), 'fit', f, 'motion', struct());
        if all(abs(V(k, :) - dflt) < 1e-9), ref = C(k).name; end
    end
end

function v = getNested(s, key)
    v = [];
    for i = 1:numel(key)
        if ~isstruct(s) || ~isfield(s, key{i}), v = []; return, end
        s = s.(key{i});
    end
    v = s;
end

function C = gridConditions(G)
    if isstruct(G), G = num2cell(G); end
    C = struct('name', {''}, 'fit', {struct()}, 'motion', {struct()});
    for g = 1:numel(G)
        e = G{g};
        assert(isfield(e, 'key') && isfield(e, 'values'), 'Grid entry %d needs "key" and "values".', g);
        key = strsplit(char(e.key), '.');
        assert(all(cellfun(@isvarname, key)), 'Grid entry %d: invalid key %s.', g, e.key);
        v = e.values;
        if ~iscell(v)
            if size(v, 2) > 1, v = num2cell(v, 2);        % [[3,12],[5,12]]: one array value per row
            else, v = num2cell(v); end
        end
        v = cellfun(@(x) reshape(x, 1, []), v, 'UniformOutput', false);
        isMot = numel(key) == 2 && strcmp(key{1}, 'motion');      % "motion.<key>": motion setting
        N = struct('name', {}, 'fit', {}, 'motion', {});
        for c = 1:numel(C)
            for i = 1:numel(v)
                part = sprintf('%s-%s', key{end}, valueText(v{i}));
                nm = part;  if ~isempty(C(c).name), nm = [C(c).name '_' part]; end
                f = C(c).fit;  m = C(c).motion;
                if isMot, m.(key{2}) = v{i}; else, f = setNested(f, key, v{i}); end
                N(end+1) = struct('name', nm, 'fit', f, 'motion', m); %#ok<AGROW>
            end
        end
        C = N;
    end
end

function t = valueText(v)
    if islogical(v), t = char(string(v));
    elseif isnumeric(v), t = strjoin(arrayfun(@(x) sprintf('%g', x), v(:)', 'UniformOutput', false), '-');
    else, t = char(string(v));
    end
    t = regexprep(t, '[^A-Za-z0-9._-]', '-');
end

function s = setNested(s, key, v)
    if isscalar(key), s.(key{1}) = v; return, end
    sub = struct();  if isfield(s, key{1}), sub = s.(key{1}); end
    s.(key{1}) = setNested(sub, key(2:end), v);
end

function a = mergeStruct(a, b)
    % b's fields onto a; nested structs merge key by key (as aseFit.sh --fit does)
    f = fieldnames(b);
    for i = 1:numel(f)
        if isfield(a, f{i}) && isstruct(a.(f{i})) && isstruct(b.(f{i})) && isscalar(b.(f{i}))
            a.(f{i}) = mergeStruct(a.(f{i}), b.(f{i}));
        else
            a.(f{i}) = b.(f{i});
        end
    end
end

function t = fittedPart(ov)
    % a condition's overrides (compact JSON) without the settings that only choose what a fit writes:
    % changing them leaves its runs' values as they are (the old names: plans made before 2026-12-14)
    if isempty(strtrim(ov)), t = ''; return, end
    s = jsondecode(ov);
    if isstruct(s)
        s = rmfield(s, intersect(fieldnames(s), {'fitOutputs','overwriteOpts','writeOpts','writeRawMaps','saveSorted','verbose'}));
    end
    t = canonicalJson(s);
end

function t = canonicalJson(s)
    % compact JSON with sorted keys at every level, so equal overrides give equal text
    t = jsonencode(sortFields(s));
end

function s = sortFields(s)
    if ~isstruct(s) || ~isscalar(s), return, end
    s = orderfields(s);
    f = fieldnames(s);
    for i = 1:numel(f), s.(f{i}) = sortFields(s.(f{i})); end
end

function T = readPlan(f)
    L = splitlines(fileread(f));  L = L(2:end);  L = L(strlength(L) > 0);
    n = numel(L);  T = struct('cond', {cell(n,1)}, 'tag', {cell(n,1)}, 'nSubj', zeros(n,1), 'overrides', {cell(n,1)});
    for i = 1:n
        p = strsplit(L{i}, sprintf('\t'));
        T.cond{i} = p{1};  T.tag{i} = p{2};  T.nSubj(i) = str2double(p{3});  T.overrides{i} = strjoin(p(4:end), sprintf('\t'));
    end
end

function writeText(f, t)
    fid = fopen(f, 'w');  assert(fid > 0, 'Cannot write %s', f);
    fprintf(fid, '%s', t);  fclose(fid);
end
