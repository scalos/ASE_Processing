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

function testMissingAndNormalized(tc)
    d = tc.TestData.dir;
    % ctx-lh-a: 16 voxels of 10, ctx-rh-b: 16 voxels of 30 with 4 at 0 (no data), Left-Thalamus: 16 of 60
    L = zeros(4,4,4,'int16');  L(1,:,:) = 1001;  L(2,:,:) = 2001;  L(3,:,:) = 10;
    V = zeros(4,4,4);  V(1,:,:) = 10;  V(2,:,:) = 30;  V(2,1,:) = 0;  V(3,:,:) = 60;
    lab = writeVol(d, 'labels.nii', L);  vol = writeVol(d, 'cbf.nii', single(V));
    lut = fullfile(d, 'lut.txt');
    writelines(["1001	ctx-lh-a"; "2001	ctx-rh-b"; "10	Left-Thalamus"], lut);
    nf = fullfile(d, 'maps', 'rCBF.nii.gz');
    rule = struct('name', 'rCBF', 'measure', 'CBF', 'by', 'corticalGM', 'regions', {{'ctx-lh-*'; 'ctx-rh-*'}}, ...
        'op', 'divide', 'stat', 'mean', 'file', nf);
    [T, info] = regionTable("CBF", {vol}, {lab}, {lut}, "", 'missing', 0, 'normalized', rule);
    tc.verifyEqual(T{'ctx-rh-b','CBF'}, 30, 'AbsTol', 1e-9);              % the zeros are no data
    tc.verifyEqual(T{'ctx-rh-b','CBF_nFinite'}, 12);
    c = (16*10 + 12*30) / 28;                                              % pooled voxels, not region means
    tc.verifyEqual(info.center, c, 'AbsTol', 1e-6);
    tc.verifyEqual(info.nVox, 28);
    tc.verifyEqual(info.nRegions, 2);
    tc.verifyEqual(T{'Left-Thalamus','rCBF'}, 60 / c, 'AbsTol', 1e-6);
    tc.verifyEqual(T{'Left-Thalamus','rCBF_med'}, 60 / c, 'AbsTol', 1e-6);
    tc.verifyTrue(isfile(nf));
    W = niftiread(nf);
    tc.verifyClass(W, 'single');
    tc.verifyEqual(double(W(3,1,1)), 60 / c, 'AbsTol', 1e-5);
    tc.verifyTrue(isnan(W(2,1,1)));                                      % no data stays no data
    % median reference, zscore; a reference matching nothing is an error
    V(1,:,:) = reshape(1:16, 1, 4, 4);                                     % a spread in the reference
    vol = writeVol(d, 'cbf2.nii', single(V));
    rule.op = 'zscore';  rule.stat = 'median';
    [T, info] = regionTable("CBF", {vol}, {lab}, {lut}, "", 'missing', 0, 'normalized', rule);
    x = [(1:16)'; repmat(30,12,1)];  m = median(x);  s = 1.4826 * median(abs(x - m));
    tc.verifyEqual(info.center, m);  tc.verifyEqual(info.spread, s, 'AbsTol', 1e-9);
    tc.verifyEqual(T{'Left-Thalamus','rCBF'}, (60 - m) / s, 'AbsTol', 1e-6);
    rule.regions = {'ctx-lh-*'};  rule.op = 'zscore';                       % no spread: an error
    tc.verifyError(@() regionTable("CBF", {writeVol(d, 'flat.nii', single(ones(4,4,4)))}, {lab}, {lut}, "", ...
        'normalized', rule), ?MException);
    rule.regions = {'wm-*'};
    tc.verifyError(@() regionTable("CBF", {vol}, {lab}, {lut}, "", 'normalized', rule), ?MException);
end

function testGridMismatchIsAnError(tc)
    d = tc.TestData.dir;
    L = zeros(4,4,4,'int16');  L(1,:,:) = 10;
    lab = writeVol(d, 'labels.nii', L);
    vol = writeVol(d, 'm.nii', single(ones(4,4,4)), [2 2 2]);
    lut = fullfile(d, 'lut.txt');  writelines("10	Left-Thalamus", lut);
    tc.verifyError(@() regionTable("x", {vol}, {lab}, {lut}), ?MException);
end
