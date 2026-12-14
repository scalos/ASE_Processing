function R = loadRun(runDir)
% Raw maps, quality diagnostics, bounds and quality options of one fit run (files looked up by
% name in the run folder and its group folders, mapFile: the manifest's absolute paths may be from
% another machine).
    cfg = jsondecode(fileread(fullfile(runDir, 'config_resolved.json')));
    fit = cfg.fit;
    R.q = qualityDefaults(fit.quality);
    for nm = ["R2", "R2P", "vCBV", "OEF"]
        R.physBds.(nm) = toNum(fit.("physBd_" + nm));
    end
    R.rawUsed = true;
    R.imErrRaw = isfield(fit, 'normErr') && isequal(fit.normErr, false);
    f = mapFile(runDir, "imErr");
    if f ~= "", R.imErr = double(niftiread(f)); end
    for nm = ["OEF", "R2P", "vCBV", "R2"]
        f = mapFile(runDir, nm + "_raw");
        if f == "", f = mapFile(runDir, nm); R.rawUsed = false; end
        assert(f ~= "", 'Map %s not found in %s', nm, runDir);
        R.raw.(nm) = double(niftiread(f));
        if nm == "OEF", R.aseInfo = niftiinfo(f); end
    end
    R.qual = struct();
    for nm = ["SNR", "Gz", "zshimEdge"]          % per echo -> 4th dimension
        e = 1;  x = [];
        while true
            f = mapFile(runDir, sprintf('%s_e%d', nm, e));
            if f == "", break; end
            x = cat(4, x, double(niftiread(f)));  e = e + 1;
        end
        if ~isempty(x), R.qual.(nm) = x; end
    end
    R.sigma = [];                                % repetition noise per echo (sigma_e*), for the
    e = 1;                                       % imErr comparison; not a quality input
    while true
        f = mapFile(runDir, sprintf('sigma_e%d', e));
        if f == "", break; end
        R.sigma = cat(4, R.sigma, double(niftiread(f)));  e = e + 1;
    end
    for nm = ["csfFrac", "imErrS0", "zshimFracLow", "vCBV_quad", "vCBV_z", "kZ", "R2P_e1", "R2P_e2", "R2P_Fstat"]
        f = mapFile(runDir, nm);
        if f ~= "", R.qual.(nm) = double(niftiread(f)); end
    end
    % imErr / S0 (bit 10) for runs fitted before it was written: unnormalized imErr / echo 1's
    % spin-echo signal (S0 = SNR_e1 x sigma_e1), as the fit computes it
    if ~isfield(R.qual, 'imErrS0') && R.imErrRaw && isfield(R, 'imErr') && isfield(R.qual, 'SNR') && ~isempty(R.sigma)
        R.qual.imErrS0 = R.imErr ./ (R.qual.SNR(:,:,:,1) .* R.sigma(:,:,:,1));
    end
end
