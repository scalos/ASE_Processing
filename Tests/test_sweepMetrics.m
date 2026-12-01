function tests = test_sweepMetrics
% Unit tests for the calibration sweep metrics on synthetic data with known answers.
% (Real data: each run's residual on its own frames equals the fitter's RMS_L / RMS_S, checked on
% testData; see docs/calibration-sweep-plan.md, step 3.)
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
        'zShimInds', zeros(0,1), 'nEchos', 2, 'ndTEs', 6);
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
        'long', long, 'short', short, 'decision', [], 'logS', {Y});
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

function testDBCorrGivesNaN(tc)
    run = tc.TestData.run;  run.cfgFit.dBCorr = true;
    T = metricResidualCommon(run, tc.TestData.ctx);
    tc.verifyTrue(all(isnan(T.value)));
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
