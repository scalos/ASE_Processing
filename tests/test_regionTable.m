function tests = test_regionTable
% regionTable: regional values of a volume on its labels' grid (regional sources).
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'matlab'),'IncludingSubfolders',true));
end

function setup(tc)
    tc.TestData.dir = tempname;  mkdir(tc.TestData.dir);
    tc.addTeardown(@() rmdir(tc.TestData.dir, 's'));
end

function f = writeVol(d, name, V, vox)
    if nargin < 4, vox = [1 1 1]; end
    f = fullfile(d, name);
    niftiwrite(V, f(1:end-4), 'Compressed', false);          % name.nii
    info = niftiinfo(f);  info.PixelDimensions = vox;
    info.Transform.T = diag([vox 1]);
    niftiwrite(V, f(1:end-4), info, 'Compressed', false);
end

function testMeansMediansAndMissing(tc)
    d = tc.TestData.dir;
    L = zeros(4,4,4,'int16');  L(1:2,:,:) = 10;  L(3,:,:) = 11;  % 32 and 16 voxels; code 12 absent
    V = zeros(4,4,4);  V(1:2,:,:) = reshape(1:32, 2,4,4);  V(3,:,:) = 7;  V(3,1,1) = NaN;
    lab = writeVol(d, 'labels.nii', L);  vol = writeVol(d, 'm.nii', single(V));
    lut = fullfile(d, 'lut.txt');  writelines(["10	Left-Thalamus"; "11	Left-Caudate"; "12	Left-Putamen"], lut);
    out = fullfile(d, 'tables', 'src_ROI_Stats.csv');
    T = regionTable("RERt", {vol}, {lab}, {lut}, out);
    tc.verifyTrue(isfile(out));
    tc.verifyEqual(T.Properties.RowNames, {'Left-Thalamus';'Left-Caudate';'Left-Putamen'});
    tc.verifyEqual(T.nVox, [32; 16; 0]);
    tc.verifyEqual(T{'Left-Thalamus','RERt'}, mean(1:32), 'AbsTol', 1e-9);
    tc.verifyEqual(T{'Left-Thalamus','RERt_med'}, median(1:32), 'AbsTol', 1e-9);
    tc.verifyEqual(T{'Left-Caudate','RERt'}, 7, 'AbsTol', 1e-9);          % the NaN voxel is skipped
    tc.verifyEqual(T{'Left-Caudate','RERt_nFinite'}, 15);
    tc.verifyTrue(isnan(T{'Left-Putamen','RERt'}));
    R = readtable(out, 'ReadRowNames', true);
    tc.verifyEqual(R{'Left-Thalamus','RERt'}, mean(1:32), 'AbsTol', 1e-9);
end

function testGridMismatchIsAnError(tc)
    d = tc.TestData.dir;
    L = zeros(4,4,4,'int16');  L(1,:,:) = 10;
    lab = writeVol(d, 'labels.nii', L);
    vol = writeVol(d, 'm.nii', single(ones(4,4,4)), [2 2 2]);
    lut = fullfile(d, 'lut.txt');  writelines("10	Left-Thalamus", lut);
    tc.verifyError(@() regionTable("x", {vol}, {lab}, {lut}), ?MException);
end
