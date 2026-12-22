function tests = test_aseSweepSensitivity
% aseSweepSensitivity on a synthetic sensitivity sweep with known ROI tables.
% One axis (x = 0.5, 0.6, 0.7; reference 0.6), 3 subjects. Every ROI's OEF = base_s * (1 + k*(x - 0.6)) with
% k = 2 (+20% per 0.1); the voxel median the same * 0.8; R2P constant. Rows: WM, GM, BS and the
% superiorfrontal and lingual parcels (frontal and occipital lobes).
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'matlab'),'IncludingSubfolders',true));
    f = tc.applyFixture(matlab.unittest.fixtures.TemporaryFolderFixture);
    all = f.Folder;  sw = fullfile(all, 'sweeps', 'sx');  mkdir(fullfile(sw, 'units'));
    x = [0.5 0.6 0.7];  conds = arrayfun(@(v) sprintf('StO2_max-%g', v), x, 'UniformOutput', false);
    writeText(fullfile(sw, 'sweep.env'), sprintf('name=sx\nanalysis=sensitivity\nreference=StO2_max-0.6\n'));
    cx = [conds; num2cell(x)];  cc = [conds; conds];
    writeText(fullfile(sw, 'axes.tsv'), sprintf('condition\tStO2_max\n%s', sprintf('%s\t%g\n', cx{:})));
    writeText(fullfile(sw, 'plan.tsv'), sprintf('condition\ttag\tnSubjects\tfitOverrides\n%s', ...
        sprintf('%s\tsw-sx-%s\t3\t{}\n', cc{:})));
    subj = {'sub-s1_ses-1','sub-s2_ses-1','sub-s3_ses-1'};  base = [0.25 0.30 0.35];
    for c = 1:3, writeText(fullfile(sw, 'units', [conds{c} '.subjects']), sprintf('%s\n', subj{:})); end
    rows = {'WM','GM','BS','ctx-lh-superiorfrontal','ctx-rh-superiorfrontal','ctx-lh-lingual','Left-Caudate'};
    nVox = [1000 800 100 50 150 40 30]';
    for s = 1:3
        for c = 1:3
            d = fullfile(aseSessionRoot(all, subj{s}), 'ase', 'fits', ['20261203_000000_sw-sx-' conds{c}]);  mkdir(d);
            writeText(fullfile(d, 'config_resolved.json'), '{}');
            oef = base(s) * (1 + 2*(x(c) - 0.6)) * ones(numel(rows), 1);
            oef(5) = oef(5) * 2;                                   % rh superiorfrontal twice lh: weighted lobe mean
            T = table(oef, 5*ones(numel(rows),1), 0.1*ones(numel(rows),1), 12*ones(numel(rows),1), nVox, ...
                0.8*oef, 5*ones(numel(rows),1), 0.1*ones(numel(rows),1), 12*ones(numel(rows),1), ...
                'VariableNames', {'OEF','R2P','vCBV','R2','nVox','OEF_med','R2P_med','vCBV_med','R2_med'}, 'RowNames', rows);
            writetable(T, fullfile(d, 'ase_fit_results_ROI_Stats.csv'), 'WriteRowNames', true);
        end
    end
    tc.TestData.sweep = sw;  tc.TestData.base = base;
end

function testValuesChangesSlopes(tc)
    S = aseSweepSensitivity(tc.TestData.sweep, 'figure', false, 'verbose', false);
    v = S.values;  sm = S.summary;  sl = S.slopes;
    pick = @(T, varargin) T(all(cell2mat(cellfun(@(kv) T.(kv{1}) == kv{2}, varargin, 'UniformOutput', false)), 2), :);
    % paired change: +20% at 0.7 for every subject, region and both summaries; 0 at the reference
    r = pick(sm, {'condition', "StO2_max-0.7"}, {'region', "WM"}, {'param', "OEF"}, {'summary', "roi"});
    tc.verifyEqual(r.medianRel, 0.2, 'AbsTol', 1e-9);
    tc.verifyEqual(r.medianValue, 0.30 * 1.2, 'AbsTol', 1e-9);
    tc.verifyEqual(r.shiftSD, 0.06 / std(tc.TestData.base), 'AbsTol', 1e-9);   % median diff / SD at the reference
    r = pick(sm, {'condition', "StO2_max-0.6"}, {'region', "GM"}, {'param', "OEF"}, {'summary', "vox"});
    tc.verifyEqual(r.medianRel, 0, 'AbsTol', 1e-12);
    tc.verifyEqual(r.medianValue, 0.8 * 0.30, 'AbsTol', 1e-9);
    r = pick(sm, {'condition', "StO2_max-0.7"}, {'region', "BS"}, {'param', "R2P"}, {'summary', "roi"});
    tc.verifyEqual(r.medianRel, 0, 'AbsTol', 1e-12);                          % unaffected parameter
    % lobes: the nVox-weighted mean of their parcels (frontal: lh 50 x v, rh 150 x 2v)
    f = pick(v, {'subject', "sub-s1_ses-1"}, {'condition', "StO2_max-0.6"}, {'region', "frontal"}, {'param', "OEF"}, {'summary', "roi"});
    tc.verifyEqual(f.value, 0.25 * (50 + 150*2) / 200, 'AbsTol', 1e-9);
    tc.verifyEmpty(pick(v, {'region', "temporal"}));                            % no parcel of it in the table
    % slope at the reference: per unit of StO2_max and in % of the reference value per unit
    r = pick(sl, {'axis', "StO2_max"}, {'region', "WM"}, {'param', "OEF"}, {'summary', "roi"});
    tc.verifyEqual(r.slope, 0.30 * 2, 'AbsTol', 1e-9);
    tc.verifyEqual(r.slopePctOfRef, 200, 'AbsTol', 1e-9);
    tc.verifyTrue(isfile(fullfile(tc.TestData.sweep, 'sensitivity', 'values.csv')));
end

function testFigures(tc)
    aseSweepSensitivity(tc.TestData.sweep, 'verbose', false);
    tc.verifyTrue(isfile(fullfile(tc.TestData.sweep, 'sensitivity', 'sensitivity_main.png')));
    tc.verifyTrue(isfile(fullfile(tc.TestData.sweep, 'sensitivity', 'sensitivity_lobes.png')));
end

function writeText(f, t)
    fid = fopen(f, 'w');  fprintf(fid, '%s', t);  fclose(fid);
end
