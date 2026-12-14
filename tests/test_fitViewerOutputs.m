function tests = test_fitViewerOutputs
% Unit tests for the fit outputs the FSLeyes viewer reads: aseSorted (int16 / single encoding),
% the ROI membership file, compressed maps, and existingNifti.
% Run: results = runtests('tests/test_fitViewerOutputs.m')
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'matlab'),'IncludingSubfolders',true));
    tc.applyFixture(matlab.unittest.fixtures.WorkingFolderFixture);
    niftiwrite(single(rand(4,4,3,6)), 'template.nii');
    tc.TestData.hdr = niftiinfo('template.nii');
end

function testInt16RoundTrip(tc)
    d = 100 + 900*rand(4,4,3,6);
    d(1,1,1,2) = NaN;                           % z-shim exclusion
    mask = true(4,4,3);  mask(4,4,:) = false;
    [p, enc] = writeAseSorted(tc.TestData.hdr, d, fullfile(pwd,'r_aseSorted'), 'mask', mask);
    tc.verifyEqual(p, fullfile(pwd,'r_aseSorted.nii.gz'));
    tc.verifyEqual(enc.encoding, 'int16');
    info = niftiinfo(p);
    tc.verifyEqual(info.Datatype, 'int16');
    tc.verifyEqual(info.MultiplicativeScaling, enc.slope, 'RelTol', 1e-6);
    q = double(niftiread(p));                    % raw integers
    tc.verifyEqual(q(1,1,1,2), 0);
    tc.verifyTrue(all(q(4,4,1,:) == 0, 'all'));
    k = q > 0;
    tc.verifyLessThan(max(abs(q(k)*enc.slope - d(k)) ./ d(k)), 1e-3);
end

function testSingleEncoding(tc)
    d = 100 + rand(4,4,3,6);  d(2,2,2,2) = NaN;
    p = writeAseSorted(tc.TestData.hdr, d, 's_aseSorted', 'encoding', 'single');
    v = niftiread(p);
    tc.verifyClass(v, 'single');
    tc.verifyTrue(isnan(v(2,2,2,2)));
    tc.verifyEqual(double(v(1,1,1,1)), d(1,1,1,1), 'RelTol', 1e-6);
end

function testMembershipFile(tc)
    Mf = sparse([1 1 2], [3 5 5], [1 0.5 0.25], 2, 48);
    Mw = Mf;  Mw(1,5) = 0;                       % voxel 5 excluded from region 1's fit
    p = writeRoiMembership(Mf, Mw, fullfile(pwd,'m_roiMembership.csv'));
    tc.verifyEqual(p, fullfile(pwd,'m_roiMembership.csv.gz'));
    tc.verifyFalse(isfile(fullfile(pwd,'m_roiMembership.csv')));
    gunzip(p);
    T = readtable(fullfile(pwd,'m_roiMembership.csv'));
    T = sortrows(T, {'region','voxel'});
    tc.verifyEqual(T.region', [1 1 2]);
    tc.verifyEqual(T.voxel',  [3 5 5]);
    tc.verifyEqual(T.frac',   [1 0.5 0.25]);
    tc.verifyEqual(T.weight', [1 0 0.25]);
end

function testCompressedMap(tc)
    p = writeMap(tc.TestData.hdr, rand(4,4,3), fullfile(pwd,'c_OEF'), 'compressed', true, 'verbose', false);
    tc.verifyEqual(p, fullfile(pwd,'c_OEF.nii.gz'));
    tc.verifyTrue(isfile(p));
    tc.verifyEqual(existingNifti(fullfile(pwd,'c_OEF.nii')), p);   % old name finds the new file
    p2 = writeMap(tc.TestData.hdr, rand(4,4,3), fullfile(pwd,'c_OEF'), 'verbose', false);
    tc.verifyEqual(p2, fullfile(pwd,'c_OEF.nii'));
    tc.verifyEqual(existingNifti(fullfile(pwd,'c_OEF')), fullfile(pwd,'c_OEF.nii.gz'));
    tc.verifyEqual(existingNifti(fullfile(pwd,'none')), '');
end
