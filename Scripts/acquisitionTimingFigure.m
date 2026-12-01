function T = acquisitionTimingFigure(sessDir, outFile)
% acquisitionTimingFigure  How an ASE run is acquired: the order of the DICOM files and their timing.
%
%   T = acquisitionTimingFigure('<subjID>/session_ase', 'acquisition_timing.png')
%
% Reads the session's per-file tables (dcm_hdr_<series>_dtes.txt: file, acquisition number, frame
% time (0018,9074) in ms, image comment) and the DICOM sidecars (dcm_hdr_<series>.json:
% AcquisitionTime, RepetitionTime, EchoTime, SliceTiming) for every echo in ase_hdr.json.
% Time zero is the echo-1 series AcquisitionTime (the first slice excited).
% Returns one row per file (echo, acquisition number, time, dTE, z-moment).
%
% Documentation figure (docs/figures/acquisition_timing_bch046.png, shown in docs/pipeline.md
% section 2); run locally, not by the pipeline.
    arguments
        sessDir (1,:) char
        outFile (1,:) char = fullfile(sessDir, 'acquisition_timing.png')
    end
    F = @(x) fullfile(sessDir, x);
    h = jsondecode(fileread(F('ase_hdr.json')));
    E = h.echos;  if ~iscell(E), E = num2cell(E); end

    T = table();  side = cell(numel(E),1);
    for e = 1:numel(E)
        s = E{e}.series;
        side{e} = jsondecode(fileread(F(sprintf('dcm_hdr_%s.json', s))));
        L = readlines(F(sprintf('dcm_hdr_%s_dtes.txt', s)), 'EmptyLineRule', 'skip');
        P = split(strtrim(L));
        acq = str2double(P(:,2));  tms = str2double(P(:,3));  cmt = P(:,4);
        num = @(pat) cellfun(@(c) str2double(c{1}), regexp(cellstr(cmt), pat, 'tokens', 'once'));
        dte = num('_DTE=(-?\d+)us') / 1000;                     % ms
        zm  = num('ZMoment=(-?\d+)e-6') / 1000;                 % T*ms/m
        T = [T; table(repmat(e, numel(acq), 1), acq, tms, dte, zm, ...
            'VariableNames', {'echo','acq','tms','dTE','zMoment'})];                     %#ok<AGROW>
    end
    s1 = side{1};
    t0 = clock2ms(s1.AcquisitionTime);                      % series start (first slice excited)
    T.t = (T.tms - t0) / 1000;                              % s from series start
    TR = s1.RepetitionTime;  st = s1.SliceTiming(:);  nSl = numel(st);
    TE = cellfun(@(x) x.EchoTime_ms, E);
    e1 = T(T.echo == 1, :);  nF = height(e1);
    isZ = (1:nF)' >= find(e1.zMoment ~= 0, 1);            % the z-shim block: from the first non-zero moment
    nSweep = find(~isZ, 1, 'last');  nRep = sum(e1.dTE(1:nSweep) == 0);  perRep = nSweep / nRep;

    % ---------- figure ----------
    C.ink = [11 11 11]/255;  C.ink2 = [82 81 78]/255;  C.z = [98 80 214]/255;  C.grid = [0.88 0.88 0.87];
    C.mark = [235 104 52]/255;  eCol = {[42 120 214]/255, [0 150 115]/255, [120 120 120]/255};
    ramp = interp1([0 1], [0.80 0.88 0.97; 0.05 0.22 0.50], linspace(0,1,256));   % dTE: light -> dark blue
    dCol = @(d) ramp(1 + round(255 * d / max(e1.dTE)), :);
    f = figure('Visible','off','Color','w','Units','pixels','Position',[0 0 1700 1500]);
    f.Renderer = 'painters';
    L0 = 0.14;  W0 = 0.745;  xl = [-4 nF*TR + 4];

    % --- A: every file on the time axis ---
    ax = axes(f, 'Position', [L0 0.765 W0 0.155]);  hold(ax, 'on');
    for e = 1:numel(E)
        Te = T(T.echo == e, :);  y = numel(E) - e;
        for k = 1:height(Te)
            x0 = (Te.acq(k) - 1) * TR;                      % this file's TR window
            c = dCol(Te.dTE(k));  if isZ(k), c = C.z; end
            patch(ax, x0 + [0.25 TR-0.25 TR-0.25 0.25], y + [0.1 0.1 0.9 0.9], c, 'EdgeColor', 'none');
        end
        text(ax, xl(1) - 2, y + 0.5, sprintf('echo %d  (series %s)', e, E{e}.series), ...
            'HorizontalAlignment', 'right', 'Color', C.ink, 'FontSize', 10);
    end
    brk = {[0 perRep*TR], 'repetition 1: files 1–%d', perRep; [perRep*TR nSweep*TR], 'repetition 2: files %d–%d', [perRep+1 nSweep]; ...
           [nSweep*TR nF*TR], 'z-shim: files %d–%d', [nSweep+1 nF]};
    yb = numel(E) + 0.25;
    for k = 1:size(brk,1)
        x = brk{k,1} + [0.4 -0.4];
        plot(ax, x([1 1 2 2]), yb + [0 0.18 0.18 0], '-', 'Color', C.ink2, 'LineWidth', 1);
        text(ax, mean(x), yb + 0.3, sprintf(brk{k,2}, brk{k,3}), 'HorizontalAlignment', 'center', ...
            'VerticalAlignment', 'bottom', 'Color', C.ink, 'FontSize', 10);
    end
    set(ax, 'XLim', xl, 'YLim', [0 numel(E) + 0.9], 'YTick', [], 'YColor', 'none', 'XColor', C.ink2, ...
        'TickDir', 'out', 'Box', 'off', 'FontSize', 10, 'XTick', 0:30:nF*TR);
    fk = unique([1 10:10:nF nF]);                          % file numbers under the tiles
    for k = fk
        text(ax, (k - 0.5)*TR, -0.12, sprintf('%d', k), 'HorizontalAlignment', 'center', ...
            'VerticalAlignment', 'top', 'FontSize', 8.5, 'Color', C.ink2);
    end
    text(ax, xl(1) - 2, -0.12, 'file (acquisition no.)', 'HorizontalAlignment', 'right', ...
        'VerticalAlignment', 'top', 'FontSize', 8.5, 'Color', C.ink2);
    set(ax, 'XTickLabel', [], 'XColor', 'none');
    title(ax, sprintf(['Each DICOM file is one volume (all %d slices) at one dTE; one file per echo ' ...
        'every TR (%.1f s), %d per echo'], nSl, TR, nF), 'FontWeight', 'normal', 'Color', C.ink);
    % colour key for dTE / z-shim
    cax = axes(f, 'Position', [L0 + W0 + 0.035 0.79 0.012 0.11]);
    image(cax, permute(ramp, [1 3 2]), 'YData', [0 max(e1.dTE)]);  set(cax, 'YDir', 'normal', 'XTick', [], ...
        'YAxisLocation', 'right', 'FontSize', 9, 'TickDir', 'out', 'YColor', C.ink2);
    ylabel(cax, 'dTE (ms)');
    zax = axes(f, 'Position', [L0 + W0 + 0.035 0.765 0.012 0.015]);
    patch(zax, [0 1 1 0], [0 0 1 1], C.z, 'EdgeColor', 'none');  axis(zax, 'off');
    text(zax, 1.6, 0.5, 'z-shim', 'FontSize', 9, 'Color', C.ink2);

    % --- B: dTE of each file, in acquisition order ---
    ax = axes(f, 'Position', [L0 0.53 W0 0.17]);  hold(ax, 'on');
    sw = find(~isZ);
    plot(ax, e1.t(sw(1:perRep)), e1.dTE(sw(1:perRep)), '-', 'Color', C.grid, 'LineWidth', 1);
    plot(ax, e1.t(sw(perRep+1:end)), e1.dTE(sw(perRep+1:end)), '-', 'Color', C.grid, 'LineWidth', 1);
    scatter(ax, e1.t(sw), e1.dTE(sw), 40, cell2mat(arrayfun(dCol, e1.dTE(sw), 'UniformOutput', false)), ...
        'filled', 'MarkerEdgeColor', 'w', 'LineWidth', 0.5);
    scatter(ax, e1.t(isZ), e1.dTE(isZ), 40, C.z, 'filled', 'MarkerEdgeColor', 'w', 'LineWidth', 0.5);
    first = sw(1:5);                                       % label the first few files
    for k = first'
        text(ax, e1.t(k), e1.dTE(k) + 3.2, sprintf('%d', e1.acq(k)), 'HorizontalAlignment', 'center', ...
            'FontSize', 8.5, 'Color', C.ink2);
    end
    set(ax, 'XLim', xl, 'YLim', [-2 50], 'XTick', 0:30:nF*TR, 'YTick', 0:11:max(e1.dTE), 'FontSize', 10, ...
        'TickDir', 'out', 'Box', 'off', 'XColor', C.ink2, 'YColor', C.ink2, 'YGrid', 'on', 'GridColor', C.grid, 'GridAlpha', 1);
    ylabel(ax, 'dTE (ms)');  xlabel(ax, 'time from series start (s)');
    od = e1.dTE(1:6)';
    stp = mode(diff(e1.dTE(sw(1:perRep))));                 % the step between consecutive files
    title(ax, sprintf(['dTE order: %s, … (steps of %d ms, wrapping); each repetition covers 0–%d ms once; ' ...
        'the z-shim files repeat %d ms'], strjoin(string(od), ', '), stp, max(e1.dTE), e1.dTE(end)), ...
        'FontWeight', 'normal', 'Color', C.ink);

    % --- C: z-shim moments ---
    ax = axes(f, 'Position', [L0 0.40 W0 0.07]);  hold(ax, 'on');
    plot(ax, xl, [0 0], '-', 'Color', C.grid);
    stem(ax, e1.t(isZ), e1.zMoment(isZ), 'filled', 'Color', C.z, 'MarkerSize', 4, 'LineWidth', 1.25);
    set(ax, 'XLim', xl, 'XTick', 0:30:nF*TR, 'FontSize', 10, 'TickDir', 'out', 'Box', 'off', ...
        'XColor', C.ink2, 'YColor', C.ink2);
    ylabel(ax, {'z-moment', '(T·ms/m)'});  xlabel(ax, 'time from series start (s)');
    title(ax, 'Z-shim gradient moment (0 for the sweep files)', 'FontWeight', 'normal', 'Color', C.ink);

    % --- D: inside one TR (file 1): slice order ---
    ax = axes(f, 'Position', [L0 0.06 0.31 0.26]);  hold(ax, 'on');
    [ts, ord] = sort(st);
    plot(ax, ts, ord, '-', 'Color', C.grid, 'LineWidth', 1);
    scatter(ax, st, 1:nSl, 36, dCol(e1.dTE(1)), 'filled', 'MarkerEdgeColor', C.ink2, 'LineWidth', 0.5);
    plot(ax, [0 0], [0 nSl+1], '-', 'Color', C.ink, 'LineWidth', 1);
    tf = e1.t(1);
    plot(ax, tf*[1 1], [0 nSl+1], '-', 'Color', C.mark, 'LineWidth', 1.5);
    plot(ax, TR*[1 1], [0 nSl+1], '--', 'Color', C.ink2, 'LineWidth', 0.75);
    text(ax, 0.03, nSl + 1.6, 'series AcquisitionTime (t = 0)', 'FontSize', 9, 'Color', C.ink);
    text(ax, tf + 0.03, nSl + 1.6, sprintf('frame time of file 1\n= slice %d (%.4g s)', find(st == tf, 1), tf), ...
        'FontSize', 9, 'Color', C.mark);
    text(ax, TR - 0.03, nSl + 1.6, sprintf('file 2\nstarts'), 'FontSize', 9, 'Color', C.ink2, 'HorizontalAlignment', 'right');
    set(ax, 'XLim', [-0.1 TR + 0.1], 'YLim', [0 nSl + 2.4], 'YTick', [1 5:5:nSl], 'FontSize', 10, 'TickDir', 'out', ...
        'Box', 'off', 'XColor', C.ink2, 'YColor', C.ink2);
    xlabel(ax, 'time from series start (s)');  ylabel(ax, 'slice (inferior → superior)');
    title(ax, sprintf('Inside one TR (file 1): slices interleaved, %s first, %.0f ms apart', ...
        ternary(mod(ord(1),2) == 0, 'even', 'odd'), 1000*median(diff(ts))), 'FontWeight', 'normal', 'Color', C.ink);

    % --- E: one slice: the pulse sequence, drawn after An et al. 2003 Fig. 1 ---
    % Timing from the header: TE per echo, echo spacing x lines per train, slice spacing. The
    % spin echo sits dTE before echo 1's k-space centre (tau = dTE + TE_e - TE_1, as in the fit),
    % so the pi pulse moves dTE/2 earlier. Amplitudes and lobe shapes are schematic.
    ax = axes(f, 'Position', [0.52 0.06 0.42 0.26]);  hold(ax, 'on');
    dSl = 1000 * median(diff(ts));                          % ms between slice excitations
    esp = 1000 * s1.EffectiveEchoSpacing;  nPE = s1.AcquisitionMatrixPE;  Tro = esp * nPE;
    dteEx = 20;                                             % example dTE for the drawing (ms)
    tPi = (TE(1) - dteEx)/2;  tSE = TE(1) - dteEx;  tPi0 = TE(1)/2;
    y = struct('rf', 4.5, 'ss', 3.4, 'pe', 2.35, 'ro', 1.3, 'adc', 0.3);
    rows = {'rf','RF'; 'ss','G slice'; 'pe','G phase'; 'ro','G read'; 'adc','ADC'};
    xl = [-6 dSl + 4];
    for k = 1:size(rows,1)
        yb = y.(rows{k,1});
        plot(ax, xl, yb*[1 1], '-', 'Color', C.grid, 'LineWidth', 0.75);
        text(ax, xl(1) - 1.5, yb, rows{k,2}, 'HorizontalAlignment', 'right', 'FontSize', 9.5, 'Color', C.ink);
    end
    sc = @(x) (x == 0) + (x ~= 0) .* sin(pi*x) ./ (pi*x + (x == 0));
    rfp = @(t0, w, hgt, col, ls) plot(ax, t0 + linspace(-w/2, w/2, 81), ...
        y.rf + hgt * sc(linspace(-2, 2, 81)), ls, 'Color', col, 'LineWidth', 1.25);
    trap = @(t0, w, hgt, yb, col, ls) plot(ax, t0 + [0 0.3 w-0.3 w], yb + hgt*[0 1 1 0], ls, ...
        'Color', col, 'LineWidth', 1);
    % guides (down to the tau brackets)
    yt0 = -0.45;
    tg = [0 tPi tSE TE(:)'];  ytop = y.rf + [0.95 0.95 0.3*ones(1, 1 + numel(TE))];
    for k = 1:numel(tg)
        plot(ax, tg(k)*[1 1], [yt0, ytop(k)], ':', 'Color', C.ink2, 'LineWidth', 0.6);
    end
    % RF: pi/2, pi (and where it sits at dTE = 0), next slice
    rfp(0, 2.6, 0.55, C.ink, '-');  rfp(tPi, 3.2, 0.85, C.ink, '-');
    rfp(tPi0, 3.2, 0.85, C.grid*0.85, '--');  rfp(dSl, 2.6, 0.55, C.ink2, '--');
    text(ax, 0, y.rf + 0.72, '\pi/2', 'HorizontalAlignment', 'center', 'FontSize', 10, 'Color', C.ink);
    text(ax, tPi - 2.3, y.rf + 0.75, '\pi', 'HorizontalAlignment', 'right', 'FontSize', 10, 'Color', C.ink);
    text(ax, tPi0 + 2.3, y.rf + 0.75, '\pi at dTE = 0', 'FontSize', 8.5, 'Color', C.ink2);
    plot(ax, [tPi0 tPi], (y.rf + 1.15)*[1 1], '-', 'Color', C.mark, 'LineWidth', 1);
    plot(ax, tPi + [0.9 0 0.9], y.rf + 1.15 + [0.08 0 -0.08], '-', 'Color', C.mark, 'LineWidth', 1);
    text(ax, (tPi + tPi0)/2, y.rf + 1.35, 'dTE/2', 'HorizontalAlignment', 'center', 'FontSize', 8.5, 'Color', C.mark);
    text(ax, dSl + 2, y.rf + 0.75, 'next slice', 'HorizontalAlignment', 'right', 'FontSize', 8.5, 'Color', C.ink2);
    % slice gradient: select + rephase, select for pi, z-shim lobe
    trap(-1.5, 3, 0.35, y.ss, C.ink, '-');  trap(1.6, 1.6, -0.35, y.ss, C.ink, '-');
    trap(tPi - 1.8, 3.6, 0.35, y.ss, C.ink, '-');
    tz = TE(1) - Tro/2 - 3;  trap(tz, 2.4, 0.3, y.ss, C.z, '-');
    text(ax, tz - 0.8, y.ss - 0.4, 'z-shim (files 91–98)', 'HorizontalAlignment', 'right', ...
        'FontSize', 8.5, 'Color', C.z);
    % phase and read gradients: prephasers, then one blip / one read lobe per line, both trains
    t1 = TE(:)' - Tro/2;                                    % train starts (k-space centre at TE)
    trap(t1(1) - 2.2, 1.8, -0.3, y.pe, C.ink, '-');  trap(t1(1) - 2.2, 1.8, -0.3, y.ro, C.ink, '-');
    for e = 1:numel(TE)
        tb = t1(e) + esp*(1:nPE-1);
        plot(ax, reshape([tb - esp/4; tb; tb + esp/4; nan(size(tb))], 1, []), ...
            reshape([y.pe + 0*tb; y.pe + 0.22 + 0*tb; y.pe + 0*tb; nan(size(tb))], 1, []), '-', ...
            'Color', C.ink, 'LineWidth', 0.6);
        tl = t1(e) + esp*(0:nPE);  sg = (-1).^(0:nPE-1);
        plot(ax, reshape([tl(1:end-1); tl(2:end)], 1, []), y.ro + 0.3*reshape([sg; sg], 1, []), '-', ...
            'Color', C.ink, 'LineWidth', 0.6);
        patch(ax, t1(e) + [0 Tro Tro 0], y.adc + [-0.18 -0.18 0.18 0.18], eCol{e}, 'FaceAlpha', 0.35, ...
            'EdgeColor', eCol{e});
        plot(ax, TE(e)*[1 1], y.adc + [-0.26 0.26], '-', 'Color', eCol{e}, 'LineWidth', 2);
        text(ax, TE(e), y.adc + 0.4, sprintf('echo %d: TE %.1f ms', e, TE(e)), 'HorizontalAlignment', ...
            'center', 'VerticalAlignment', 'bottom', 'FontSize', 8.5, 'Color', C.ink);
    end
    % tau for each echo, measured from the spin echo
    yt = [-0.45 -0.95];
    text(ax, tSE - 1.2, yt(1), 'spin echo', 'HorizontalAlignment', 'right', 'FontSize', 8.5, 'Color', C.ink2);
    for e = 1:numel(TE)
        plot(ax, [tSE tSE TE(e) TE(e)], yt(e) + [0.12 0 0 0.12], '-', 'Color', eCol{e}, 'LineWidth', 1);
        if e == 1, lab = '\tau = dTE';  else, lab = sprintf('\\tau = dTE + %.0f ms', TE(e) - TE(1));  end
        text(ax, TE(e) + 1.2, yt(e), lab, 'FontSize', 8.5, 'Color', eCol{e});
    end
    set(ax, 'XLim', xl, 'YLim', [-1.2 6], 'YColor', 'none', 'FontSize', 10, 'TickDir', 'out', ...
        'Box', 'off', 'XColor', C.ink2, 'XTick', unique(round([0 tPi tSE TE(:)' dSl])));
    xlabel(ax, 'time from the slice''s excitation (ms)');
    title(ax, {sprintf(['One slice: the pulse sequence, drawn for dTE = %d ms ' ...
        '(after An et al. 2003, Fig. 1)'], dteEx), sprintf(['%d lines per echo, %.2f ms apart: ' ...
        '%.1f ms per train; amplitudes schematic'], nPE, esp, Tro)}, 'FontWeight', 'normal', 'Color', C.ink);

    annotation(f, 'textbox', [0 0.955 1 0.04], 'String', sprintf('ASE acquisition timing: %s', h.subject), ...
        'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'FontSize', 14, 'Color', C.ink, 'Interpreter', 'none');
    exportgraphics(f, outFile, 'Resolution', 200);  close(f);
    fprintf('wrote %s\n', outFile);
end

function c = ternary(q, a, b)
    if q, c = a; else, c = b; end
end

function ms = clock2ms(s)
    % 'HH:MM:SS.ffffff' -> ms since midnight
    p = sscanf(s, '%d:%d:%f');  ms = 1000 * (p(1)*3600 + p(2)*60 + p(3));
end
