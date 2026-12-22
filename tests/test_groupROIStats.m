function tests = test_groupROIStats
% hemoGroupROIStats on a synthetic cohort written to a temporary folder: subject selection from
% the covariate table, fit-run choice by tag, settings check, and the per-ROI linear model.
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'matlab'),'IncludingSubfolders',true));
end

function setup(tc)
    tc.TestData.dir = tempname;  mkdir(tc.TestData.dir);
    tc.addTeardown(@() rmdir(tc.TestData.dir, 's'));
end

%% ---- fixture helpers ----
function writeRun(root, id, runName, oef, nVox, fit)
% one fit run with a 3-ROI table: OEF given, R2P = 10*OEF, vCBV fixed
    d = fullfile(aseSessionRoot(root, id), 'ase', 'fits', runName);  mkdir(d);
    rois = {'Left-Caudate'; 'Right-Caudate'; 'ctx-lh-insula'};
    t = table(oef(:), 10*oef(:), 0.03*ones(3,1), nVox(:), 'VariableNames', {'OEF','R2P','vCBV','nVox'}, 'RowNames', rois);
    writetable(t, fullfile(d, 'ase_fit_results_ROI_Stats.csv'), 'WriteRowNames', true);
    if nargin < 6, fit = struct('StO2_max',0.6,'tCrit_buffer',[3 12],'verbose',true); end
    writelines(jsonencode(struct('fit',fit,'B0',2.89)), fullfile(d, 'config_resolved.json'));
end

function [root, ages] = makeCohort(tc)
    root = tc.TestData.dir;
    ages = [25 35 45 55 65 75 30 60];
    slope = [0.002; -0.001; 0];          % per ROI, OEF per year
    base  = [0.30; 0.35; 0.40];
    rng(3);
    for i = 1:numel(ages)
        id = sprintf('sub-s%02d_ses-1', i);
        oef = base + slope*(ages(i) - 50) + 0.0005*randn(3,1);
        writeRun(root, id, '20260101_120000', oef + 0.5, [100 100 100]);      % older untagged run: must be ignored
        writeRun(root, id, '20260201_120000_calib', oef, [100 100 3]);       % tagged run
    end
    % subject with a tagged run but no row in the table (should be warned about)
    writeRun(root, 'sub-x99_ses-1', '20260201_120000_calib', [0.3 0.3 0.3], [100 100 100]);
    % commented-out subject with a run
    writeRun(root, 'sub-c01_ses-1', '20260201_120000_calib', [0.3 0.3 0.3], [100 100 100]);
    % listed subject with no tagged run
    writeRun(root, 'sub-n01_ses-1', '20260101_120000', [0.3 0.3 0.3], [100 100 100]);
    lines = "#subjinit sex age group";
    grp = ["ctrl","mdt","ctrl","mdt","ctrl","mdt","ctrl","AD"];
    for i = 1:numel(ages)
        lines(end+1) = sprintf('sub-s%02d_ses-1 %d %d %s', i, mod(i,2)+1, ages(i), grp(i)); %#ok<AGROW>
    end
    lines(end+1) = "#sub-c01_ses-1 1 50 ctrl";
    lines(end+1) = "sub-n01_ses-1 1 50 ctrl";
    lines(end+1) = "sub-s09_ses-1 2 NA ctrl";            % no folder and missing age
    writelines(lines, fullfile(root, 'cov_table_ase'));
end

%% ---- tests ----
function testSelectionAndModel(tc)
    [root, ages] = makeCohort(tc);
    out = fullfile(root, 'out');
    res = hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), out, ...
        'select', "group=ctrl,mdt", 'covariates', "age", 'fitTag', "calib", 'minN', 3, 'verbose', false);
    inc = res.subjects.subject(res.subjects.included);
    tc.verifyEqual(sort(inc), "sub-s0" + string(1:7).' + "_ses-1");           % s08 is AD
    tc.verifyFalse(any(res.subjects.subject == "sub-s08_ses-1"));
    r = res.subjects(res.subjects.subject == "sub-n01_ses-1", :);
    tc.verifyFalse(r.included);  tc.verifySubstring(char(r.reason), 'no run tagged');
    r = res.subjects(res.subjects.subject == "sub-s09_ses-1", :);
    tc.verifyFalse(r.included);  tc.verifySubstring(char(r.reason), 'missing covariate');
    tc.verifyEqual(res.unlisted, "sub-x99_ses-1");
    % tagged runs were used (the untagged runs are offset by +0.5)
    tc.verifyTrue(all(endsWith(res.subjects.runDir(res.subjects.included), "_calib")));
    T = res.table;
    tc.verifyEqual(T{'Left-Caudate','OEF_age_beta'},  0.002, 'AbsTol', 2e-4);
    tc.verifyEqual(T{'Right-Caudate','OEF_age_beta'}, -0.001, 'AbsTol', 2e-4);
    tc.verifyLessThan(T{'Left-Caudate','OEF_age_q'}, 1e-3);
    % adjusted mean = value at the cohort's mean age
    a = mean(ages(1:7));
    tc.verifyEqual(T{'Left-Caudate','OEF_adjMean'}, 0.30 + 0.002*(a-50), 'AbsTol', 5e-4);
    tc.verifyEqual(res.centers, a, 'AbsTol', 1e-12);
    tc.verifyEqual(T{'Left-Caudate','R2P_age_beta'}, 0.02, 'AbsTol', 2e-3);
    tc.verifyEqual(T{'Left-Caudate','OEF_n'}, 7);
    tc.verifyTrue(all(isfile(res.files)));
    rep = fileread(res.files(4));
    tc.verifySubstring(rep, 'sub-x99_ses-1');  tc.verifySubstring(rep, 'sub-c01_ses-1');
end

function testMinVoxAndMinN(tc)
    root = makeCohort(tc);
    res = hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'out'), ...
        'select', "group=ctrl,mdt", 'covariates', "age", 'fitTag', "calib", 'minVox', 10, 'minN', 3, 'verbose', false);
    % ctx-lh-insula has nVox = 3 in every tagged run -> no usable values
    tc.verifyEqual(res.table{'ctx-lh-insula','OEF_n'}, 0);
    tc.verifyTrue(isnan(res.table{'ctx-lh-insula','OEF_age_beta'}));
    res2 = hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'out2'), ...
        'select', "group=ctrl,mdt", 'covariates', "age", 'fitTag', "calib", 'minN', 10, 'verbose', false);
    tc.verifyTrue(all(isnan(res2.table.OEF_age_beta)));
    tc.verifyEqual(res2.table{'Left-Caudate','OEF_n'}, 7);
end

function testCategoricalCovariate(tc)
    root = makeCohort(tc);
    res = hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'out'), ...
        'select', ["group=ctrl,mdt","age>=30"], 'covariates', ["age","sex"], 'categorical', "sex", ...
        'fitTag', "calib", 'minN', 3, 'verbose', false);
    tc.verifyEqual(nnz(res.subjects.included), 6);              % s02-s07 (s01 is 25; n01 has no tagged run)
    tc.verifyTrue(ismember('OEF_sex_2_beta', res.table.Properties.VariableNames));
    tc.verifyEqual(res.table{'Left-Caudate','OEF_sex_2_beta'}, 0, 'AbsTol', 3e-3);
end

function testSettingsMismatch(tc)
    root = makeCohort(tc);
    f = struct('StO2_max',0.7,'tCrit_buffer',[3 12],'verbose',false);
    writeRun(root, 'sub-s03_ses-1', '20260301_120000_calib', [0.3 0.35 0.4], [100 100 100], f);
    args = {'select', "group=ctrl,mdt", 'covariates', "age", 'fitTag', "calib", 'minN', 3, 'verbose', false};
    tc.verifyError(@() hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'o1'), args{:}), ?MException);
    try
        hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'o1b'), args{:});
    catch ME
        tc.verifySubstring(ME.message, 'fit.StO2_max differs');
        tc.verifyFalse(contains(ME.message, 'verbose'));         % output-only key is ignored
    end
    res = hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'o2'), args{:}, 'settingsCheck', "warn");
    tc.verifyNotEmpty(res.settingsMsg);
end

function testNoOverwrite(tc)
    root = makeCohort(tc);
    args = {'select', "group=ctrl", 'fitTag', "calib", 'minN', 3, 'verbose', false};
    hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'o'), args{:});
    tc.verifyError(@() hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'o'), args{:}), ?MException);
    res = hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'o'), args{:}, 'overwrite', true);
    tc.verifyFalse(any(contains(res.table.Properties.VariableNames, '_beta')));   % no covariates
end

function testFindFitRun(tc)
    root = tc.TestData.dir;
    f = fullfile(root, 'fits');
    mkdir(fullfile(f, '20260101_120000'));  mkdir(fullfile(f, '20260301_120000'));
    mkdir(fullfile(f, '20260201_120000_a'));  mkdir(fullfile(f, '20260101_090000_a'));
    mkdir(fullfile(f, '20260401_120000_ab'));  mkdir(fullfile(f, 'notes'));
    tc.verifyEqual(findFitRun(f, "a"), string(fullfile(f, '20260201_120000_a')));
    tc.verifyEqual(findFitRun(f, ""), string(fullfile(f, '20260401_120000_ab')));
    [r, info] = findFitRun(f, "zz");
    tc.verifyEqual(r, "");  tc.verifySubstring(char(info.reason), 'no run tagged');
end

function testFilters(tc)
    T = table(["a";"b";"c";"d"], [1;2;NaN;4], ["x";"y";"x";missing], 'VariableNames', {'subject','age','grp'});
    tc.verifyEqual(applyCovFilters(T, "grp=x"), [true;false;true;false]);
    tc.verifyEqual(applyCovFilters(T, "grp!=x"), [false;true;false;false]);
    tc.verifyEqual(applyCovFilters(T, ["age>1","age<=4"]), [false;true;false;true]);
    tc.verifyEqual(applyCovFilters(T, "age=1,4"), [true;false;false;true]);
    tc.verifyError(@() applyCovFilters(T, "grp>1"), ?MException);
    tc.verifyError(@() applyCovFilters(T, "nope=1"), ?MException);
    tc.verifyEqual(bhFDR([0.01 0.04 NaN 0.03]), [0.03 0.04 NaN 0.04], 'AbsTol', 1e-12);
end

function testPlotColumns(tc)
    % colorBy / markerBy columns go to the long table even when not covariates; subsetLine marks its
    % subjects (inSubset); all three are recorded in group_manifest.json; a bad column fails before any work
    root = makeCohort(tc);
    out = fullfile(root, 'out');
    hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), out, 'fitTag','calib', 'select',"group=ctrl,mdt", ...
        'covariates',"age", 'colorBy',"group", 'markerBy',"sex", 'subsetLine',"age<50", 'verbose',false);
    L = readtable(fullfile(out, 'tables', 'group_ROI_long.csv'), 'TextType', 'string');
    tc.verifyTrue(all(ismember(["group","sex","inSubset"], string(L.Properties.VariableNames))));
    r = L(L.roi == "Left-Caudate" & L.stat == "OEF", :);
    tc.verifyEqual(r.inSubset, double(r.age < 50));
    tc.verifyEqual(sort(unique(r.group)), ["ctrl"; "mdt"]);
    m = jsondecode(fileread(fullfile(out, 'group_manifest.json')));
    tc.verifyEqual(string(m.plot.colorBy), "group");
    tc.verifyEqual(string(m.plot.subsetLine), "age<50");
    tc.verifyError(@() hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'out2'), ...
        'fitTag','calib', 'colorBy',"site", 'verbose',false), ?MException);
    tc.verifyFalse(isfolder(fullfile(root, 'out2', 'tables')));
    tc.verifyError(@() hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'out3'), ...
        'fitTag','calib', 'subsetLine',"age<<5", 'verbose',false), ?MException);
end

function writeSource(root, id, rois, vals, nVox)
% a regional-source table (hemoRegionStats.sh layout): ncrc/tables/ncrc_ROI_Stats.csv
    d = fullfile(aseSessionRoot(root, id), 'ncrc', 'tables');  mkdir(d);
    t = table(nVox(:), vals(:), vals(:), 2*vals(:), 2*vals(:), 'VariableNames', {'nVox','RERt','RERt_med','HR','HR_med'}, 'RowNames', rois);
    writetable(t, fullfile(d, 'ncrc_ROI_Stats.csv'), 'WriteRowNames', true);
end

function testRegionalSource(tc)
    [root, ages] = makeCohort(tc);
    rois = {'Left-Caudate'; 'Right-Caudate'; 'ctx-lh-insula'};
    rng(7);
    for i = 1:7                                     % s01..s07 (ctrl/mdt); s07 gets no source table
        id = sprintf('sub-s%02d_ses-1', i);
        fz = 0.08 - 0.0005*(ages(i) - 50) + 0.01*randn(3,1);     % coupling falls with age, plus its own scatter
        oef = 0.30 + 2*(fz - 0.08) + 0.001*(ages(i) - 50);       % OEF: +2 per unit coupling, +0.001 per year
        writeRun(root, id, '20260201_120000_calib', oef, [100 100 100]);
        if i < 7, writeSource(root, id, rois, fz, [500 500 500]); end
    end
    out = fullfile(root, 'out');
    res = hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), out, 'select', "group=ctrl,mdt", ...
        'covariates', "age", 'fitTag', "calib", 'stats', ["OEF","ncrc.RERt"], ...
        'regionalCovariates', "ncrc.RERt", 'minN', 3, 'verbose', false);
    T = res.table;
    % OEF ~ age + ncrc_RERt: both effects recovered; s07 (no table) left out
    tc.verifyEqual(T{'Left-Caudate','OEF_ncrc_RERt_beta'}, 2, 'AbsTol', 1e-6);
    tc.verifyEqual(T{'Left-Caudate','OEF_age_beta'}, 0.001, 'AbsTol', 1e-6);
    tc.verifyEqual(T{'Left-Caudate','OEF_n'}, 6);
    % the source measure as a stat: ncrc_RERt ~ age, without itself as covariate
    tc.verifyTrue(ismember('ncrc_RERt_age_beta', T.Properties.VariableNames));
    tc.verifyFalse(ismember('ncrc_RERt_ncrc_RERt_beta', T.Properties.VariableNames));
    tc.verifyEqual(T{'Left-Caudate','ncrc_RERt_n'}, 6);
    tc.verifyLessThan(T{'Left-Caudate','ncrc_RERt_age_beta'}, 0);
    % long table: the covariate column per row; subjects table and manifest name the source tables
    tc.verifyTrue(ismember('ncrc_RERt', res.long.Properties.VariableNames));
    r = res.long(res.long.subject == "sub-s01_ses-1" & res.long.roi == "Left-Caudate" & res.long.stat == "OEF", :);
    tc.verifyFalse(isnan(r.ncrc_RERt));
    tc.verifyEqual(res.subjects.ncrcTable(res.subjects.subject == "sub-s07_ses-1"), "");
    man = jsondecode(fileread(fullfile(out, 'group_manifest.json')));
    tc.verifyEqual(numel(man.sourceTables), 6);
    tc.verifyEqual(string(man.settings.regionalCovariates), "ncrc.RERt");
    % wide table: a row per subject and ROI; covariates, OEF, the modelled and the unmodelled source measures
    W = readtable(fullfile(out, 'tables', 'group_ROI_wide.csv'), 'TextType', 'string');
    tc.verifyEqual(string(man.tables.wide), string(fullfile(out, 'tables', 'group_ROI_wide.csv')));
    tc.verifyEqual(string(W.Properties.VariableNames(1:2)), ["subject","roi"]);
    tc.verifyTrue(all(ismember(["age","group","OEF","ncrc_RERt","ncrc_HR"], string(W.Properties.VariableNames))));
    tc.verifyFalse(ismember("ncrc_HR_med", string(W.Properties.VariableNames)));     % medians only when asked
    tc.verifyEqual(height(W), 7*3);                                                  % s07 too, without coupling
    w = W(W.subject == "sub-s01_ses-1" & W.roi == "Left-Caudate", :);
    r = res.long(res.long.subject == "sub-s01_ses-1" & res.long.roi == "Left-Caudate" & res.long.stat == "OEF", :);
    tc.verifyEqual(w.OEF, r.value, 'AbsTol', 1e-12);
    tc.verifyEqual(w.ncrc_RERt, r.ncrc_RERt, 'AbsTol', 1e-12);
    tc.verifyEqual(w.ncrc_HR, 2*w.ncrc_RERt, 'AbsTol', 1e-12);
    tc.verifyTrue(all(isnan(W.ncrc_HR(W.subject == "sub-s07_ses-1"))));
    rep = fileread(fullfile(out, 'group_report.txt'));
    tc.verifySubstring(rep, 'ncrc: 6 of 7 included subjects have a table');
    tc.verifySubstring(rep, 'sub-s07_ses-1');
end

function testRegionalCovariateNameChecked(tc)
    root = makeCohort(tc);
    tc.verifyError(@() hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'o'), ...
        'covariates', "age", 'fitTag', "calib", 'regionalCovariates', "RERt", 'verbose', false), ?MException);
end

function writeDerived(file, defs)
% a derived-measures file as hemoDerived.py resolve writes it: {name: {expr, doc, postfix, inputs}}
    writelines(string(jsonencode(defs)), file);
end

function in = dIn(name, kind, source, column)
    in = struct('name', name, 'kind', kind, 'source', source, 'column', column, 'meaning', "m " + name, 'sourceDoc', "");
end

function testDerivedMeasure(tc)
    [root, ages] = makeCohort(tc);
    rois = {'Left-Caudate'; 'Right-Caudate'; 'ctx-lh-insula'};
    for i = 1:7
        id = sprintf('sub-s%02d_ses-1', i);
        oef = 0.30 + 0.001*(ages(i) - 50) + [0; 0.01; 0.02];
        writeRun(root, id, '20260201_120000_calib', oef, [100 100 100]);
        if i < 7                                    % s07: no source table, so no derived value
            cbf = 50 - 0.2*(ages(i) - 50) + [0; 5; 10];
            nf = [400; 400; 20];                    % insula: few voxels with data
            if i == 1, cbf(2) = NaN; end            % s01 Right-Caudate: input missing
            d = fullfile(aseSessionRoot(root, id), 'asl', 'tables');  mkdir(d);
            t = table([500;500;500], cbf, cbf, nf, 'VariableNames', {'nVox','CBF','CBF_med','CBF_nFinite'}, 'RowNames', rois);
            writetable(t, fullfile(d, 'asl_ROI_Stats.csv'), 'WriteRowNames', true);
        end
    end
    % OMI = 2 * fit.OEF * asl.CBF_med - cov.age / 100: postfix 2 $1 * $2 * $3 100 / -
    defs.OMI = struct('expr', "2*fit.OEF*asl.CBF_med - cov.age/100", 'doc', "test index", ...
        'postfix', {{'2','$1','*','$2','*','$3','100','/','-'}}, ...
        'inputs', [dIn("fit.OEF","fit","","OEF"), dIn("asl.CBF_med","source","asl","CBF_med"), dIn("cov.age","cov","","age")]);
    dfile = fullfile(root, 'derived.json');  writeDerived(dfile, defs);
    out = fullfile(root, 'out');
    res = hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), out, 'select', "group=ctrl,mdt", ...
        'covariates', "age", 'fitTag', "calib", 'stats', ["OEF","OMI"], 'derived', dfile, ...
        'minVox', 50, 'minN', 3, 'verbose', false);
    T = res.table;
    % values: s02 Left-Caudate by hand
    r = res.long(res.long.subject == "sub-s02_ses-1" & res.long.roi == "Left-Caudate" & res.long.stat == "OMI", :);
    oef = 0.30 + 0.001*(ages(2) - 50);  cbf = 50 - 0.2*(ages(2) - 50);
    tc.verifyEqual(r.value, 2*oef*cbf - ages(2)/100, 'AbsTol', 1e-9);
    tc.verifyEqual(r.nVox, 100);                    % smallest of fit nVox 100 and CBF_nFinite 400
    % missing input -> missing; no source table -> missing
    r = res.long(res.long.subject == "sub-s01_ses-1" & res.long.roi == "Right-Caudate" & res.long.stat == "OMI", :);
    tc.verifyTrue(isnan(r.value));
    tc.verifyEqual(T{'Left-Caudate','OMI_n'}, 6);   % s07 has no asl table
    tc.verifyEqual(T{'Right-Caudate','OMI_n'}, 5);  % and s01's value is missing
    % minVox applies to the source's count: the insula's CBF_nFinite 20 < 50
    tc.verifyEqual(T{'ctx-lh-insula','OMI_n'}, 0);
    tc.verifyEqual(T{'ctx-lh-insula','OEF_n'}, 7);
    tc.verifyTrue(ismember('OMI_age_beta', T.Properties.VariableNames));
    % wide table, report and manifest
    W = readtable(fullfile(out, 'tables', 'group_ROI_wide.csv'), 'TextType', 'string');
    w = W(W.subject == "sub-s02_ses-1" & W.roi == "Left-Caudate", :);
    tc.verifyEqual(w.OMI, 2*oef*cbf - ages(2)/100, 'AbsTol', 1e-9);
    rep = fileread(fullfile(out, 'group_report.txt'));
    tc.verifySubstring(rep, 'OMI = 2*fit.OEF*asl.CBF_med - cov.age/100');
    tc.verifySubstring(rep, 'asl: 6 of 7 included subjects have a table');
    man = jsondecode(fileread(fullfile(out, 'group_manifest.json')));
    tc.verifyEqual(string(man.derived.name), "OMI");
    tc.verifyEqual(string({man.derived.inputs.name}), ["fit.OEF","asl.CBF_med","cov.age"]);
    tc.verifyEqual(numel(man.sourceTables), 6);
end

function testDerivedOperators(tc)
    root = makeCohort(tc);
    % -(fit.OEF)^2 / (fit.R2P - fit.R2P): unary minus, power, and x/0 -> missing
    defs.A = struct('expr', "-fit.OEF^2", 'doc', "", 'postfix', {{'$1','2','^','neg'}}, ...
        'inputs', dIn("fit.OEF","fit","","OEF"));
    defs.B = struct('expr', "fit.OEF/(fit.R2P-fit.R2P)", 'doc', "", 'postfix', {{'$1','$2','$2','-','/'}}, ...
        'inputs', [dIn("fit.OEF","fit","","OEF"), dIn("fit.R2P","fit","","R2P")]);
    dfile = fullfile(root, 'derived.json');  writeDerived(dfile, defs);
    res = hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'out'), 'select', "group=ctrl,mdt", ...
        'covariates', "age", 'fitTag', "calib", 'stats', ["OEF","A","B"], 'derived', dfile, 'minN', 3, 'verbose', false);
    L = res.long;
    a = L.value(L.stat == "A");  o = L.value(L.stat == "OEF");
    tc.verifyEqual(a, -o.^2, 'AbsTol', 1e-12);
    tc.verifyTrue(all(isnan(L.value(L.stat == "B"))));
    tc.verifyEqual(res.table{'Left-Caudate','B_n'}, 0);
end

function testDerivedCovariateChecked(tc)
    root = makeCohort(tc);
    defs.C = struct('expr', "fit.OEF*cov.group", 'doc', "", 'postfix', {{'$1','$2','*'}}, ...
        'inputs', [dIn("fit.OEF","fit","","OEF"), dIn("cov.group","cov","","group")]);
    dfile = fullfile(root, 'derived.json');  writeDerived(dfile, defs);
    tc.verifyError(@() hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'o'), ...
        'covariates', "age", 'fitTag', "calib", 'stats', "C", 'derived', dfile, 'verbose', false), ?MException);   % text column
    defs.C.inputs(2) = dIn("cov.weight","cov","","weight");
    writeDerived(dfile, defs);
    tc.verifyError(@() hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'o2'), ...
        'covariates', "age", 'fitTag', "calib", 'stats', "C", 'derived', dfile, 'verbose', false), ?MException);   % no such column
end

function testDerivedNameClash(tc)
    root = makeCohort(tc);
    defs.age = struct('expr', "fit.OEF", 'doc', "", 'postfix', {{'$1'}}, 'inputs', dIn("fit.OEF","fit","","OEF"));
    dfile = fullfile(root, 'derived.json');  writeDerived(dfile, defs);
    tc.verifyError(@() hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), fullfile(root,'o'), ...
        'fitTag', "calib", 'stats', "age", 'derived', dfile, 'verbose', false), ?MException);
end

function testWideTableExtras(tc)
    % group.wideTable (hemoWideTable.py resolve): fit columns renamed, then region flags, at the end; sex relabelled in
    % the wide table only; a fit column no table has is NaN with a note; recorded in the manifest
    root = makeCohort(tc);
    out = fullfile(root, 'out');
    wt = fullfile(root, 'wide.json');
    writelines(['{"columns": [{"name": "totalVox", "source": "", "column": "nVox"}, {"name": "nKept", "source": "", "column": "nVox_kept"}],' ...
        ' "regionFlags": [{"name": "aPriori", "patterns": ["*-Caudate"], "file": ""},' ...
        ' {"name": "none", "patterns": ["Pons"], "file": ""}],' ...
        ' "recode": [{"column": "sex", "pairs": [{"from": "1", "to": "M"}, {"from": "2", "to": "F"}]}],' ...
        ' "rename": [{"from": "roi", "to": "region"}, {"from": "noSuch", "to": "x"}]}'], wt);
    hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), out, 'fitTag','calib', 'covariates',["age","sex"], ...
        'categorical',"sex", 'wideTable', wt, 'verbose',false);
    W = readtable(fullfile(out, 'tables', 'group_ROI_wide.csv'), 'TextType', 'string', 'Delimiter', ',');
    vn = string(W.Properties.VariableNames);
    tc.verifyEqual(vn(1:2), ["subject","region"]);                          % renamed, in place
    tc.verifyEqual(vn(end-3:end), ["totalVox","nKept","aPriori","none"]);     % at the end, in the settings' order
    tc.verifyEqual(W.aPriori, double(endsWith(W.region, "-Caudate")));
    tc.verifyEqual(W.none, zeros(height(W),1));
    tc.verifyEqual(W.totalVox(W.region == "ctx-lh-insula"), 3*ones(sum(W.region == "ctx-lh-insula"),1));
    tc.verifyTrue(all(isnan(W.nKept)));
    tc.verifyTrue(all(ismember(W.sex, ["M","F"])));
    S = readtable(fullfile(out, 'tables', 'group_ROI_Stats.csv'), 'ReadRowNames', true);
    tc.verifyTrue(any(startsWith(string(S.Properties.VariableNames), "OEF_sex_2")));     % models keep the coding
    rep = fileread(fullfile(out, 'group_report.txt'));
    tc.verifySubstring(rep, 'no fit table has column nVox_kept');
    tc.verifySubstring(rep, 'no region matches Pons');
    tc.verifySubstring(rep, 'rename: no column noSuch');
    m = jsondecode(fileread(fullfile(out, 'group_manifest.json')));
    tc.verifyEqual(string(m.wideTable.columns(1).name), "totalVox");
end

function testWideTableCodesAndDrop(tc)
    % group.wideTable.labelCode: each region's LUT code right after the region column (NaN, with a note, for a
    % region not in the LUT); dropRegions: rows of matching regions left out (a pattern matching nothing: a note)
    root = makeCohort(tc);
    out = fullfile(root, 'out');
    wt = fullfile(root, 'wide.json');
    writelines(['{"columns": [], "regionFlags": [], "recode": [], "rename": [{"from": "roi", "to": "region"}],' ...
        ' "labelCode": [{"name": "code", "luts": ["lut.txt"], "regions": ["Left-Caudate", "Right-Caudate"], "codes": [11, 50]}],' ...
        ' "dropRegions": {"patterns": ["Left-*", "Pons"], "file": ""}}'], wt);
    hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), out, 'fitTag','calib', 'covariates',"age", ...
        'wideTable', wt, 'verbose',false);
    W = readtable(fullfile(out, 'tables', 'group_ROI_wide.csv'), 'TextType', 'string', 'Delimiter', ',');
    vn = string(W.Properties.VariableNames);
    tc.verifyEqual(vn(1:3), ["subject","region","code"]);
    tc.verifyFalse(any(W.region == "Left-Caudate"));
    tc.verifyEqual(unique(W.code(W.region == "Right-Caudate")), 50);
    tc.verifyTrue(all(isnan(W.code(W.region == "ctx-lh-insula"))));
    rep = fileread(fullfile(out, 'group_report.txt'));
    tc.verifySubstring(rep, 'no code in lut.txt for ctx-lh-insula');
    tc.verifySubstring(rep, 'dropRegions: no region matches Pons');
    S = readtable(fullfile(out, 'tables', 'group_ROI_Stats.csv'), 'ReadRowNames', true);
    tc.verifyTrue(ismember('Left-Caudate', S.Properties.RowNames));          % the wide table only
end

function testWideTableOrder(tc)
    % group.wideTable.order: named columns in that order, "*" for the rest in their place; names as renamed;
    % a name matching no column is a note; without "*" the rest go at the end
    root = makeCohort(tc);
    wt = fullfile(root, 'wide.json');
    writelines(['{"columns": [], "regionFlags": [], "recode": [], "rename": [{"from": "roi", "to": "region"}],' ...
        ' "labelCode": [], "dropRegions": {"patterns": [], "file": ""}, "order": ["region", "subject", "nope", "*", "age"]}'], wt);
    out = fullfile(root, 'out');
    hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), out, 'fitTag','calib', 'covariates',"age", ...
        'wideTable', wt, 'verbose',false);
    vn = string(readtable(fullfile(out, 'tables', 'group_ROI_wide.csv')).Properties.VariableNames);
    tc.verifyEqual(vn(1:2), ["region","subject"]);
    tc.verifyEqual(vn(end), "age");
    tc.verifyEqual(sum(vn == "OEF"), 1);
    tc.verifySubstring(fileread(fullfile(out, 'group_report.txt')), 'group.wideTable.order: no column nope');
    writelines(['{"columns": [], "regionFlags": [], "recode": [], "rename": [], "labelCode": [],' ...
        ' "dropRegions": {"patterns": [], "file": ""}, "order": ["OEF"]}'], wt);
    out2 = fullfile(root, 'out2');
    hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), out2, 'fitTag','calib', 'covariates',"age", ...
        'wideTable', wt, 'verbose',false);
    vn2 = string(readtable(fullfile(out2, 'tables', 'group_ROI_wide.csv')).Properties.VariableNames);
    tc.verifyEqual(vn2(1), "OEF");
    tc.verifyEqual(vn2(2:3), ["subject","roi"]);                              % the rest after, in place
    tc.verifyEqual(numel(vn2), numel(vn));
end

function testWideTableSourceColumn(tc)
    % group.wideTable.columns with <source>.<column>: the source's table is read for the wide table even when no
    % stat uses it; its nVox lands at the end; a subject without a table gets NaN
    [root, ages] = makeCohort(tc);
    rois = {'Left-Caudate'; 'Right-Caudate'; 'ctx-lh-insula'};
    for i = 1:7
        id = sprintf('sub-s%02d_ses-1', i);
        writeRun(root, id, '20260201_120000_calib', 0.3 + 0.001*(ages(i) - 50)*[1;1;1], [100 100 100]);
        if i < 7, writeSource(root, id, rois, 0.08*[1;1;1], [500 400 300]); end
    end
    wt = fullfile(root, 'wide.json');
    writelines('{"columns": [{"name": "ncrcVox", "source": "ncrc", "column": "nVox"}], "regionFlags": [], "recode": []}', wt);
    out = fullfile(root, 'out');
    hemoGroupROIStats(root, fullfile(root,'cov_table_ase'), out, 'select', "group=ctrl,mdt", 'covariates', "age", ...
        'fitTag', "calib", 'stats', "OEF", 'wideTable', wt, 'minN', 3, 'verbose', false);
    W = readtable(fullfile(out, 'tables', 'group_ROI_wide.csv'), 'TextType', 'string');
    tc.verifyEqual(string(W.Properties.VariableNames(end)), "ncrcVox");
    tc.verifyEqual(W.ncrcVox(W.subject == "sub-s01_ses-1" & W.roi == "Right-Caudate"), 400);
    tc.verifyTrue(all(isnan(W.ncrcVox(W.subject == "sub-s07_ses-1"))));
end
