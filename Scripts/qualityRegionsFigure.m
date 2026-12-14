function counts = qualityRegionsFigure(sessDir, fitDir, outFile)
% qualityRegionsFigure  Where the quality-mask calibration's summary regions lie, for one subject:
% clean deep WM, the inferior third, susceptibility cortex and superior cortex, built by the same
% function calibrateQuality uses (private/tissueMasks), over the ASE base image. Axial slices from the
% bottom of the brain up, and one sagittal slice with the inferior third's upper edge.
%
%   qualityRegionsFigure('<subject>/session_ase', '<subject>/session_ase/fits/<stamp>_<tag>', 'out.png')
%
% Needs session_ase/anat_fs_aparc_aseg_ase.nii.gz, ase_base.nii.gz and the fit's _csfFrac map (for
% clean deep WM). Returns the number of ASE voxels in each region.
    arguments
        sessDir (1,:) char
        fitDir (1,:) char
        outFile (1,:) char
    end
    baseInfo = niftiinfo(fullfile(sessDir, 'ase_base.nii.gz'));
    base = double(niftiread(baseInfo));  base = mean(base, 4);
    f = aseFitFile(fitDir, 'csfFrac');  assert(~isempty(f), 'No csfFrac map in %s.', fitDir);
    csf = double(niftiread(f));
    M = tissueMasks(fullfile(sessDir, 'anat_fs_aparc_aseg_ase.nii.gz'), baseInfo, csf);

    names = {'cleanDeepWM', 'Clean deep WM', '#1f9e5a'
             'suscCortex', 'Susceptibility cortex', '#d6402b'
             'superiorCortex', 'Superior cortex', '#2f6fd6'};
    cInf = [0.96 0.70 0.10];                       % inferior third: tint
    counts = struct('brain', nnz(M.brain), 'inferior', nnz(M.inferior));
    for k = 1:size(names, 1), counts.(names{k,1}) = nnz(M.(names{k,1})); end

    % slices containing brain, bottom to top (slice index grows superior when T(3,3) >= 0)
    kz = find(squeeze(any(any(M.brain, 1), 2))).';
    if baseInfo.Transform.T(3,3) < 0, kz = fliplr(kz); end
    pick = kz(round(linspace(2, numel(kz)-1, 10)));
    lo = prctile(base(M.brain), 1);  hi = prctile(base(M.brain), 99.5);
    gray = @(sl) repmat(min(max((sl - lo) / (hi - lo), 0), 1), 1, 1, 3);

    W = 15;  H = 5.6;
    fig = figure('Visible', 'off', 'Color', 'w', 'Units', 'inches', 'Position', [0 0 W H], ...
                 'PaperPositionMode', 'auto', 'InvertHardcopy', 'off');
    set(fig, 'DefaultTextInterpreter', 'none');
    annotation(fig, 'textbox', [0.01 0.93 0.98 0.06], 'String', ...
        'Summary regions of the quality-mask calibration, on one subject''s ASE grid', ...
        'FontSize', 14, 'FontWeight', 'bold', 'EdgeColor', 'none', 'VerticalAlignment', 'middle', 'Interpreter', 'none');
    [~, subj] = fileparts(fileparts(sessDir));
    annotation(fig, 'textbox', [0.01 0.885 0.98 0.05], 'String', sprintf(['%s, ASE base image; regions from ' ...
        'Scripts/private/tissueMasks.m, as calibrateQuality builds them for every subject. Axial slices from the ' ...
        'bottom of the brain up (radiological: left on the right).'], subj), ...
        'FontSize', 9, 'Color', [0.4 0.4 0.4], 'EdgeColor', 'none', 'VerticalAlignment', 'middle', 'Interpreter', 'none');

    nCol = 5;  aw = 0.66 / nCol;  ah = aw * W / H;
    for i = 1:numel(pick)
        z = pick(i);
        r = floor((i-1) / nCol);  c = mod(i-1, nCol);
        ax = axes(fig, 'Position', [0.01 + c*aw, 0.865 - ah - r*(ah + 0.01), aw - 0.004, ah]);
        img = overlay(gray(rot90(base(:,:,z))), @(f) rot90(M.(f)(:,:,z)), names, cInf);
        image(ax, img);  axis(ax, 'image', 'off');
        txt = sprintf('slice %d', z);
        if any(M.inferior(:,:,z), 'all'), txt = [txt '  (inferior third)']; end
        text(ax, 4, 6, txt, 'Color', 'w', 'FontSize', 8, 'VerticalAlignment', 'top');
    end

    % sagittal slice near the midline, a little to the left (orbitofrontal and temporal cortex show)
    xs = find(squeeze(any(any(M.brain, 2), 3)));
    x0 = round(mean(xs) + 0.18 * (max(xs) - min(xs)));
    sag = @(V) rot90(squeeze(V(x0, :, :)));
    ax = axes(fig, 'Position', [0.685 0.12 0.30 0.74]);
    Ms = struct('inferior', sag(M.inferior));
    for k = 1:size(names, 1), Ms.(names{k,1}) = sag(M.(names{k,1})); end
    img = overlay(gray(sag(base)), @(f) Ms.(f), names, cInf);
    pv = abs(baseInfo.PixelDimensions(1:3));
    image(ax, img);  set(ax, 'DataAspectRatio', [pv(3) pv(2) 1]);  axis(ax, 'off');
    hold(ax, 'on');
    zi = find(any(Ms.inferior, 2));                    % rows of the inferior third (image rows run down)
    if ~isempty(zi)
        yEdge = min(zi) - 0.5;
        plot(ax, [0.5 size(img, 2) + 0.5], [yEdge yEdge], '--', 'Color', cInf, 'LineWidth', 1.5);
        text(ax, size(img, 2) - 2, yEdge + 0.6, 'top of the inferior third', 'Color', cInf, 'FontSize', 9, ...
             'HorizontalAlignment', 'right', 'VerticalAlignment', 'top', 'FontWeight', 'bold');
    end
    title(ax, sprintf('Sagittal, ASE column %d (4.8 mm slices)', x0), 'FontSize', 9, 'FontWeight', 'normal');

    % legend
    items = [names(:, 2:3); {'Inferior third (brain in the lowest third of the slices with brain)', cInf}];
    x = 0.012;
    for k = 1:size(items, 1)
        col = items{k, 2};  if ischar(col), col = hex(col); end
        yL = 0.865 - 2*ah - 0.01 - 0.07;
        annotation(fig, 'rectangle', [x yL 0.012 0.03], 'FaceColor', col, 'EdgeColor', 'none');
        annotation(fig, 'textbox', [x + 0.015 yL - 0.012 0.3 0.054], 'String', items{k, 1}, 'FontSize', 9, ...
                   'EdgeColor', 'none', 'VerticalAlignment', 'middle', 'FitBoxToText', 'on', 'Interpreter', 'none');
        x = x + 0.03 + 0.0062 * numel(items{k, 1});
    end
    if ~isfolder(fileparts(outFile)), mkdir(fileparts(outFile)); end
    print(fig, outFile, '-dpng', '-r170');
    close(fig);
end

function img = overlay(img, get, names, cInf)
% inferior third as a tint, the cortical and WM regions as solid colour on top
    a = get('inferior');
    for ch = 1:3, s = img(:,:,ch);  s(a) = 0.55*s(a) + 0.45*cInf(ch);  img(:,:,ch) = s; end
    for k = 1:size(names, 1)
        m = get(names{k,1});  col = hex(names{k,3});
        for ch = 1:3, s = img(:,:,ch);  s(m) = col(ch);  img(:,:,ch) = s; end
    end
end

function c = hex(h)
    c = sscanf(h(2:end), '%2x%2x%2x').' / 255;
end
