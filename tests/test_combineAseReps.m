function tests = test_combineAseReps
% Unit tests for combineAseReps (repetition averaging with excluded frames).
% Run: results = runtests('tests')
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(fileparts(fileparts(mfilename('fullpath'))),'matlab'),'IncludingSubfolders',true));
    tc.applyFixture(matlab.unittest.fixtures.WorkingFolderFixture);
end

function [files, info, data] = makeData(nEchos)
    nSweep = 5; nReps = 2; nZ = 2; ndTE = nSweep*nReps + nZ;
    info = struct('nEchos', nEchos, 'nReps', nReps, 'nSweep', nSweep, 'nZshimming', nZ, ...
                  'repInds', reshape(1:nSweep*nReps, nSweep, nReps).');
    files = cell(nEchos,1);  data = cell(nEchos,1);
    for e = 1:nEchos
        data{e} = single(reshape(1:3*3*2*ndTE, 3,3,2,ndTE) + 1000*e);
        files{e} = sprintf('e%d.nii', e);
        niftiwrite(data{e}, files{e});
    end
end

function testAllRepsIsPlainMean(tc)
    [files, info, data] = makeData(2);
    [avg, nUsed] = combineAseReps(files, info, 'method', 'avg');
    for e = 1:2
        ref = (data{e}(:,:,:,1:5) + data{e}(:,:,:,6:10)) / 2;
        tc.verifyEqual(avg(:,:,:,5*(e-1) + (1:5)), ref, 'AbsTol', 1e-4);
        tc.verifyEqual(avg(:,:,:,10 + 2*(e-1) + (1:2)), data{e}(:,:,:,11:12));   % z-shim copied
    end
    tc.verifyEqual(nUsed, 2*ones(5,2));
end

function testExcludedFrameUsesOtherRep(tc)
    [files, info, data] = makeData(1);
    mask = true(12,1);  mask(7) = false;                 % rep 2, point 2
    mask([3 8]) = false;                                 % point 3 in both reps
    [avg, nUsed] = combineAseReps(files, info, 'method', 'avg', 'useMask', mask);
    tc.verifyEqual(avg(:,:,:,2), data{1}(:,:,:,2));      % rep 1 only
    tc.verifyTrue(all(isnan(avg(:,:,:,3)), 'all'));      % usable in no rep
    tc.verifyEqual(avg(:,:,:,1), (data{1}(:,:,:,1) + data{1}(:,:,:,6)) / 2, 'AbsTol', 1e-4);
    tc.verifyEqual(nUsed.', [2 1 0 2 2]);
end
