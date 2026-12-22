function tests = test_absPath
% absPath: absolute, '.' / '..' / repeated separators removed, text only (no Java, links not resolved)
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    addpath(fullfile(fileparts(mfilename('fullpath')), '..', 'matlab', 'io'));
    tc.TestData.dummy = [];
end

function testAbsoluteNormalized(tc)
    tc.verifyEqual(absPath('/a/b/../c/./d//e'), '/a/c/d/e');
    tc.verifyEqual(absPath('/a/b/'), '/a/b');
    tc.verifyEqual(absPath('/../a'), '/a');
    tc.verifyEqual(absPath('/'), '/');
    tc.verifyEqual(absPath(""), '');
    tc.verifyEqual(absPath(''), '');
end

function testRelativeFromPwd(tc)
    d = tempname; mkdir(d); c = onCleanup(@() rmdir(d, 's'));
    old = cd(d); r = onCleanup(@() cd(old));
    here = pwd;   % as MATLAB spells the folder (macOS: /private/var/... for /var/...)
    tc.verifyEqual(absPath('x/../y.nii.gz'), fullfile(here, 'y.nii.gz'));
    tc.verifyEqual(absPath('.'), here);
end

function testLinkNotResolved(tc)
    if ispc, return, end
    d = tempname; mkdir(d); c = onCleanup(@() rmdir(d, 's'));
    mkdir(fullfile(d, 'real'));
    system(sprintf('ln -s real "%s"', fullfile(d, 'link')));
    tc.verifyEqual(absPath(fullfile(d, 'link', 'f.txt')), fullfile(d, 'link', 'f.txt'));
end
