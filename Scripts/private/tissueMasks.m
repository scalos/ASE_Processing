function M = tissueMasks(segFile, aseInfo, csf)
% Tissue masks on the ASE grid from the aparc+aseg labels (high-res grid in ASE space).
    segInfo = niftiinfo(segFile);
    seg = round(double(niftiread(segInfo)));
    wm     = [2 41];
    deepGM = [10 11 12 13 17 18 26 28 49 50 51 52 53 54 58 60];
    csfLab = [4 5 14 15 24 31 43 44 63 72];
    cls = zeros(size(seg));
    cls(ismember(seg, wm)) = 1;
    cls((seg >= 1000 & seg < 3000) | ismember(seg, [3 42])) = 2;
    cls(ismember(seg, deepGM)) = 3;
    cls(seg > 0 & cls == 0 & ~ismember(seg, csfLab)) = 4;     % other brain (cerebellum, stem, ...)
    LUT = table((1:4).', ["WM"; "cortex"; "deepGM"; "otherBrain"], 'VariableNames', {'code', 'name'});
    Mem = segToAseMembership(cls, LUT, segInfo, aseInfo, "minFrac", 0);
    sz = aseInfo.ImageSize(1:3);
    occ = reshape(full(Mem).', [sz 4]);
    pureWM = double(occ(:,:,:,1) >= 0.9);
    eroded = convn(pureWM, ones(3,3,3), 'same') >= 27 - 0.5;
    M.cleanDeepWM = eroded & isfinite(csf) & csf <= 1e-6;
    M.WM     = occ(:,:,:,1) >= 0.5;
    M.cortex = occ(:,:,:,2) >= 0.5;
    M.deepGM = occ(:,:,:,3) >= 0.5;
    M.brain  = sum(occ, 4) >= 0.5;
    % inferior third of the slices with brain (slice index grows towards superior when T(3,3) >= 0)
    k = find(squeeze(any(any(M.brain, 1), 2)));
    M.inferior = false(sz);
    if ~isempty(k)
        third = (max(k) - min(k) + 1) / 3;
        zz = repmat(reshape(1:sz(3), 1, 1, []), sz(1), sz(2), 1);
        if aseInfo.Transform.T(3,3) >= 0, inf3 = zz < min(k) + third; else, inf3 = zz > max(k) - third; end
        M.inferior = M.brain & inf3;
    end
    % susceptibility and superior cortex (aparc: lh 1000 + index, rh 2000 + index)
    susc = [9 14 12 6 33 7 16];        % inferiortemporal, medial / lateral orbitofrontal, entorhinal, temporalpole, fusiform, parahippocampal
    sup  = [28 24 22 29 17 25];        % superiorfrontal, precentral, postcentral, superiorparietal, paracentral, precuneus
    cls2 = zeros(size(seg));
    cls2(ismember(seg, [1000 + susc, 2000 + susc])) = 1;
    cls2(ismember(seg, [1000 + sup, 2000 + sup])) = 2;
    LUT2 = table((1:2).', ["suscCortex"; "superiorCortex"], 'VariableNames', {'code', 'name'});
    Mem2 = segToAseMembership(cls2, LUT2, segInfo, aseInfo, "minFrac", 0);
    occ2 = reshape(full(Mem2).', [sz 2]);
    M.suscCortex = occ2(:,:,:,1) >= 0.5;
    M.superiorCortex = occ2(:,:,:,2) >= 0.5;
end
