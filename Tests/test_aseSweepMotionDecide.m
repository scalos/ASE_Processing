function tests = test_aseSweepMotionDecide
% Unit tests for aseSweepMotionDecide: subjects that cannot be decided are reported, not fatal.
% (Decisions themselves: test_aseMotionDecide; end to end: calibration/sweeps/example-motion-testData.json.)
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'CoreMatFiles')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'Aux_Mat_Functions')));
    tc.applyFixture(matlab.unittest.fixtures.WorkingFolderFixture);
    mkdir(fullfile('subj','s1','session_ase'));
    fid = fopen('c.motion','w');
    fprintf(fid, ['motionThreshLow=0\nmotionJumpRule=parameters\nmotionJumpThresh=0.5\nmotionJumpTransMM=2\n' ...
        'motionJumpRotRad=0.04\nmotionJumpAction=exclude\nmotionThreshHigh=3\nmotionHighAction=exclude\n' ...
        'motionRepDropFrac=0.5\nmotionApplyInterp=wsinc5\n']);
    fclose(fid);
end

function testMissingSessionReported(tc)
    T = aseSweepMotionDecide(fullfile(pwd,'subj'), {'s1','s2'}, 'sw-x-c', 'c.motion', 'resultFile', 'r.tsv');
    tc.verifyEqual(T.ok, [false; false]);
    tc.verifyNotEmpty(strfind(T.message(1), 'missing'));
    L = splitlines(strtrim(fileread('r.tsv')));
    tc.verifyEqual(numel(L), 3);
    tc.verifyEqual(numel(strsplit(L{2}, sprintf('\t'))), 11);          % no empty fields
    tc.verifyEmpty(regexp(L{2}, '\t\t', 'once'));
end

function testIncompleteMotionFile(tc)
    fid = fopen('bad.motion','w'); fprintf(fid, 'motionThreshLow=0\n'); fclose(fid);
    tc.verifyError(@() aseSweepMotionDecide(fullfile(pwd,'subj'), {'s1'}, 't', 'bad.motion'), ?MException);
end
