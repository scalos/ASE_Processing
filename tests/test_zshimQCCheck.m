function tests = test_zshimQCCheck
% zshimQCCheck lists every weakened z-shim check of a dB-corrected fit, and nothing without dBCorr
% or at the calibrated reference.
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'matlab'),'IncludingSubfolders',true));
end

function q = refOn()
    q = qualityDefaults(struct('enabled', true));
end

function testCleanAtReference(tc)
    tc.verifyEmpty(zshimQCCheck(true, refOn(), 2));
end

function testNoDBCorrNoMessages(tc)
    q = qualityDefaults(struct('enabled', false, 'useZshimEcho', false, 'zshimEcho_maxDiff', 50));
    tc.verifyEmpty(zshimQCCheck(false, q, 1));
end

function testMaskOff(tc)
    m = zshimQCCheck(true, qualityDefaults(), 2);           % defaults: enabled = false
    tc.verifyNumElements(m, 1);
    tc.verifySubstring(m{1}, 'quality.enabled');
end

function testChecksOff(tc)
    q = refOn();  q.useZshimEdge = false;  q.useZshimFrac = false;
    m = zshimQCCheck(true, q, 2);
    tc.verifyNumElements(m, 1);
    tc.verifySubstring(m{1}, 'useZshimEdge');
    tc.verifySubstring(m{1}, 'useZshimFrac');
end

function testSingleEchoInvalidatesEcho(tc)
    m = zshimQCCheck(true, refOn(), 1);
    tc.verifyNumElements(m, 1);
    tc.verifySubstring(m{1}, 'cannot be evaluated');
    q = refOn();  q.useZshimEcho = false;                     % switched off: reported as off, not as invalid
    m = zshimQCCheck(true, q, 1);
    tc.verifyNumElements(m, 1);
    tc.verifySubstring(m{1}, 'switched off');
end

function testLooserThresholds(tc)
    q = refOn();
    q.zshimEcho_maxDiff = 20;  q.zshimFrac_max = 0.5;  q.zshim_Fmin = 0.3;
    q.zshim_GzRange = [-100 100];  q.zshim_Fcut = 0.05;  q.zshim_jointGz = true;
    m = strjoin(zshimQCCheck(true, q, 2), ' | ');
    for s = ["zshimEcho_maxDiff", "zshimFrac_max", "zshim_Fmin", "zshim_GzRange", "zshim_Fcut", "zshim_jointGz"]
        tc.verifySubstring(m, char(s));
    end
end

function testStricterIsFine(tc)
    q = refOn();  q.zshimEcho_maxDiff = 5;  q.zshimFrac_max = 0.2;  q.zshim_Fmin = 0.6;  q.zshim_Fcut = 0.2;
    tc.verifyEmpty(zshimQCCheck(true, q, 2));
end
