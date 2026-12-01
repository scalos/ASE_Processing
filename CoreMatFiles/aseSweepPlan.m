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
%   dataList              subject list file in allSubjDir (default datalist_ase), used without subjects
%   expectedSecPerSubject time per subject for the ETA until one is measured (default 60)
%   aseFitArgs            extra aseFit.sh arguments for every unit, e.g. ["--segLUTs", "%ALLSUBJDIR%/x.txt"]
%                         (%ALLSUBJDIR% is replaced by allSubjDir)
%   baseline              {"fit": {...}}: fit overrides shared by every condition
%   conditions            [{"name": "...", "fit": {...}}, ...]: fit overrides merged onto the baseline
%                         (nested blocks such as "quality" merge key by key)
%   grid                  [{"key": "dBCorr", "values": [false, true]},
%                          {"key": "quality.vcbvZ_max", "values": [3, 5]}]: every combination becomes
%                         a condition named <key>-<value>[_<key>-<value>...] (last part of the key);
%                         with "conditions" as well, the grid is crossed with each of them
%                         (names <condition>_<grid part>)
%   A "pipeline" block (motion settings) is reserved for the stage 1 sweep and refused for now.
%
% Writes, in <allSubjDir>/<sweepRoot>/<name>/:
%   spec.json                 the spec as given (each plan overwrites it)
%   plan.tsv                  condition, tag, number of subjects, fit overrides (compact JSON)
%   units/<cond>.subjects     the unit's subjects, one per line
%   units/<cond>.args         the unit's aseFit.sh arguments, one per line
%   sweep.env                 name, expectedSecPerSubject, number of units (for aseSweep.sh)
% A condition whose overrides differ from the existing plan.tsv under the same name is an error:
% its existing runs (same tag) would no longer match. Rename the condition, or remove its runs and
% the plan first.
%
% opts: allSubjDir (default: spec.allSubjDir, then pipeline.allSubjDir of the config), config
% (default BashFiles/ase_config.json), sweepRoot ('sweeps'), only (condition names to keep),
% infoFile (write sweepDir, allSubjDir, name and sweepRel as key=value lines, for aseSweep.sh),
% write (false: plan without writing).
    arguments
        specFile (1,:) char
        opts.allSubjDir (1,:) char = ''
        opts.config (1,:) char = ''
        opts.sweepRoot (1,:) char = 'sweeps'
        opts.only string = strings(0,1)
        opts.infoFile (1,:) char = ''
        opts.write (1,1) logical = true
    end
    repo = fileparts(fileparts(mfilename('fullpath')));
    spec = jsondecode(fileread(specFile));
    txtSpec = fileread(specFile);

    % ---------- name and allSubjDir ----------
    assert(isfield(spec, 'name') && isValidName(spec.name), ...
        'Spec %s: "name" must be letters, digits, ".", "_" or "-".', specFile);
    root = opts.allSubjDir;
    if isempty(root) && isfield(spec, 'allSubjDir'), root = spec.allSubjDir; end
    if isempty(root)
        cfgFile = opts.config;  if isempty(cfgFile), cfgFile = fullfile(repo, 'BashFiles', 'ase_config.json'); end
        cfg = jsondecode(fileread(cfgFile));  root = cfg.pipeline.allSubjDir;
    end
    assert(isfolder(root), 'allSubjDir not found: %s', root);
    sweepDir = fullfile(root, opts.sweepRoot, spec.name);

    % ---------- subjects ----------
    if isfield(spec, 'subjects') && ~isempty(spec.subjects)
        subj = cellstr(string(spec.subjects));
    else
        dl = 'datalist_ase';  if isfield(spec, 'dataList'), dl = spec.dataList; end
        L = strtrim(splitlines(fileread(fullfile(root, dl))));
        L = L(~startsWith(L, '#') & strlength(L) > 0);
        subj = cellfun(@strtok, L, 'UniformOutput', false);
    end
    subj = subj(:);
    assert(~isempty(subj), 'Spec %s: no subjects.', specFile);

    % ---------- conditions ----------
    base = struct();
    if isfield(spec, 'baseline'), base = getBlock(spec.baseline, 'fit'); refusePipeline(spec.baseline); end
    conds = struct('name', {}, 'fit', {});
    if isfield(spec, 'conditions')
        C = spec.conditions;  if isstruct(C), C = num2cell(C); end
        for k = 1:numel(C)
            c = C{k};  refusePipeline(c);
            assert(isfield(c, 'name') && isValidName(c.name), 'Condition %d: invalid or missing "name".', k);
            conds(end+1) = struct('name', c.name, 'fit', getBlock(c, 'fit')); %#ok<AGROW>
        end
    end
    if isfield(spec, 'grid') && ~isempty(spec.grid)
        G = gridConditions(spec.grid);
        if isempty(conds)
            conds = G;
        else                                               % cross the named conditions with the grid
            X = struct('name', {}, 'fit', {});
            for a = 1:numel(conds)
                for b = 1:numel(G)
                    X(end+1) = struct('name', [conds(a).name '_' G(b).name], ...
                        'fit', mergeStruct(conds(a).fit, G(b).fit)); %#ok<AGROW>
                end
            end
            conds = X;
        end
    end
    if isempty(conds), conds = struct('name', 'baseline', 'fit', struct()); end
    names = {conds.name};
    [u, ~, j] = unique(names);
    dup = u(accumarray(j(:), 1) > 1);
    assert(isempty(dup), 'Duplicate condition names: %s', strjoin(dup, ', '));
    if ~isempty(opts.only)
        bad = setdiff(cellstr(opts.only), names);
        assert(isempty(bad), 'Unknown condition(s) in only: %s', strjoin(bad, ', '));
        conds = conds(ismember(names, cellstr(opts.only)));
    end

    % ---------- units ----------
    extra = {};
    if isfield(spec, 'aseFitArgs'), extra = cellstr(string(spec.aseFitArgs)); end
    extra = strrep(extra(:)', '%ALLSUBJDIR%', root);
    secPer = 60;  if isfield(spec, 'expectedSecPerSubject'), secPer = spec.expectedSecPerSubject; end
    nC = numel(conds);
    U = struct('name', {}, 'tag', {}, 'fit', {}, 'overrides', {}, 'args', {});
    for k = 1:nC
        fit = mergeStruct(base, conds(k).fit);
        tag = sprintf('sw-%s-%s', spec.name, conds(k).name);
        args = {'--tag', tag};
        f = sort(fieldnames(fit));
        for i = 1:numel(f)
            args = [args, {'--fit', sprintf('%s=%s', f{i}, jsonencode(fit.(f{i})))}]; %#ok<AGROW>
        end
        U(k) = struct('name', conds(k).name, 'tag', tag, 'fit', fit, ...
            'overrides', canonicalJson(fit), 'args', {[args, extra]});
    end

    % ---------- changed conditions ----------
    planFile = fullfile(sweepDir, 'plan.tsv');
    if isfile(planFile)
        old = readPlan(planFile);
        for k = 1:numel(U)
            i = find(strcmp(old.cond, U(k).name), 1);
            if ~isempty(i) && ~strcmp(old.overrides{i}, U(k).overrides)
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
    end
    writeText(planFile, [strjoin([{'condition	tag	nSubjects	fitOverrides'}, rows], newline) newline]);
    order = {U.name};
    writeText(fullfile(sweepDir, 'sweep.env'), sprintf(['name=%s\nexpectedSecPerSubject=%g\nnUnits=%d\n' ...
        'nSubjects=%d\nunits=%s\n'], spec.name, secPer, numel(U), numel(subj), strjoin(order, ',')));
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
    assert(~isfield(s, 'pipeline'), ['"pipeline" (motion) overrides are not supported yet: they need ' ...
        'the stage 1 preparation step (calibration-sweep-plan.md, implementation step 2).']);
end

function C = gridConditions(G)
    if isstruct(G), G = num2cell(G); end
    C = struct('name', {''}, 'fit', {struct()});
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
        N = struct('name', {}, 'fit', {});
        for c = 1:numel(C)
            for i = 1:numel(v)
                part = sprintf('%s-%s', key{end}, valueText(v{i}));
                nm = part;  if ~isempty(C(c).name), nm = [C(c).name '_' part]; end
                N(end+1) = struct('name', nm, 'fit', setNested(C(c).fit, key, v{i})); %#ok<AGROW>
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
