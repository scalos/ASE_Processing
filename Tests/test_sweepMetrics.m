function tests = test_sweepMetrics
% Unit tests for the calibration sweep metrics on synthetic data with known answers.
% (Real data: each run's residual on its own frames equals the fitter's RMS_L / RMS_S, checked on
% a local copy of bch046; see docs/calibration-sweep-plan.md, step 3.)
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'CoreMatFiles')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'CoreMatFiles','sweepMetrics')));
    tc.applyFixture(matlab.unittest.fixtures.WorkingFolderFixture);
    % 4 x 4 x 2 grid, every voxel brain; 2 echoes (TE 60 / 90 ms), 2 repetitions of dTE 0 10 20 ms
    sz = [4 4 2];  nV = prod(sz);
    info = struct('taus_raw', [0 10 20 0 10 20]', 'TEs', [60; 90], 'repInds', [1 2 3; 4 5 6], ...
        'zShimInds', zeros(0,1), 'nEchos', 2, 'ndTEs', 6, 'sliceThk_m', [0.0048; 0.0048]);
    BL = [7 12 6];  BS = [7.3 -50];                        % [c R2 R2'], [b0 b1]
    niftiwrite(single(repmat(reshape(BL,1,1,1,3), [sz 1])), 'ase_fit_results_CoeffsLong.nii');
    niftiwrite(single(repmat(reshape(BS,1,1,1,2), [sz 1])), 'ase_fit_results_CoeffsShort.nii');
    TE = info.TEs'/1000;
    long = false(6,2);  long(:,2) = true;                  % echo 2: long regime (6 frames)
    short = false(6,2);  short([1 2 4 5],1) = true;        % echo 1 at dTE 0 and 10: short (4 frames)
    a = 0.02;                                              % long-regime noise: +a / -a alternating
    Y = cell(1,2);
    for e = 1:2
        tau = abs(info.taus_raw'/1000 + TE(e) - TE(1));
        Y{e} = zeros(nV, 6);
        for f = 1:6
            if long(f,e), y = BL(1) - BL(2)*TE(e) - BL(3)*tau(f) + a*(-1)^f;
            else,         y = BS(1) + BS(2)*tau(f)^2 - BL(2)*TE(e); end
            Y{e}(:,f) = y;
        end
    end
    Y{1}(:, 4:6) = Y{1}(:, 4:6) + 0.03;                    % repetition 2 of echo 1 offset by 0.03
    run = struct('condition', 'c', 'dir', pwd, 'cfgFit', struct('dBCorr', false), 'use', true(6,1), ...
        'long', long, 'short', short, 'decision', [], 'logS', {Y}, 'aseFiles', {{'e1.nii','e2.nii'}});
    ctx = struct('subject', 's', 'info', info, 'gridSize', sz, 'brainIdx', (1:nV)', ...
        'regions', struct('brain', true(nV,1), 'half', [true(nV/2,1); false(nV/2,1)]), ...
        'commonUse', true(6,1), 'commonLong', long, 'commonShort', short, 'ref', []);
    tc.TestData.run = run;  tc.TestData.ctx = ctx;  tc.TestData.a = a;
end

function testResidualKnownNoise(tc)
    T = metricResidualCommon(tc.TestData.run, tc.TestData.ctx);
    v = @(m, r) T.value(T.metric == m & T.region == r);
    a = tc.TestData.a;  n = 6;  p = 3;
    tc.verifyEqual(v("residualLong","brain"), a*sqrt(n/(n-p)), 'AbsTol', 1e-6);   % fit-size corrected
    tc.verifyEqual(v("residualLong","half"),  a*sqrt(n/(n-p)), 'AbsTol', 1e-6);
    % short: exact model, but repetition 2 of echo 1 carries the +0.03 offset (2 of 4 frames), p = 2
    tc.verifyEqual(v("residualShort","brain"), sqrt(0.03^2/2)*sqrt(4/2), 'AbsTol', 1e-6);
end

function testResidualOnCommonSetOnly(tc)
    run = tc.TestData.run;  ctx = tc.TestData.ctx;
    run.logS{2}(:, 6) = run.logS{2}(:, 6) + 5;            % a frame outside the common set: no effect
    ctx.commonLong(6, 2) = false;
    T = metricResidualCommon(run, ctx);
    tc.verifyEqual(T.value(T.metric == "residualLong" & T.region == "brain"), ...
        tc.TestData.a*sqrt(6/3), 'AbsTol', 1e-6);
end

function [run, ctx, F] = dbCorrCase(tc, Gz)
    % a dBCorr run: its raw images are the model times the z-shim attenuation F of a constant Gz
    % (joint map), with the same +/- a noise as the plain run
    run = tc.TestData.run;  ctx = tc.TestData.ctx;  info = ctx.info;
    d = fullfile(pwd, 'db');  if ~isfolder(d), mkdir(d); end
    niftiwrite(single(Gz*ones(ctx.gridSize)), fullfile(d, 'ase_fit_results_GzJoint.nii'));
    copyfile('ase_fit_results_Coeffs*.nii', d);
    run.dir = d;
    run.cfgFit = struct('dBCorr', true, 'quality', struct('zshim_weightF2', true, 'zshim_Fcut', 0.3));
    TE = info.TEs'/1000;  F = cell(1,2);
    for e = 1:2
        tau = abs(info.taus_raw'/1000 + TE(e) - TE(1));
        F{e} = zshimAttenuation(Gz*ones(1,6), tau, 0.0048);
        run.logS{e} = run.logS{e} + log(F{e});
    end
end

function testDBCorrScoredInRawSpace(tc)
    % model x F, with the same noise: the same residual as the plain run on the frames kept
    % (Gz = 120 uT/m: echo-2 frames at F 0.32, 0.02, 0.17; two of the three dTEs below the cutoff 0.3)
    [run, ctx, F] = dbCorrCase(tc, 120);
    tc.assertTrue(any(F{2} < 0.3) && any(F{2} >= 0.3));
    [~, drop] = zshimLogF(run, ctx);
    ctx.zshimDrop = drop;
    T = metricResidualCommon(run, ctx);
    tc.verifyEqual(T.value(T.metric == "residualLong" & T.region == "brain"), ...
        tc.TestData.a*sqrt(6/3), 'AbsTol', 1e-6);             % +/- a on every kept frame
    tc.verifyEqual(nnz(drop{2}(1,:)), nnz(F{2} < 0.3));
end

function testDropMaskAppliesToEveryCondition(tc)
    % a frame dropped by the dBCorr condition is left out of the plain run's residual too
    [runDB, ctx] = dbCorrCase(tc, 120);
    [~, drop] = zshimLogF(runDB, ctx);
    ctx.zshimDrop = drop;
    run = tc.TestData.run;
    f = find(drop{2}(1,:), 1);
    run.logS{2}(:, f) = run.logS{2}(:, f) + 5;                % huge error on a dropped frame: no effect
    T = metricResidualCommon(run, ctx);
    tc.verifyEqual(T.value(T.metric == "residualLong" & T.region == "brain"), ...
        tc.TestData.a*sqrt(6/3), 'AbsTol', 1e-6);
end

function testZshimInfo(tc)
    % plain run: nothing lost
    T = metricZshimInfo(tc.TestData.run, tc.TestData.ctx);
    v = @(T, m) T.value(T.metric == m & T.region == "brain");
    tc.verifyEqual(v(T, "zshimInfoLong"), 1);  tc.verifyEqual(v(T, "zshimInfoLow"), 0);
    % dBCorr with F^2 weights: I = sum(F^2 over kept frames) / n, per regime (Gz 120: F known)
    [run, ctx, F] = dbCorrCase(tc, 120);
    T = metricZshimInfo(run, ctx);
    fl = F{2}(run.long(:,2)');  fl(fl < 0.3) = 0;               % long regime: echo 2, cutoff 0.3
    tc.verifyEqual(v(T, "zshimInfoLong"), sum(fl.^2) / numel(fl), 'AbsTol', 1e-6);
    fs = F{1}(run.short(:,1)');                                 % short regime: echo 1, small tau
    tc.verifyEqual(v(T, "zshimInfoShort"), sum(fs.^2) / numel(fs), 'AbsTol', 1e-6);
    tc.verifyEqual(v(T, "zshimInfoLow"), double(sum(fl.^2) / numel(fl) < 0.5));
    % frames dropped below F_min instead (no F^2 weights): kept frames unweighted, noise 1/F each
    run.cfgFit.quality = struct('zshim_weightF2', false, 'zshim_Fmin', 0.3);
    T = metricZshimInfo(run, ctx);
    k = F{2}(run.long(:,2)');  k = k(k >= 0.3);
    tc.verifyEqual(v(T, "zshimInfoLong"), numel(k)^2 / sum(1 ./ k.^2) / nnz(run.long(:,2)), 'AbsTol', 1e-6);
end

function testAnchorCoupling(tc)
    % 2 repetitions of dTE 0..9 ms (interleaved order), anchors with dTE <= 6: dS = drift + 0.02 mm/ms x dTE,
    % dP = drift only; the metric recovers the slope, a dTE share near 1 for dS and 0 for dP, and the spread
    d = fullfile(pwd, 'coupling');  mkdir(d);
    dte = [0 9 7 5 3 1 8 6 4 2, 0 9 7 5 3 1 8 6 4 2];
    fr = find(dte <= 6) - 1;                                     % 0-based anchor frames
    t = fr / 20;  dS = 0.3*t + 0.02*dte(fr+1) + 1e-6*sin(1:numel(fr));  dP = 0.1 - 0.2*t.^2;
    P = [(0:numel(fr)-1)', zeros(numel(fr), 3), dS(:), zeros(numel(fr),1), dP(:)];
    writematrix(P, fullfile(d, 'ase_e1_mc_anchor_w6.1D'), 'FileType', 'text', 'Delimiter', ' ');
    dec = struct('anchorFrames', fr(:), 'settings', struct('anchorMaxDTE_ms', 6), 'voxel_mm', [1.72 1.72 4.8]);
    run = struct('condition', 'w6', 'decision', dec, 'decisionFile', fullfile(d, 'dec.json'));
    ctx = struct('subject', 's', 'sessDir', d, 'info', struct('taus_raw', dte(:), 'repInds', [1:10; 11:20]));
    T = metricAnchorCoupling(run, ctx);
    v = @(m) T.value(T.metric == m);
    tc.verifyEqual(v("anchorWindow"), 6);
    tc.verifyEqual(v("couplingSlope_dS"), 0.02, 'AbsTol', 1e-4);
    tc.verifyGreaterThan(v("couplingShare_dS"), 0.99);
    tc.verifyEqual(v("couplingSpread_dS"), 0.12, 'AbsTol', 1e-3);
    tc.verifyEqual(v("couplingSlope_dP"), 0, 'AbsTol', 1e-9);
    tc.verifyEqual(v("couplingSpread_vox"), 0.12 / 4.8, 'AbsTol', 1e-3);    % dS is through-slice
    run.decision = [];                                           % no decision: no rows
    tc.verifyEmpty(metricAnchorCoupling(run, ctx));
end

function testDBCorrWithoutGzFails(tc)
    run = tc.TestData.run;  run.cfgFit.dBCorr = true;
    tc.verifyError(@() metricResidualCommon(run, tc.TestData.ctx), ?MException);
end

function testRepMismatch(tc)
    T = metricRepMismatch(tc.TestData.run, tc.TestData.ctx);
    tc.verifyEqual(T.value(T.metric == "repMismatch_e1" & T.region == "brain"), 0.03/sqrt(2), 'AbsTol', 1e-9);
    % echo 2: the +a / -a pattern has opposite signs in the two repetitions at every dTE (2a apart);
    % leaving a pair out of the common set changes nothing
    ctx = tc.TestData.ctx;  ctx.commonUse([2 5]) = false;
    T = metricRepMismatch(tc.TestData.run, ctx);
    tc.verifyEqual(T.value(T.metric == "repMismatch_e2" & T.region == "brain"), 2*tc.TestData.a/sqrt(2), 'AbsTol', 1e-9);
end

function testFrameUse(tc)
    run = tc.TestData.run;  run.use(3) = false;
    run.decision = struct('applied', 'wsinc5', 'repetitionsDropped', 2);
    T = metricFrameUse(run, tc.TestData.ctx);
    v = @(m) T.value(T.metric == m);
    tc.verifyEqual([v("nExcluded") v("repsDropped") v("corrected") v("nLong") v("nShort")], [1 1 1 6 4]);
end
