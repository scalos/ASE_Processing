function tests = test_aseSweepPlan
% Unit tests for aseSweepPlan (sweep spec expansion). Run: results = runtests('Tests')
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'CoreMatFiles')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'Aux_Mat_Functions')));
    tc.applyFixture(matlab.unittest.fixtures.WorkingFolderFixture);
    mkdir('subj');
    fid = fopen(fullfile('subj','datalist_ase'),'w');
    fprintf(fid, '#subj col2\ns1 a\n\ns2 b\n# s3 excluded\n');  fclose(fid);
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
    tc.verifyEqual(P.subjects, {'s1';'s2'});                                            % from datalist_ase
    a = strtrim(splitlines(fileread(fullfile('subj','sweeps','t1','units','a.args'))));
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

function testInvalidSpecs(tc)
    tc.verifyError(@() plan(struct('name','bad name','subjects',{{'x'}})), ?MException);
    tc.verifyError(@() plan(struct('name','t7','subjects',{{'x'}}, 'conditions', ...
        {{struct('name','a','fit',struct()), struct('name','a','fit',struct())}})), ?MException);
    tc.verifyError(@() plan(struct('name','t8','subjects',{{'x'}}, 'conditions', ...
        {{struct('name','m','pipeline',struct('motionThreshLow',0))}})), ?MException);
end
