function tests = test_aseSweepPlan
% Unit tests for aseSweepPlan (sweep spec expansion). Run: results = runtests('tests')
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'matlab'),'IncludingSubfolders',true));
    tc.applyFixture(matlab.unittest.fixtures.WorkingFolderFixture);
    for s = {'s1','s2','s3'}, mkdir(fullfile('subj', ['sub-' s{1}], 'ses-1')); end    % session folders
    fid = fopen(fullfile('subj','sessions_sub'),'w');
    fprintf(fid, '#session\nsub-s1_ses-1\n\nsub-s2_ses-1\n# sub-s3_ses-1 left out\n');  fclose(fid);
end

function writeSpec(f, s)
    fid = fopen(f,'w');  fprintf(fid, '%s', jsonencode(s));  fclose(fid);
end

function P = plan(spec, varargin)
    writeSpec('spec.json', spec);
    P = aseSweepPlan('spec.json', 'allSubjDir', fullfile(pwd,'subj'), varargin{:});
end

function testConditionsMergeOntoBaseline(tc)
    s = struct('name','t1', 'baseline', struct('fit', struct('quality', struct('enabled',true,'snr_min',10))), ...
        'conditions', {{struct('name','a','fit',struct('dBCorr',true)), ...
                        struct('name','b','fit',struct('quality',struct('snr_min',5)))}});
    P = plan(s);
    tc.verifyEqual({P.units.name}, {'a','b'});
    tc.verifyEqual(P.units(1).tag, 'sw-t1-a');
    tc.verifyEqual(P.units(2).overrides, '{"quality":{"enabled":true,"snr_min":5}}');   % merged key by key
    tc.verifyEqual(P.subjects, {'sub-s1_ses-1';'sub-s2_ses-1';'sub-s3_ses-1'});        % every session folder
    a = strtrim(splitlines(fileread(fullfile('subj','sweeps','t1','units','a.args'))));
    s.name = 't1b';  s.dataList = 'sessions_sub';                                       % a subset list
    tc.verifyEqual(plan(s).subjects, {'sub-s1_ses-1';'sub-s2_ses-1'});
    tc.verifyEqual(a(1:6)', {'--tag','sw-t1-a','--fit','dBCorr=true','--fit','quality={"enabled":true,"snr_min":10}'});
end

function testGridAndCrossing(tc)
    s = struct('name','t2', 'subjects', {{'x'}}, 'grid', {{ ...
        struct('key','dBCorr','values',[false true]), ...
        struct('key','quality.vcbvZ_max','values',[3 5])}});
    P = plan(s);
    tc.verifyEqual({P.units.name}, {'dBCorr-false_vcbvZ_max-3','dBCorr-false_vcbvZ_max-5', ...
                                     'dBCorr-true_vcbvZ_max-3','dBCorr-true_vcbvZ_max-5'});
    tc.verifyEqual(P.units(4).overrides, '{"dBCorr":true,"quality":{"vcbvZ_max":5}}');
    s.name = 't3';  s.grid = s.grid(1);
    s.conditions = {struct('name','c','fit',struct('Hct',0.4))};
    P = plan(s);
    tc.verifyEqual({P.units.name}, {'c_dBCorr-false','c_dBCorr-true'});
    tc.verifyEqual(P.units(2).overrides, '{"Hct":0.4,"dBCorr":true}');
    s.name = 't3b';                                           % a standalone condition next to the grid
    s.conditions{2} = struct('name','alone','crossGrid',false,'fit',struct('Hct',0.5));
    P = plan(s);
    tc.verifyEqual({P.units.name}, {'c_dBCorr-false','c_dBCorr-true','alone'});
    tc.verifyEqual(P.units(3).overrides, '{"Hct":0.5}');
end

function testArrayValuedGrid(tc)
    s = struct('name','t4', 'subjects', {{'x'}}, 'grid', {{struct('key','tCrit_buffer','values',[3 12; 5 12])}});
    P = plan(s);
    tc.verifyEqual({P.units.name}, {'tCrit_buffer-3-12','tCrit_buffer-5-12'});
    tc.verifyEqual(P.units(2).overrides, '{"tCrit_buffer":[5,12]}');
end

function testOnlyAndAllSubjDirToken(tc)
    s = struct('name','t5', 'subjects', {{'x'}}, 'aseFitArgs', {{'--segLUTs','%ALLSUBJDIR%/lut.txt'}}, ...
        'conditions', {{struct('name','a','fit',struct()), struct('name','b','fit',struct('dBCorr',true))}});
    P = plan(s, 'only', "b");
    tc.verifyEqual({P.units.name}, {'b'});
    tc.verifyEqual(P.units(1).args(end), {[fullfile(pwd,'subj') '/lut.txt']});
end

function testChangedConditionRefused(tc)
    s = struct('name','t6', 'subjects', {{'x'}}, 'conditions', {{struct('name','a','fit',struct('dBCorr',true))}});
    plan(s);
    plan(s);                                                     % unchanged: fine
    s.conditions{1}.fit.dBCorr = false;
    tc.verifyError(@() plan(s), ?MException);
    s.conditions{1}.name = 'a2';                                 % renamed: fine, plan keeps both
    plan(s);
    L = splitlines(strtrim(fileread(fullfile('subj','sweeps','t6','plan.tsv'))));
    tc.verifyEqual(numel(L), 3);
end

function testOutputChoiceMayChange(tc)
    % what a fit writes is not a change of the condition (writeRawMaps -> fitOutputs, 2026-12-14)
    c = struct('name','a','fit',struct('dBCorr',true,'writeRawMaps',true));
    s = struct('name','t6b', 'subjects', {{'x'}}, 'conditions', {{c}});
    plan(s);
    s.conditions{1}.fit = struct('dBCorr', true, 'fitOutputs', {{'maps','tables','raw'}});
    plan(s);                                                     % fine
    L = splitlines(strtrim(fileread(fullfile('subj','sweeps','t6b','plan.tsv'))));
    tc.verifyTrue(contains(L{2}, 'fitOutputs') && ~contains(L{2}, 'writeRawMaps'));   % the plan takes the new text
    s.conditions{1}.fit.dBCorr = false;                          % a fitted setting still is
    tc.verifyError(@() plan(s), ?MException);
end

function testTagClashAcrossSweeps(tc)
    plan(struct('name','aa','subjects',{{'x'}},'conditions',{{struct('name','b-c','fit',struct())}}));
    tc.verifyError(@() plan(struct('name','aa-b','subjects',{{'x'}},'conditions',{{struct('name','c','fit',struct())}})), ...
        ?MException);                                          % both sw-aa-b-c
    plan(struct('name','aa-b','subjects',{{'x'}},'conditions',{{struct('name','d','fit',struct())}}));   % fine
end

function testSensitivityAxes(tc)
    % two axes on the elements of an array setting (the rest of it from the config), every combination
    s = struct('name','sens1', 'analysis','sensitivity', 'axes', {{struct('key','tCrit_buffer[1]','values',[3 6],'name','short'), ...
        struct('key','tCrit_buffer[2]','values',[9 12],'name','long')}});
    P = plan(s);
    tc.verifyEqual({P.units.name}, {'short-3_long-9','short-6_long-9','short-3_long-12','short-6_long-12'});
    tc.verifyEqual(P.units(2).overrides, '{"tCrit_buffer":[6,9]}');
    env = fileread(fullfile('subj','sweeps','sens1','sweep.env'));
    tc.verifyNotEmpty(strfind(env, 'analysis=sensitivity'));
    tc.verifyNotEmpty(strfind(env, 'reference=short-3_long-12'));          % the config's [3, 12]
    A = readtable(fullfile('subj','sweeps','sens1','axes.tsv'), 'FileType','text', 'Delimiter','\t', 'TextType','string');
    tc.verifyEqual(A.short', [3 6 3 6]);  tc.verifyEqual(A.long', [9 9 12 12]);
    % one axis on a scalar setting; an explicit reference
    P = plan(struct('name','sens2', 'analysis','sensitivity', 'reference','StO2_max-0.7', ...
        'axes', {{struct('key','StO2_max','values',[0.5 0.7])}}));
    tc.verifyEqual({P.units.name}, {'StO2_max-0.5','StO2_max-0.7'});
    tc.verifyNotEmpty(strfind(fileread(fullfile('subj','sweeps','sens2','sweep.env')), 'reference=StO2_max-0.7'));
    % refused: axes without "analysis", with conditions, a bad key, no reference in the grid
    tc.verifyError(@() plan(struct('name','sens3', 'axes', {{struct('key','StO2_max','values',0.5)}})), ?MException);
    tc.verifyError(@() plan(struct('name','sens4', 'analysis','sensitivity', 'axes', {{struct('key','StO2_max','values',0.5)}}, ...
        'conditions', {{struct('name','a','fit',struct())}})), ?MException);
    tc.verifyError(@() plan(struct('name','sens5', 'analysis','sensitivity', 'axes', {{struct('key','tCrit_buffer[x]','values',3)}})), ?MException);
    tc.verifyError(@() plan(struct('name','sens6', 'analysis','sensitivity', 'axes', {{struct('key','StO2_max','values',[0.5 0.7])}})), ?MException);
end

function testInvalidSpecs(tc)
    tc.verifyError(@() plan(struct('name','bad name','subjects',{{'x'}})), ?MException);
    tc.verifyError(@() plan(struct('name','t7','subjects',{{'x'}}, 'conditions', ...
        {{struct('name','a','fit',struct()), struct('name','a','fit',struct())}})), ?MException);
    tc.verifyError(@() plan(struct('name','t8','subjects',{{'x'}}, 'conditions', ...
        {{struct('name','m','pipeline',struct('motionThreshLow',0))}})), ?MException);
    tc.verifyError(@() plan(struct('name','t9','subjects',{{'x'}}, 'conditions', ...          % every set resampled again
        {{struct('name','m','motion',struct('motionApplyInterp','linear'))}})), ?MException);
    tc.verifyError(@() plan(struct('name','t11','subjects',{{'x'}}, 'conditions', ...         % an image-set name
        {{struct('name','corr-w4','motion',struct('motionAnchorMaxDTE',4))}})), ?MException);
    tc.verifyError(@() plan(struct('name','t10','subjects',{{'x'}}, 'conditions', ...
        {{struct('name','m','motion',struct('motionJumpRule','other'))}})), ?MException);
end

function testMotionConditions(tc)
    % a study file with motion settings (merged with config/schema.json by hemoLoadConfig)
    p = struct('motionThreshLow', 0.3, 'motionJumpRule', 'displacement', ...
        'motionJumpThresh', 0.5, 'motionJumpTransMM', 2, 'motionJumpRotRad', 0.04, 'motionJumpAction', 'exclude', ...
        'motionThreshHigh', 1, 'motionHighAction', 'exclude', 'motionRepDropFrac', 0.5, 'motionApplyInterp', 'wsinc5');
    writeSpec('cfg.json', struct('paths', struct('allSubjDir', fullfile(pwd,'subj')), 'ase', struct('preproc', p)));
    s = struct('name','m1', 'subjects', {{'x'}}, 'baseline', struct('motion', struct('motionThreshHigh', 3)), ...
        'conditions', {{struct('name','none','fit',struct()), ...
                        struct('name','anlab','motion',struct('motionThreshLow',0,'motionJumpRule','parameters'))}}, ...
        'grid', {{struct('key','motion.motionJumpThresh','values',[0.5 1])}});
    P = plan(s, 'config', 'cfg.json');
    tc.verifyEqual({P.units.name}, {'none_motionJumpThresh-0.5','none_motionJumpThresh-1', ...
                                     'anlab_motionJumpThresh-0.5','anlab_motionJumpThresh-1'});
    u = P.units(3);
    tc.verifyEqual(u.motion.motionThreshLow, 0);  tc.verifyEqual(u.motion.motionJumpRule, 'parameters');
    tc.verifyEqual(u.motion.motionThreshHigh, 3);  tc.verifyEqual(u.motion.motionJumpAction, 'exclude');   % default
    tc.verifyEqual(u.overrides, ['{"fit":{},"motion":{"motionJumpRule":"parameters","motionJumpThresh":0.5,' ...
        '"motionThreshHigh":3,"motionThreshLow":0}}']);
    sub = 'sweeps/m1/';                                    % the sweep's folder in each session
    tc.verifyTrue(any(strcmp(u.args, '--aseProcName')) && any(strcmp(u.args, [sub 'ase_e%ECHO%_proc_' u.tag '.nii.gz'])));
    tc.verifyTrue(any(strcmp(u.args, [sub 'ase_frame_use_' u.tag '.1D'])));
    m = fileread(fullfile('subj','sweeps','m1','units','anlab_motionJumpThresh-0.5.motion'));
    tc.verifyNotEmpty(strfind(m, 'motionJumpRule=parameters'));  tc.verifyNotEmpty(strfind(m, 'motionApplyInterp=wsinc5'));
    tc.verifyNotEmpty(strfind(fileread(fullfile('subj','sweeps','m1','sweep.env')), 'motion=1'));
    P = plan(struct('name','f1','subjects',{{'x'}},'conditions',{{struct('name','a','fit',struct('dBCorr',true))}}), ...
        'config', 'cfg.json');                                   % no motion block: plain fit sweep
    tc.verifyFalse(any(strcmp(P.units(1).args, '--aseProcName')));
    % anchor windows (stage 1b): written to the condition's motion settings; the other conditions carry
    % the config's window (the schema default, 8 ms, here)
    P = plan(struct('name','w1','subjects',{{'x'}},'conditions',{{struct('name','correct'), ...
        struct('name','anchor4','motion',struct('motionAnchorMaxDTE',4))}}), 'config', 'cfg.json');
    tc.verifyEqual(P.units(2).motion.motionAnchorMaxDTE, 4);
    tc.verifyNotEmpty(strfind(fileread(fullfile('subj','sweeps','w1','units','anchor4.motion')), 'motionAnchorMaxDTE=4'));
    P = plan(struct('name','w2','subjects',{{'x'}},'conditions',{{struct('name','correct'), ...
        struct('name','anchor13','motion',struct('motionAnchorMaxDTE',13))}}), 'config', 'cfg.json');
    tc.verifyEqual(P.units(1).motion.motionAnchorMaxDTE, 8);
    tc.verifyEqual(P.units(2).overrides, '{"fit":{},"motion":{"motionAnchorMaxDTE":13}}');
end
