function x = toNum(x)
% JSON bounds may hold "Inf" / "-Inf" strings (mixed arrays decode to cell)
    if iscell(x)
        x = cellfun(@(z) ifelse(ischar(z) || isstring(z), str2double(z), z), x);
    end
    x = double(x(:).');
end
