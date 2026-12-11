function tests = test_aseSweepAnchorWindows
% aseSweepAnchorWindows: two sweeps with the same reference window joined by window; a window in both is
% taken from the later sweep and its agreement reported; different reference windows are refused.
    tests = functiontests(localfunctions);
end

function setupOnce(tc)
    root = fileparts(fileparts(mfilename('fullpath')));
    tc.applyFixture(matlab.unittest.fixtures.PathFixture(fullfile(root,'matlab'),'IncludingSubfolders',true));
    f = tc.applyFixture(matlab.unittest.fixtures.TemporaryFolderFixture);
    tc.TestData.dir = f.Folder;
    % sweep A: windows 8 (reference "correct"), 4, 13; sweep B: 8 (reference), 13, 22. Paired residual
    % change = (window - 8) / 100, except B's 13 ms, off by 0.001 (agreement check)
    makeSweep(fullfile(f.Folder, 'A'), [8 4 13], 0);
    makeSweep(fullfile(f.Folder, 'B'), [8 13 22], 0.001);
    makeSweep(fullfile(f.Folder, 'C'), [17 13], 0);                   % another reference window
end

function makeSweep(d, w, off13)
    mkdir(fullfile(d, 'metrics'));
    conds = ["correct", "w" + string(w(2:end))];
    rows = table();
    for s = ["s1","s2","s3"]
        for k = 1:numel(w)
            p = (w(k) - w(1)) / 100;  if w(k) == 13, p = p + off13; end
            rows = [rows; table(s, "x", conds(k), "anchorWindow", "subject", w(k), w(k), "absolute", ...
                'VariableNames', {'subject','site','condition','metric','region','value','paired','compare'})]; %#ok<AGROW>
            rows = [rows; table(s, "x", conds(k), "residualLong", "brain", 0.03, p, "relative", ...
                'VariableNames', {'subject','site','condition','metric','region','value','paired','compare'})]; %#ok<AGROW>
        end
    end
    writetable(rows, fullfile(d, 'metrics', 'metrics.csv'));
    fid = fopen(fullfile(d, 'metrics', 'reference.txt'), 'w');  fprintf(fid, 'correct\n');  fclose(fid);
end

function testJoinByWindow(tc)
    d = tc.TestData.dir;  out = fullfile(d, 'out', 'win.png');
    M = aseSweepAnchorWindows({fullfile(d,'A'), fullfile(d,'B')}, out, 'verbose', false);
    r = M(M.metric == "residualLong" & M.subject == "s1", :);
    tc.verifyEqual(sort(unique(r.condition))', sort(["w4","w8","w13","w22"]));
    tc.verifyEqual(r.paired(r.condition == "w13"), 0.05 + 0.001, 'AbsTol', 1e-12);   % from B, the later one
    tc.verifyEqual(r.sweep(r.condition == "w4"), "A");
    D = readtable(fullfile(d, 'out', 'win_duplicates.csv'), 'TextType', 'string');
    tc.verifyEqual(unique(D.window), "w13");
    tc.verifyEqual(max(D.absDiff), 0.001, 'AbsTol', 1e-12);
    tc.verifyTrue(isfile(out));
end

function testDifferentReferenceRefused(tc)
    d = tc.TestData.dir;
    tc.verifyError(@() aseSweepAnchorWindows({fullfile(d,'A'), fullfile(d,'C')}, fullfile(d, 'out', 'x.png'), 'verbose', false), ?MException);
end
