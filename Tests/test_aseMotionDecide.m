function tests = test_aseMotionDecide
% Unit tests for aseMotionDecide (motion decision rules) on a synthetic session with known answers.
% Run: results = runtests('Tests')
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'CoreMatFiles')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'Aux_Mat_Functions')));
    tc.applyFixture(matlab.unittest.fixtures.WorkingFolderFixture);
    % 2 reps x 5 sweep frames (dTE 0 4 3 2 1 ms) + 2 z-shim frames; anchors (dTE <= 1): 0 4 5 9
    dte = [0 4 3 2 1 0 4 3 2 1 4 4];
    h = struct('subject','synth','MagneticFieldStrength',3,'ImagingFrequency',123.2,'nEchos',1, ...
        'echos', struct('echo',1,'series','001','EchoTime_ms',60,'nFrames',12,'MaxDTE_ms',4,'StepDTE_ms',1, ...
                        'dTE_ms',dte,'ZMoment',[zeros(1,10) 1 -1]));
    fid = fopen('ase_hdr.json','w'); fprintf(fid,'%s',jsonencode(h)); fclose(fid);
    % 10 x 10 x 5 grid, voxels 2 x 2 x 4 mm, axis-aligned (sform)
    niftiwrite(single(ones(10,10,5)), 'base.nii');
    info = niftiinfo('base.nii');
    info.PixelDimensions = [2 2 4];
    info.TransformName = 'Sform';
    info.Transform = affine3d(diag([2 2 4 1]));
    niftiwrite(single(ones(10,10,5)), 'base.nii', info);
    niftiwrite(single(ones(10,10,5)), 'mask.nii', info);
    % anchors: translations along x (DICOM) of 0, 0.2, 0.2, 3.0 mm -> D = 0, 0.1, 0.1, 1.5 voxels
    tx = [0 0.2 0.2 3.0];
    fid = fopen('amat.1D','w'); fid2 = fopen('apar.1D','w');
    for k = 1:4
        fprintf(fid, '1 0 0 %g 0 1 0 0 0 0 1 0\n', tx(k));
        fprintf(fid2, '%d 0 0 0 0 %g 0 0 0\n', k-1, tx(k));
    end
    fclose(fid); fclose(fid2);
end

function r = decide(varargin)
    r = aseMotionDecide('hdrFile','ase_hdr.json','baseFile','base.nii','maskFile','mask.nii', ...
        'anchorMatFile','amat.1D','anchorParFile','apar.1D','anchorMaxDTE',1,'anchors',[0 4 5 9], varargin{:});
end

function testDisplacementJumpAndInterpolation(tc)
    r = decide('threshLow', 0.05);
    tc.verifyEqual(r.anchors(:)', [0 4 5 9]);
    tc.verifyEqual(r.D(r.anchors+1)', [0 0.1 0.1 1.5], 'AbsTol', 1e-9);
    tc.verifyEqual(r.J', [0 0.1 0 1.4], 'AbsTol', 1e-9);
    tc.verifyEqual(r.D(7:9)', [0.45 0.8 1.15], 'AbsTol', 1e-9);      % frames 6-8, linear between anchors 5 and 9
    tc.verifyEqual(r.D(11:12)', [1.5 1.5], 'AbsTol', 1e-9);          % z-shim holds the last anchor
    tc.verifyEqual(r.metric, 1.5, 'AbsTol', 1e-9);  tc.verifyEqual(r.worstFrame, 9);
end

function testNoCorrectionBelowLow(tc)
    r = decide('threshLow', 2);
    tc.verifyEqual(r.decision, 'none');  tc.verifyEqual(r.applied, 'none');
    tc.verifyTrue(all(r.use));  tc.verifyFalse(any(r.flagJump | r.flagHigh | r.flagRep));
end

function testJumpHighAndRepetitionDrop(tc)
    r = decide('threshLow', 0.05, 'jumpThresh', 0.5, 'threshHigh', 1.0, 'repDropFrac', 0.5);
    tc.verifyEqual(r.decision, 'correct');
    tc.verifyEqual(find(r.flagJump)'-1, [6 7 8]);                    % strictly between anchors 5 and 9
    tc.verifyEqual(find(r.flagHigh)'-1, [8 9 10 11]);
    tc.verifyEqual(r.repDropped, 2);                                 % 4 of 5 rep-2 frames excluded
    tc.verifyEqual(find(r.flagRep)'-1, 5);                           % the one it still had
    tc.verifyEqual(r.excluded(:)', 5:11);
end

function testCorrectActionsKeepFlaggedFrames(tc)
    r = decide('threshLow', 0.05, 'jumpThresh', 0.5, 'jumpAction', 'correct', 'threshHigh', 1.0, 'highAction', 'correct');
    tc.verifyTrue(all(r.use));  tc.verifyEqual(nnz(r.flagJump), 3);  tc.verifyEqual(nnz(r.flagHigh), 4);
end

function testOutputsAndDecisionFile(tc)
    decide('threshLow', 0.05, 'jumpThresh', 0.5, 'threshHigh', 1.0, 'sigA', 'a=1', 'sigB', 'b=2', ...
        'outMat','m.1D','outPar','p.1D','outUse','u.1D','outDecision','d.json');
    u = readmatrix('u.1D','FileType','text');  tc.verifyEqual(u', [1 1 1 1 1 0 0 0 0 0 0 0]);
    m = readmatrix('m.1D','FileType','text','CommentStyle','#');  tc.verifyEqual(size(m), [12 12]);
    tc.verifyEqual(m(8,4), 0.2 + 2/4*2.8, 'AbsTol', 1e-9);             % frame 7 interpolated tx
    J = jsondecode(fileread('d.json'));
    tc.verifyEqual(J.decision, 'correct');  tc.verifyEqual(J.repetitionsDropped, 2);
    tc.verifyEqual(J.sigA, 'a=1');
    txt = fileread('d.json');                                        % one-line strings for bash
    tc.verifyNotEmpty(regexp(txt, '\n\s*"sigB": "b=2",?\n', 'once'));
end
