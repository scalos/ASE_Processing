function occ = asegOccupancy(segFile, aseInfo)
% asegOccupancy  Fraction of each ASE voxel covered by cerebral WM and by cortex, from an
% aparc+aseg segmentation.
%
%   occ = asegOccupancy('<session_ase>/anat_fs_aparc_aseg_ase.nii.gz', niftiinfo('<session_ase>/ase_base.nii.gz'))
%
% The preprocessing segmentations in ASE space (anat_fs_aparc_aseg_ase / _al_ase) are on the 1 mm
% anatomical grid, not on the ASE grid: occupancy is sampled with segToAseMembership, as for ROI
% membership. A segmentation already on the ASE grid gives 0 / 1.
%   occ.wm     : labels 2 / 41 (cerebral white matter)
%   occ.cortex : labels 3 / 42 and 1000-2999 (cerebral cortex, aparc)
%   occ.deepGM : 10 11 12 13 17 18 26 28 / 49 50 51 52 53 54 58 60 (thalamus, caudate, putamen,
%                pallidum, hippocampus, amygdala, accumbens, ventral DC; left / right)
%   occ.gm     : cortex + deep GM
%   occ.bs     : 16 (Brain-Stem)
% Each is an X x Y x Z array on the ASE grid, values in [0, 1]. Codes are listed in
% calibration/luts/README.md as well.
    segInfo = niftiinfo(segFile);
    seg = round(double(niftiread(segInfo)));
    isWM = ismember(seg, [2 41]);
    isCtx = ismember(seg, [3 42]) | (seg >= 1000 & seg < 3000);
    isDeep = ismember(seg, [10 11 12 13 17 18 26 28 49 50 51 52 53 54 58 60]);
    isBS = seg == 16;
    sz = aseInfo.ImageSize(1:3);
    if isequal(size(seg, 1:3), sz)                     % already on the ASE grid
        occ.wm = double(isWM);  occ.cortex = double(isCtx);  occ.deepGM = double(isDeep);
        occ.gm = occ.cortex + occ.deepGM;  occ.bs = double(isBS);
        return
    end
    cls = zeros(size(seg));  cls(isWM) = 1;  cls(isCtx) = 2;  cls(isDeep) = 3;  cls(isBS) = 4;
    LUT = table((1:4).', ["wm"; "cortex"; "deepGM"; "bs"], 'VariableNames', {'code', 'name'});
    M = segToAseMembership(cls, LUT, segInfo, aseInfo, "minFrac", 0);
    O = reshape(full(M).', [sz 4]);
    occ.wm = O(:,:,:,1);  occ.cortex = O(:,:,:,2);  occ.deepGM = O(:,:,:,3);
    occ.gm = occ.cortex + occ.deepGM;  occ.bs = O(:,:,:,4);
end
