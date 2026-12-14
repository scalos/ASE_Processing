function M = aseSweepAnchorWindows(sweeps, outFile, opts)
% aseSweepAnchorWindows  One anchor-window figure from several motion sweeps that share the reference
% window (e.g. stage 1b and 1c: both against 8 ms).
%
%   aseSweepAnchorWindows({'<allSubjDir>/sweeps/s1b-anchors', '<allSubjDir>/sweeps/s1c-anchors'}, ...
%       '<allSubjDir>/sweeps/s1c-anchors/metrics/anchor_windows_s1b-s1c.png')
%
% Reads each sweep's metrics/metrics.csv (aseSweepCollect) and joins them by anchor window: the paired
% changes stay against each sweep's own reference, which must be the same window. A window in more than
% one sweep is taken from the last sweep listed; its agreement with the earlier one(s) is checked per
% subject (largest |difference| of the paired alignment metrics), printed and written next to the figure
% (<figure>_duplicates.csv); fits are deterministic, so it should be about 0. Writes the figure
% (sweepAnchorFigure) and the joined rows (<figure>.csv); returns them.
% opts: name (title; default the sweep names joined), verbose (true).
    arguments
        sweeps
        outFile (1,:) char
        opts.name (1,:) char = ''
        opts.verbose (1,1) logical = true
    end
    sweeps = cellstr(string(sweeps));
    say = @(varargin) opts.verbose && fprintf(varargin{:});
    nmS = cellfun(@(d) regexprep(d, '.*[/\\]', ''), regexprep(sweeps, '[/\\]+$', ''), 'UniformOutput', false);
    if isempty(opts.name), opts.name = strjoin(nmS, ' + '); end
    parts = cell(1, numel(sweeps));  refW = nan(1, numel(sweeps));
    for k = 1:numel(sweeps)
        f = fullfile(sweeps{k}, 'metrics', 'metrics.csv');
        assert(isfile(f), 'No metrics in %s (collect the sweep first).', sweeps{k});
        T = readtable(f, 'TextType', 'string');
        rf = fullfile(sweeps{k}, 'metrics', 'reference.txt');
        ref = "";  if isfile(rf), ref = string(strtrim(fileread(rf))); end
        w = T.value(T.metric == "anchorWindow" & T.condition == ref);
        assert(~isempty(w), '%s: no anchor window recorded for its reference condition %s (collect it again).', sweeps{k}, ref);
        refW(k) = median(w);
        % each subject x condition -> its window; condition renamed to the window, so sweeps join by it
        W = T(T.metric == "anchorWindow", {'subject','condition','value'});
        win = nan(height(T), 1);
        for i = 1:height(W), win(T.subject == W.subject(i) & T.condition == W.condition(i)) = W.value(i); end
        T = T(isfinite(win), :);  win = win(isfinite(win));
        T.condition = "w" + string(win);  T.sweep = repmat(string(nmS{k}), height(T), 1);
        parts{k} = T;
    end
    assert(all(abs(refW - refW(1)) < 1e-9), 'The sweeps have different reference windows (%s ms): their paired changes are not comparable.', ...
        strjoin(compose('%g', refW), ', '));
    % duplicates: later sweeps win; agreement of the paired alignment metrics
    al = ["repMismatch_e1","repMismatch_e2","residualLong","residualShort"];
    M = parts{end};  dup = table();
    for k = numel(parts)-1:-1:1
        T = parts{k};
        have = unique(M.subject + "|" + M.condition);
        isDup = ismember(T.subject + "|" + T.condition, have);
        D = T(isDup & ismember(T.metric, al) & T.condition ~= "w" + string(refW(1)), :);
        for i = 1:height(D)
            j = find(M.subject == D.subject(i) & M.condition == D.condition(i) & M.metric == D.metric(i) & M.region == D.region(i), 1);
            if isempty(j), continue, end
            dup = [dup; table(D.subject(i), D.condition(i), D.metric(i), D.region(i), D.sweep(i), M.sweep(j), ...
                abs(D.paired(i) - M.paired(j)), 'VariableNames', {'subject','window','metric','region','from','kept','absDiff'})]; %#ok<AGROW>
        end
        M = [M; T(~isDup, :)]; %#ok<AGROW>
    end
    [p, b] = fileparts(outFile);  if ~isempty(p) && ~isfolder(p), mkdir(p); end
    writetable(M, fullfile(p, [b '.csv']));
    if ~isempty(dup)
        writetable(dup, fullfile(p, [b '_duplicates.csv']));
        say('Windows in more than one sweep (%s): largest |difference| of the paired alignment metrics %.2g (median %.2g)\n', ...
            strjoin(unique(dup.window)', ', '), max(dup.absDiff), median(dup.absDiff));
    end
    sweepAnchorFigure(M, refW(1), opts.name, outFile);
    say('Wrote %s\n', outFile);
end
