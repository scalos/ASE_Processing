function tests = test_motionCohortReport
% Smoke test for motionCohortReport: reads decision files, sorts, lists missing subjects, writes
% the figure and the table. Run: results = runtests('Tests')
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'CoreMatFiles')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'Aux_Mat_Functions')));
    tc.applyFixture(matlab.unittest.fixtures.WorkingFolderFixture);
    st = struct('anchorMaxDTE_ms', 8, 'threshLow', 0.3, 'jumpThresh', 0.5, 'jumpAction', 'exclude', ...
        'threshHigh', 1, 'highAction', 'exclude', 'repDropFrac', 0.5, 'applyInterp', 'wsinc5', 'volregOpts', '');
    a = 0:5:85;  nF = 98;  zs = 90:97;
    amp = [0.1 0.6 1.4];  ids = {'s_low','s_mid','s_high'};
    for k = 1:3
        D = amp(k) * (0:nF-1) / (nF-1);  J = [0 diff(D(a+1))];
        dec = 'none';  ex = [];  if D(end) >= 0.3, dec = 'correct'; end
        if k == 3, ex = find(D > 1) - 1; end
        s = struct('decision', dec, 'metric_vox', max(D(a+1)), 'metric_mm', 2*max(D), 'worstFrame', 85, ...
            'anchorFrames', a, 'anchorDisplacement_vox', D(a+1), 'anchorJump_vox', J, 'frameDisplacement_vox', D, ...
            'zShimFrames', zs, 'jumpFrames', [], 'highFrames', ex, 'repetitionsDropped', [], 'excludedFrames', ex, ...
            'nExcluded', numel(ex), 'nFrames', nF, 'brainMask', 'ase_brain_mask.nii.gz', 'settings', st);
        d = fullfile(ids{k}, 'session_ase');  mkdir(d);
        fid = fopen(fullfile(d, 'ase_motion_decision.json'), 'w');  fprintf(fid, '%s', jsonencode(s));  fclose(fid);
    end
    fid = fopen('datalist_ase', 'w');  fprintf(fid, '#header\ns_low x\ns_high x\ns_missing x\ns_mid x\n');  fclose(fid);
end

function testTableFigureAndMissing(tc)
    T = motionCohortReport(pwd);
    tc.verifyEqual(cellstr(T.subject)', {'s_high','s_mid','s_low'});          % sorted by motion
    tc.verifyEqual(cellstr(T.decision)', {'correct','correct','none'});
    tc.verifyGreaterThan(T.nExcluded(1), 0);
    tc.verifyTrue(isfile('motion_cohort.png'));
    tc.verifyTrue(isfile('motion_cohort.csv'));
    C = readtable('motion_cohort.csv', 'TextType', 'string');
    tc.verifyEqual(height(C), 3);                                               % s_missing not in the table
end
