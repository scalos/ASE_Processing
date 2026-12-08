function f = pickSeg(sd, name)
% the segmentation on the ASE grid: the given name, or for "auto" the fsrecon route's
% anat_fs_aparc_aseg_ase, falling back to the afni route's anat_fs_aparc_aseg_al_ase
    if name ~= "auto", f = fullfile(sd, name); return, end
    f = fullfile(sd, "anat_fs_aparc_aseg_ase.nii.gz");
    if ~isfile(f), f = fullfile(sd, "anat_fs_aparc_aseg_al_ase.nii.gz"); end
end
