function p = absPath(p)
% absPath  p as an absolute path: relative ones from the current folder, '.' and '..' segments and repeated
% separators removed. Text only: links are kept as given (not resolved), and the path need not exist.
% Plain MATLAB, so it works without Java (MATLAB on Apple silicon has none unless a JDK is installed).
% Empty stays empty; returns char.
    p = char(p);
    if isempty(p), return, end
    drive = regexp(p, '^[A-Za-z]:(?=[\\/]|$)', 'match', 'once');
    if isempty(drive) && ~startsWith(p, {'/', '\'})
        p = fullfile(pwd, p);
        drive = regexp(p, '^[A-Za-z]:(?=[\\/]|$)', 'match', 'once');
    end
    parts = regexp(p(numel(drive)+1:end), '[\\/]+', 'split');
    out = {};
    for k = 1:numel(parts)
        s = parts{k};
        if isempty(s) || strcmp(s, '.'), continue, end
        if strcmp(s, '..')
            if ~isempty(out), out(end) = []; end   % '..' above the root stays at the root
        else
            out{end+1} = s; %#ok<AGROW>
        end
    end
    p = [drive filesep strjoin(out, filesep)];
end
