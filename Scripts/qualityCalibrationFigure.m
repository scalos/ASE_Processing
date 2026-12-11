function T = qualityCalibrationFigure(calDir, outFile, opts)
% qualityCalibrationFigure  One standalone figure of a quality-mask calibration (calibrateQuality output):
% per criterion (rows) and region (columns), a pie of the share of voxels the criterion flags (median
% over the validation subjects, calibrated thresholds), the share at the run's own thresholds next to
% it, each criterion's calibration status and value, and the scoring protocol.
%
%   T = qualityCalibrationFigure('<sweep>/calibration/<stamp>', 'docs/figures/quality/x.png')
%   T = qualityCalibrationFigure(..., 'run', 'dB')        % run tag suffix: dB (default) or noDB
%
% Reads flagRates.csv, thresholds.csv and summary.txt of calDir. Returns the plotted table (criterion,
% region, calibrated %, default %). Drawn from plain elements at fixed positions (patch, text), as
% figures drawn on the cluster need (docs/README.md).
    arguments
        calDir (1,:) char
        outFile (1,:) char
        opts.run (1,:) char = 'dB'
        opts.title (1,:) char = ''
    end

    F  = readtable(fullfile(calDir, 'flagRates.csv'), 'TextType', 'string');
    TH = readtable(fullfile(calDir, 'thresholds.csv'), 'TextType', 'string');
    runs = unique(F.run);
    runTag = runs(endsWith(runs, "-" + opts.run));
    assert(isscalar(runTag), 'No single run ending in -%s in %s (runs: %s)', opts.run, calDir, strjoin(runs, ', '));
    otherTag = setdiff(runs, runTag);
    otherName = regexprep(otherTag, '.*-', '');
    stamp = '';
    sf = fullfile(calDir, 'summary.txt');
    if isfile(sf)
        tok = regexp(fileread(sf), 'summary\s+(\d{4}-\d{2}-\d{2})', 'tokens', 'once');
        if ~isempty(tok), stamp = tok{1}; end
    end

    % ---- rows: quality bits (computeVoxelQuality), then combined ----
    crit = { ...
      'implausible', 'bit 0', 'Implausible value', 'R2, R2'' < 0, vCBV or OEF outside [0, 1], or failed fit'
      'quadSign',    'bit 1', 'Curvature sign',    'short-regime curvature significantly the wrong sign: k/SE(k) > thr'
      'vcbvZ',       'bit 2', 'vCBV consistency',  'intercept and curvature vCBV estimates differ by more than thr standard errors'
      'lowSNR',      'bit 3', 'Low SNR',           'lowest SNR of the echoes (repetition noise) < thr'
      'csf',         'bit 4', '(CSF)',             'non-tissue fraction > thr (mostly CSF; also vessels, choroid plexus)'
      'vein',        'bit 5', 'High vCBV',         'vCBV > thr x the subject''s median tissue vCBV'
      'zshimEdge',   'bit 6', 'Z-shim: grid edge', 'Gz at the search-grid edge or peak outside the sampled moments'
      'zshimEcho',   'bit 7', 'Z-shim: echo agreement', 'echo 1 and echo 2 Gz estimates differ by more than thr (uT/m)'
      'zshimFrac',   'bit 8', 'Z-shim: attenuation', 'share of long-regime frames with F < 0.5 > thr'
      'imErrS0',     'bit 10, off', 'Fit error / signal', 'full-model RMS misfit (imErr) / echo-1 spin-echo signal S0 > thr'
      'combined',    '',      'Combined mask',     'flagged by any criterion (voxels excluded)'};
    regions = {'cleanDeepWM', 'Clean deep WM';  'brain', 'Brain';  'inferior', 'Inferior third'; ...
               'suscCortex', 'Susceptibility cortex';  'superiorCortex', 'Superior cortex'};
    nR = size(crit,1);  nC = size(regions,1);
    % criterion groups of the combined mask's composition (calibrateQuality exclusiveGroups), each with a
    % categorical colour (reference palette, slots 1-6 in order); every row's pies use its group's colour
    grp = struct('key', {'implausible', 'quadSign', 'vcbvZ', 'vein', 'zshim', 'other'}, ...
                 'label', {'implausible', 'curvature sign', 'vCBV consistency', 'high vCBV', 'z-shim (bits 6-8)', 'SNR / (CSF)'}, ...
                 'color', {hex('#257de0'), hex('#f47230'), hex('#00b894'), hex('#f2a600'), hex('#ee7fac'), hex('#008a17')});
    rowGroup = [1 2 3 6 6 4 5 5 5 0 0];           % group of each row of crit (0: bit 10 or combined)
    cImErr = hex('#7a5cc4');                      % bit 10: off, so not a group of the combined mask
    cSeveral = hex('#5f5f5f');

    isV = F.role == "valid";
    nValid = numel(unique(F.subject(isV)));
    med = @(set, run, c, r) 100 * median(F.fracFlagged(isV & F.set == set & F.run == run & ...
                                         F.criterion == c & F.tissue == r), 'omitnan');
    valCal = NaN(nR, nC);  valDef = NaN(nR, nC);
    for i = 1:nR
        for j = 1:nC
            valCal(i,j) = med("calibrated", runTag, crit{i,1}, regions{j,1});
            valDef(i,j) = med("runDefaults", runTag, crit{i,1}, regions{j,1});
        end
    end
    % bit 10 (imErr / S0) is off in the calibrated set: its row and the combined mask with it on come
    % from set "calibrated+imErrS0" (calibrateQuality), when the run has it
    hasImErr = any(F.set == "calibrated+imErrS0");
    iE = find(strcmp(crit(:,1), 'imErrS0'));
    valWithE = NaN(1, nC);
    if hasImErr
        for j = 1:nC
            valCal(iE,j) = med("calibrated+imErrS0", runTag, "imErrS0", regions{j,1});
            valWithE(j)  = med("calibrated+imErrS0", runTag, "combined", regions{j,1});
        end
        valDef(iE,:) = NaN;
    else
        crit(iE,:) = [];  rowGroup(iE) = [];  valCal(iE,:) = [];  valDef(iE,:) = [];  nR = nR - 1;
    end

    % composition of the combined mask: flagged by one group only, or by several (calibrateQuality
    % "only:<group>" and "several" rows). Each part is a median over subjects, scaled so the parts add up
    % to the combined median.
    hasComp = any(startsWith(F.criterion, "only:"));
    comp = NaN(nC, numel(grp) + 1);
    if hasComp
        for j = 1:nC
            for g = 1:numel(grp)
                comp(j,g) = med("calibrated", runTag, "only:" + grp(g).key, regions{j,1});
            end
            comp(j,end) = med("calibrated", runTag, "several", regions{j,1});
            comp(j,:) = comp(j,:) * valCal(nR,j) / max(sum(comp(j,:), 'omitnan'), eps);
        end
    end

    % ---- calibration status per row, from thresholds.csv ----
    status = cell(nR, 2);
    for i = 1:nR
        status(i,:) = statusText(crit{i,1}, TH, runTag, otherTag, opts.run, otherName);
    end

    % ---- figure: fixed layout in inches ----
    W = 13.5;  H = 11.2 + 1.15*hasComp + 0.95*hasImErr;
    fig = figure('Visible', 'off', 'Color', 'w', 'Units', 'inches', 'Position', [0 0 W H], ...
                 'PaperPositionMode', 'auto', 'InvertHardcopy', 'off');
    ax0 = axes(fig, 'Position', [0 0 1 1], 'XLim', [0 W], 'YLim', [0 H], 'Visible', 'off');
    hold(ax0, 'on');
    set(fig, 'DefaultTextInterpreter', 'none');      % setting names keep their underscores
    ink = [0.10 0.10 0.10];  ink2 = [0.40 0.40 0.40];  rule = [0.85 0.85 0.85];
    cKeep = hex('#e3e3e3');  cComb = hex('#1757ac');
    fs = 9;

    ttl = opts.title;
    if isempty(ttl)
        ttl = sprintf('Voxel quality mask: calibration and exclusion by criterion and region (%s fit)', opts.run);
    end
    text(ax0, 0.3, H-0.35, ttl, 'FontSize', 14, 'FontWeight', 'bold', 'Color', ink, 'VerticalAlignment', 'middle');
    text(ax0, 0.3, H-0.68, sprintf(['%s  |  calibrated %s  |  pies: share flagged at the calibrated thresholds, ' ...
        'median of %d validation subjects; grey number: at the run''s own (pre-calibration) thresholds'], ...
        regexprep(calDir, '^.*?(sweeps[/\\])', '$1'), stamp, nValid), 'FontSize', fs, 'Color', ink2, 'VerticalAlignment', 'middle');

    xLab = 0.3;  xPie0 = 3.55;  cellW = 1.30;  xStat = xPie0 + nC*cellW + 0.15;
    yTop = H - 1.05;  rowH = 0.70;  pieD = 0.50;
    % column headers
    for j = 1:nC
        text(ax0, xPie0 + (j-0.5)*cellW, yTop - 0.05, regions{j,2}, 'FontSize', fs, 'FontWeight', 'bold', ...
             'HorizontalAlignment', 'center', 'VerticalAlignment', 'bottom', 'Color', ink);
    end
    text(ax0, xLab, yTop - 0.05, 'Criterion', 'FontSize', fs, 'FontWeight', 'bold', 'VerticalAlignment', 'bottom', 'Color', ink);
    text(ax0, xStat, yTop - 0.05, 'Calibration', 'FontSize', fs, 'FontWeight', 'bold', 'VerticalAlignment', 'bottom', 'Color', ink);
    plot(ax0, [xLab W-0.3], [yTop-0.1 yTop-0.1], '-', 'Color', ink2, 'LineWidth', 0.75);

    hRow = rowH * ones(1, nR);  if hasComp, hRow(nR) = rowH + 0.35 + 0.2*hasImErr; end
    yEdge = yTop - 0.1 - [0 cumsum(hRow)];
    for i = 1:nR
        yc = (yEdge(i) + yEdge(i+1)) / 2;
        comb = strcmp(crit{i,1}, 'combined');
        if comb                                       % separate the combined row
            plot(ax0, [xLab W-0.3], [yEdge(i) yEdge(i)], '-', 'Color', ink2, 'LineWidth', 0.75);
        elseif i > 1
            plot(ax0, [xLab W-0.3], [yEdge(i) yEdge(i)], '-', 'Color', rule, 'LineWidth', 0.5);
        end
        lab = crit{i,3};  if ~isempty(crit{i,2}), lab = sprintf('%s  (%s)', lab, crit{i,2}); end
        text(ax0, xLab, yc + 0.12, lab, 'FontSize', fs, 'FontWeight', 'bold', 'Color', ink, 'VerticalAlignment', 'middle');
        text(ax0, xLab, yc - 0.13, wrapText(crit{i,4}, 52), 'FontSize', fs-1.5, 'Color', ink2, 'VerticalAlignment', 'middle');
        for j = 1:nC
            cx = xPie0 + (j-1)*cellW + 0.12 + pieD/2;
            if comb && hasComp
                rC = 0.33;  cx = xPie0 + (j-1)*cellW + 0.05 + rC;
                drawSegments(ax0, cx, yc, rC, comp(j,:)/100, [vertcat(grp.color); cSeveral], cKeep);
                text(ax0, cx + rC + 0.07, yc + 0.08, pctText(valCal(i,j)), 'FontSize', fs+1, 'FontWeight', 'bold', ...
                     'Color', ink, 'VerticalAlignment', 'middle');
                text(ax0, cx + rC + 0.07, yc - 0.13, sprintf('was %s', pctText(valDef(i,j))), 'FontSize', fs-1.5, ...
                     'Color', ink2, 'VerticalAlignment', 'middle');
                text(ax0, cx + rC + 0.07, yc - 0.32, sprintf('several: %s', pctText(comp(j,end))), 'FontSize', fs-1.5, ...
                     'Color', ink2, 'VerticalAlignment', 'middle');
                if hasImErr
                    text(ax0, cx + rC + 0.07, yc - 0.51, sprintf('+bit 10: %s', pctText(valWithE(j))), 'FontSize', fs-1.5, ...
                         'Color', cImErr, 'FontWeight', 'bold', 'VerticalAlignment', 'middle');
                end
            else
                if comb, cf = cComb; elseif rowGroup(i) == 0, cf = cImErr; else, cf = grp(rowGroup(i)).color; end
                drawSegments(ax0, cx, yc, pieD/2, valCal(i,j)/100, cf, cKeep);
            end
            if comb && hasComp, continue, end          % its numbers are drawn above
            text(ax0, cx + pieD/2 + 0.07, yc + 0.08, pctText(valCal(i,j)), 'FontSize', fs+1, 'FontWeight', 'bold', ...
                 'Color', ink, 'VerticalAlignment', 'middle');
            if abs(valDef(i,j) - valCal(i,j)) >= 0.05
                text(ax0, cx + pieD/2 + 0.07, yc - 0.13, sprintf('was %s', pctText(valDef(i,j))), 'FontSize', fs-1.5, ...
                     'Color', ink2, 'VerticalAlignment', 'middle');
            end
        end
        text(ax0, xStat, yc + 0.12, status{i,1}, 'FontSize', fs, 'FontWeight', 'bold', 'Color', ink, 'VerticalAlignment', 'middle');
        text(ax0, xStat, yc - 0.13, status{i,2}, 'FontSize', fs-1.5, 'Color', ink2, 'VerticalAlignment', 'middle');
    end

    % ---- legend of the combined mask's composition ----
    yP = yEdge(end) - 0.25;
    if hasComp
        yL = yEdge(end) - 0.2;
        text(ax0, xLab, yL, 'Combined mask, by cause:', 'FontSize', fs, 'FontWeight', 'bold', 'Color', ink, 'VerticalAlignment', 'middle');
        items = [arrayfun(@(g) {['only ' g.label], g.color}, grp, 'UniformOutput', false), ...
                 {{'several groups', cSeveral}}, {{'kept', cKeep}}];
        x = xLab + 1.85;
        for k = 1:numel(items)
            it = items{k};
            patch(ax0, x + [0 0.16 0.16 0], yL + [-0.08 -0.08 0.08 0.08], it{2}, 'EdgeColor', 'none');
            text(ax0, x + 0.22, yL, it{1}, 'FontSize', fs-0.5, 'Color', ink, 'VerticalAlignment', 'middle');
            x = x + 0.22 + 0.058*numel(it{1}) + 0.16;
        end
        yP = yL - 0.35;
    end

    % ---- scoring protocol ----
    plot(ax0, [xLab W-0.3], [yP+0.12 yP+0.12], '-', 'Color', ink2, 'LineWidth', 0.75);
    text(ax0, xLab, yP - 0.1, 'Scoring protocol', 'FontSize', fs+1, 'FontWeight', 'bold', 'Color', ink, 'VerticalAlignment', 'middle');
    nCal = numel(unique(F.subject(F.role == "calib")));
    P = { ...
      sprintf(['Fits: one diagnostic fit per subject with every quality statistic and raw (unclipped) maps; thresholds are applied to the saved maps by the pipeline''s ' ...
               'own flagging (computeVoxelQuality), so flags are what a production fit gives. Both dB settings are calibrated separately (this figure: %s).'], opts.run)
      sprintf(['Subjects: healthy cohort (ctrl, mdt) split by group x site, age-sorted, alternating: %d calibration subjects set the thresholds, %d validation subjects ' ...
               'score them; others (disease groups, protocol deviations such as mdh186) are reported only.'], nCal, nValid)
      ['Reference tissue: clean deep white matter (cerebral WM occupancy >= 0.9, eroded one voxel, (CSF) fraction 0), assumed to hold good voxels only. ' ...
       'Threshold = p99 of the criterion''s statistic there, pooled over the calibration subjects (p1 for SNR); LOSO = leave-one-subject-out range.']
      ['Score: false exclusion = share of the validation subjects'' clean deep WM flagged by the combined mask (target < 10% in every subject). ' ...
       'Other regions show where the exclusions fall: brain, inferior third of the brain slices, susceptibility cortex (orbitofrontal, inferior/medial temporal) and superior cortex (control).']
      ['Calibrated: vcbvZ_max, zshimEcho_maxDiff, vein_relK, and imErrS0_max for bit 10, which stays off (useImErrS0 = false): its row and "+bit 10" ' ...
       '(the combined mask with it on) are what it would add. Other criteria keep their values: fixed definitions (implausible, (CSF), grid edge) or current thresholds ' ...
       'already looser than their clean-WM p99/p1. Criteria overlap, so the per-criterion shares do not add up to the combined share.']
      ['Combined mask by cause: each excluded voxel is counted once, under the one criterion group that flags it ("only"), or under "several groups" when more than one does ' ...
       '(the z-shim bits 6-8 count as one group). An "only" slice is what switching that group off would give back; "several" stays excluded if any single group is relaxed. ' ...
       'Slices are medians over the validation subjects, scaled to add up to the combined median.']};
    yy = yP - 0.42;
    for k = 1:numel(P)
        t = wrapText(P{k}, 225);
        n = numel(strsplit(t, newline));
        text(ax0, xLab, yy, t, 'FontSize', fs-0.5, 'Color', ink, 'VerticalAlignment', 'top');
        yy = yy - 0.20*n - 0.08;
    end

    if ~isfolder(fileparts(outFile)) && ~isempty(fileparts(outFile)), mkdir(fileparts(outFile)); end
    print(fig, outFile, '-dpng', '-r200');
    close(fig);

    [ci, ri] = ndgrid(1:nR, 1:nC);
    T = table(string(crit(ci(:),1)), string(regions(ri(:),1)), valCal(:), valDef(:), ...
              'VariableNames', {'criterion', 'region', 'calibratedPct', 'defaultPct'});
end

% ---------------------------------------------------------------------------------------------
function s = statusText(c, TH, runTag, otherTag, runName, otherName)
    get = @(run, crit, pct) TH(TH.run == run & TH.criterion == crit & TH.pct == pct, :);
    switch c
        case 'implausible', s = {'Not calibrated: fixed bounds', 'physBd_* plausible ranges; R2/R2'' >= 0, vCBV and OEF in [0, 1]'};
        case 'csf',         s = {'Not calibrated: fixed, 0.2', 'clean deep WM has (CSF) fraction 0 by definition'};
        case 'zshimEdge',   s = {'No threshold', 'on / off; depends on zshim_GzRange and the sampled moments'};
        case 'imErrS0'
            r = get(runTag, "imErrS0", 99);  o = get(otherTag, "imErrS0", 99);
            if isempty(r), s = {'(no threshold row)', ''}; return, end
            t = '';  if ~isempty(o), t = sprintf(' / %s (%s)', num(o.pooled(1)), otherName); end
            s = {sprintf('Calibrated: %s (%s)%s; left off', num(r.pooled(1)), runName, t), ...
                 sprintf('LOSO %s-%s  |  per-subject p99 %s-%s', num(r.loso_min(1)), ...
                         num(r.loso_max(1)), num(r.perSubj_min(1)), num(r.perSubj_max(1)))};
        case 'combined',    s = {'', ''};
        otherwise
            map = struct('quadSign', 'quadSign', 'vcbvZ', 'vcbvZ', 'lowSNR', 'lowSNR', 'vein', 'vein', ...
                         'zshimEcho', 'zshimEcho', 'zshimFrac', 'zshimFrac');
            pct = 99;  if strcmp(c, 'lowSNR'), pct = 1; end
            r = get(runTag, map.(c), pct);  o = get(otherTag, map.(c), pct);
            if isempty(r), s = {'(no threshold row)', ''}; return, end
            pname = sprintf('p%d', pct);
            if r.inCalibratedSet(1) == 1
                s = {sprintf('Calibrated: %s (%s)%s', num(r.pooled(1)), runName, otherPart(o, otherName)), ...
                     sprintf('was %s  |  LOSO %s-%s  |  per-subject %s %s-%s', num(r.current(1)), num(r.loso_min(1)), ...
                             num(r.loso_max(1)), pname, num(r.perSubj_min(1)), num(r.perSubj_max(1)))};
            else
                s = {sprintf('Not calibrated: kept at %s', num(r.current(1))), ...
                     sprintf('clean-WM %s = %s: the current value is looser', pname, num(r.pooled(1)))};
            end
    end
end

function t = otherPart(o, name)
    t = '';
    if ~isempty(o) && o.inCalibratedSet(1) == 1, t = sprintf(' / %s (%s)', num(o.pooled(1)), name); end
end

function s = num(x)
    if abs(x) >= 1, s = sprintf('%.2f', x); else, s = sprintf('%.3g', x); end
end

function s = pctText(p)
    if ~isfinite(p), s = 'n/a';
    elseif p < 1, s = sprintf('%.1f%%', p);
    else, s = sprintf('%.0f%%', p); end
end

function drawSegments(ax, cx, cy, r, fr, colors, cKeep)
% pie of consecutive segments (fractions fr, one colour row each) clockwise from 12 o'clock on a
% background disc in cKeep (the remainder)
    th = linspace(0, 2*pi, 181);
    patch(ax, cx + r*cos(th), cy + r*sin(th), cKeep, 'EdgeColor', 'none');
    fr(~isfinite(fr)) = 0;  fr = max(fr, 0);
    if sum(fr) > 1, fr = fr / sum(fr); end
    a0 = pi/2;
    for k = 1:numel(fr)
        if fr(k) <= 0, continue, end
        a = linspace(a0, a0 - 2*pi*fr(k), max(3, ceil(180*fr(k))));
        patch(ax, [cx, cx + r*cos(a), cx], [cy, cy + r*sin(a), cy], colors(k,:), 'EdgeColor', 'w', 'LineWidth', 1);
        a0 = a(end);
    end
end

function t = wrapText(s, n)
    words = strsplit(s, ' ');  lines = {};  cur = '';
    for k = 1:numel(words)
        if isempty(cur), cand = words{k}; else, cand = [cur ' ' words{k}]; end
        if numel(cand) > n && ~isempty(cur), lines{end+1} = cur; cur = words{k}; else, cur = cand; end %#ok<AGROW>
    end
    lines{end+1} = cur;
    t = strjoin(lines, newline);
end

function c = hex(h)
    c = sscanf(h(2:end), '%2x%2x%2x').' / 255;
end
