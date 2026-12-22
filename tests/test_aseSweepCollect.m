function tests = test_aseSweepCollect
% Comparison sets of aseSweepCollect (docs/calibration-metrics.md) on a synthetic sweep.
% One echo, 2 repetitions of dTE 0..4 ms (10 frames, all in the long regime). Frames 3 and 4 are
% "bad": the test metric (scored as residualLong) is 1 + the mean badness of the frames scored, the
% same for every run, so any difference between conditions comes only from which frames are scored.
%   ref   uses every frame (the reference)
%   exA   excludes frames 3, 4 (the bad ones)
%   exB   excludes frames 8, 9 (clean ones)
% Subject s1 has all three runs; s2 has only exA (no reference run).
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'matlab'),'IncludingSubfolders',true));
    f = tc.applyFixture(matlab.unittest.fixtures.TemporaryFolderFixture);
    all = f.Folder;
    sweep = fullfile(all, 'sweeps', 't');
    mkdir(fullfile(sweep, 'units'));
    conds = {'ref', 'exA', 'exB'};
    excl = {[], [3 4], [8 9]};
    writeText(fullfile(sweep, 'plan.tsv'), sprintf('condition\ttag\tnSubjects\tfitOverrides\n%s', ...
        sprintf('%s\tsw-t-%s\t1\t{}\n', string([conds; conds]))));
    writeText(fullfile(sweep, 'spec.json'), '{"name": "t", "reference": "ref"}');
    for k = 1:3, writeText(fullfile(sweep, 'units', [conds{k} '.subjects']), sprintf('sub-s1_ses-1\nsub-s2_ses-1\n')); end
    dte = [0:4 0:4];
    for s = {'sub-s1_ses-1', 'sub-s2_ses-1'}
        sd = fullfile(aseSessionRoot(all, s{1}), 'ase');  mkdir(sd);
        hdr = struct('MagneticFieldStrength', 3, 'ImagingFrequency', 123.1, 'nEchos', 1, ...
            'echos', {{struct('echo', 1, 'EchoTime_ms', 60, 'nFrames', 10, 'MaxDTE_ms', 4, 'StepDTE_ms', 1, ...
            'dTE_ms', dte, 'ZMoment', zeros(1,10), 'SliceThickness_mm', 4.8)}});
        writeText(fullfile(sd, 'ase_hdr.json'), jsonencode(hdr));
        mkdir(fullfile(sd, 'preproc'));                               % the settings' brainMaskName
        niftiwrite(single(ones(2,2,2)), fullfile(sd, 'preproc', 'ase_brain_mask.nii'), 'Compressed', true);
        img = fullfile(sd, 'ase_e1.nii');
        niftiwrite(single(100 * ones(2,2,2,10)), img);
        for k = 1:3
            if strcmp(s{1}, 'sub-s2_ses-1') && k ~= 2, continue, end       % s2: exA only
            rd = fullfile(sd, 'fits', ['20261203_000000_sw-t-' conds{k}]);  mkdir(rd);
            use = ones(10,1);  use(excl{k}) = 0;
            fu = fullfile(sd, ['use_' conds{k} '.1D']);
            writeText(fu, sprintf('%d\n', use));
            writeText(fullfile(rd, 'config_resolved.json'), jsonencode(struct('fit', struct(), 'frameUseFile', fu)));
            man = struct('sorted_ASE_Files', {{img}}, 'frameEcho', ones(1,10), 'frameSrc', 1:10, ...
                'averageReps', false, 'usePts_full', true(1,10), 'longInds_good', 1:10, 'shortInds_good', zeros(1,0));
            writeText(fullfile(rd, 'ase_fit_results_manifest.json'), jsonencode(man));
        end
    end
    tc.TestData.sweep = sweep;
end

function T = badnessMetric(run, ctx)
    bad = zeros(10,1);  bad([3 4]) = 1;
    T = sweepRows(run, ctx, 'residualLong', {'brain'}, 1 + mean(bad(ctx.commonLong(:,1))));
end

function M = collect(tc, common)
    out = fullfile(tc.TestData.sweep, ['metrics_' common]);
    M = aseSweepCollect(tc.TestData.sweep, 'common', common, 'outDir', out, 'figure', false, 'verbose', false, ...
        'metrics', {@metricFrameUse, @badnessMetric});
end

function v = pick(M, subj, cond, metric, col)
    r = M(M.subject == subj & M.condition == cond & M.metric == metric, :);
    assert(height(r) == 1, 'expected one row for %s %s %s', subj, cond, metric);
    v = r.(col);
end

function testPairwiseSetsAreTheConditionsOwn(tc)
    M = collect(tc, 'pairwise');
    % each condition is scored on the frames it shares with the reference: its own (ref uses all)
    tc.verifyEqual(pick(M, "sub-s1_ses-1", "ref", "nCommonLong", "value"), 10);
    tc.verifyEqual(pick(M, "sub-s1_ses-1", "exA", "nCommonLong", "value"), 8);
    tc.verifyEqual(pick(M, "sub-s1_ses-1", "exB", "nCommonLong", "value"), 8);   % not narrowed by exA
    % dropping the bad frames is no advantage: the reference is scored on the same frames
    tc.verifyEqual(pick(M, "sub-s1_ses-1", "exA", "residualLong", "value"), 1, 'AbsTol', 1e-12);
    tc.verifyEqual(pick(M, "sub-s1_ses-1", "exA", "residualLong", "paired"), 0, 'AbsTol', 1e-12);
    tc.verifyEqual(pick(M, "sub-s1_ses-1", "exB", "residualLong", "value"), 1.25, 'AbsTol', 1e-12);
    tc.verifyEqual(pick(M, "sub-s1_ses-1", "exB", "residualLong", "paired"), 0, 'AbsTol', 1e-12);
    tc.verifyEqual(pick(M, "sub-s1_ses-1", "ref", "residualLong", "value"), 1.2, 'AbsTol', 1e-12);
    tc.verifyEqual(pick(M, "sub-s1_ses-1", "ref", "residualLong", "paired"), 0, 'AbsTol', 1e-12);
    % no reference run: own frames, no paired change
    tc.verifyEqual(pick(M, "sub-s2_ses-1", "exA", "nCommonLong", "value"), 8);
    tc.verifyTrue(isnan(pick(M, "sub-s2_ses-1", "exA", "residualLong", "paired")));
    tc.verifyEqual(strtrim(fileread(fullfile(tc.TestData.sweep, 'metrics_pairwise', 'common.txt'))), 'pairwise');
end

function testAllUsesOneSetPerSubject(tc)
    M = collect(tc, 'all');
    for c = ["ref", "exA", "exB"]                                      % frames every condition uses
        tc.verifyEqual(pick(M, "sub-s1_ses-1", c, "nCommonLong", "value"), 6);
        tc.verifyEqual(pick(M, "sub-s1_ses-1", c, "residualLong", "value"), 1, 'AbsTol', 1e-12);
        tc.verifyEqual(pick(M, "sub-s1_ses-1", c, "residualLong", "paired"), 0, 'AbsTol', 1e-12);
    end
end

function testSpecChoosesTheMode(tc)
    spec = fullfile(tc.TestData.sweep, 'spec.json');
    old = fileread(spec);
    c = onCleanup(@() writeText(spec, old));
    writeText(spec, '{"name": "t", "reference": "ref", "common": "all"}');
    out = fullfile(tc.TestData.sweep, 'metrics_spec');
    M = aseSweepCollect(tc.TestData.sweep, 'outDir', out, 'figure', false, 'verbose', false, ...
        'metrics', {@metricFrameUse, @badnessMetric});
    tc.verifyEqual(pick(M, "sub-s1_ses-1", "exB", "nCommonLong", "value"), 6);
    tc.verifyError(@() aseSweepCollect(tc.TestData.sweep, 'common', 'some', 'outDir', out, 'figure', false, ...
        'verbose', false), ?MException);
end

function writeText(f, t)
    fid = fopen(f, 'w');  fprintf(fid, '%s', t);  fclose(fid);
end
