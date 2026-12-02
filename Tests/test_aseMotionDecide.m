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

function testBaseFrameRecorded(tc)
    % the base frame is recorded (default 0) and does not change the displacements, which are
    % always relative to the base image the anchors were registered to
    r0 = decide('threshLow', 0.05);
    r5 = decide('threshLow', 0.05, 'baseFrame', 5, 'outDecision', 'd5.json');
    tc.verifyEqual(r0.baseFrame, 0);  tc.verifyEqual(r5.baseFrame, 5);
    tc.verifyEqual(r5.D, r0.D);
    J = jsondecode(fileread('d5.json'));  tc.verifyEqual(J.baseFrame, 5);
end

function testEntryPointWithJsonArguments(tc)
    % asePreProcess.sh calls the decision through aseMatlab with a JSON file: same result as a direct call
    A = struct('hdrFile','ase_hdr.json','baseFile','base.nii','maskFile','mask.nii', ...
        'anchorMatFile','amat.1D','anchorParFile','apar.1D','anchorMaxDTE',1,'anchors',[0 4 5 9], ...
        'threshLow',0.05,'reason','','outR','R.mat','outResult','result.txt');
    fid = fopen('args.json','w');  fprintf(fid, '%s', jsonencode(A));  fclose(fid);
    aseMatlab('motionDecide', 'args.json');
    S = load('R.mat');  r = decide('threshLow', 0.05);
    tc.verifyEqual(S.R.D, r.D);  tc.verifyEqual(S.R.decision, r.decision);
    txt = fileread('result.txt');
    tc.verifyNotEmpty(regexp(txt, ['decision=' r.decision], 'once'));
    tc.verifyError(@() aseMatlab('nope', 'args.json'), ?MException);
end

% ---------- jump rule 'parameters' (An's lab: per-parameter change between anchors) ----------

function r = decideWith(tc, mats, pars, varargin)
    % anchors from the given 12-entry matrix rows and 6 parameters (roll pitch yaw deg, dS dL dP mm)
    mf = fullfile(tc.TestData.dir, 'amat_p.1D');  pf = fullfile(tc.TestData.dir, 'apar_p.1D');
    fid = fopen(mf,'w'); fid2 = fopen(pf,'w');
    for k = 1:size(mats,1)
        fprintf(fid, '%.12g ', mats(k,:)); fprintf(fid, '\n');
        fprintf(fid2, '%d %.12g %.12g %.12g %.12g %.12g %.12g 0 0\n', k-1, pars(k,:));
    end
    fclose(fid); fclose(fid2);
    r = aseMotionDecide('hdrFile','ase_hdr.json','baseFile','base.nii','maskFile','mask.nii', ...
        'anchorMatFile',mf,'anchorParFile',pf,'anchorMaxDTE',1,'anchors',[0 4 5 9], varargin{:});
end

function setup(tc)
    tc.TestData.dir = pwd;
end

function testThroughPlaneShiftOnlyDisplacementRule(tc)
    % 1.5 mm along z (4 mm voxels): 0.375 voxels between anchors 5 and 9, under the 2 mm limit
    I = [1 0 0 0 0 1 0 0 0 0 1 0];  Z = I;  Z(12) = 1.5;
    mats = [I; I; I; Z];  pars = [zeros(3,6); 0 0 0 1.5 0 0];
    rd = decideWith(tc, mats, pars, 'threshLow', 0, 'jumpThresh', 0.3, 'threshHigh', 3);
    tc.verifyEqual(rd.J(4), 0.375, 'AbsTol', 1e-9);
    tc.verifyEqual(find(rd.flagJump)'-1, [6 7 8]);
    rp = decideWith(tc, mats, pars, 'threshLow', 0, 'jumpRule', 'parameters', 'threshHigh', 3);
    tc.verifyEqual(rp.jumpTrans_mm(4), 1.5, 'AbsTol', 1e-9);
    tc.verifyFalse(any(rp.flagJump));  tc.verifyTrue(all(rp.use));
    tc.verifyEqual(rp.decision, 'correct');                       % low 0: every run corrected
end

function testRotationOnlyParametersRule(tc)
    % 0.05 rad about z (yaw): over 0.04 rad; displacement stays under a 1-voxel jump threshold
    th = 0.05;  c = cos(th);  s = sin(th);
    I = [1 0 0 0 0 1 0 0 0 0 1 0];  R = [c -s 0 0 s c 0 0 0 0 1 0];
    mats = [I; I; I; R];  pars = [zeros(3,6); 0 0 th*180/pi 0 0 0];
    rd = decideWith(tc, mats, pars, 'threshLow', 0, 'jumpThresh', 1.0, 'threshHigh', 3);
    tc.verifyLessThan(rd.J(4), 1.0);  tc.verifyFalse(any(rd.flagJump));
    rp = decideWith(tc, mats, pars, 'threshLow', 0, 'jumpRule', 'parameters', 'jumpAction', 'exclude', 'threshHigh', 3, ...
        'repDropFrac', 1);                                         % keep repetition 2 (3 of 5 excluded)
    tc.verifyEqual(rp.jumpRot_rad(4), th, 'AbsTol', 1e-9);
    tc.verifyEqual(rp.jumpScore(4), th/0.04, 'AbsTol', 1e-9);
    tc.verifyEqual(find(rp.flagJump)'-1, [6 7 8]);  tc.verifyEqual(rp.excluded(:)', 6:8);
end

function testParametersRuleInDecisionFile(tc)
    decide('threshLow', 0.05, 'jumpRule', 'parameters', 'jumpTransMM', 2.5, 'outDecision', 'dp.json');
    J = jsondecode(fileread('dp.json'));
    tc.verifyEqual(J.settings.jumpRule, 'parameters');  tc.verifyEqual(J.settings.jumpTransMM, 2.5);
    tc.verifyEqual(J.anchorJumpTrans_mm(:)', [0 0.2 0 2.8], 'AbsTol', 1e-9);   % dL changes (mm)
    tc.verifyEqual(J.jumpAnchors(:)', 9);                          % 2.8 mm > 2.5 between anchors 5 and 9
    tc.verifyEqual(J.jumpFrames(:)', [6 7 8]);
end
