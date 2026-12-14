function sweepFigureCheck(outFile, opts)
% sweepFigureCheck  Draw the calibration sweep figure (aseSweepCollect's sweep_metrics.png) from
% made-up values, to check how it renders on a machine (e.g. the cluster) without any fits.
%
%   matlab -batch "addpath('Scripts', genpath('matlab')); sweepFigureCheck('sweep_check.png')"
%
% Uses the real drawing code (aseSweepCollect with 'redraw') on a temporary sweep folder: 23 invented
% subjects, the 16 condition names of calibration/sweeps/s1-motion.json, random values. The title
% says the values are made up. Compare the result with the same command run locally.
    arguments
        outFile (1,:) char = 'sweep_check.png'
        opts.nSubjects (1,1) double = 23
        opts.seed (1,1) double = 1
    end
    here = fileparts(mfilename('fullpath'));
    addpath(genpath(fullfile(fileparts(here), 'matlab')));
    rng(opts.seed);
    conds = ["motionThreshLow-0_motionJumpThresh-0.3", "motionThreshLow-0_motionJumpThresh-0.5", ...
             "motionThreshLow-0_motionJumpThresh-0.75", "motionThreshLow-0_motionJumpThresh-1", ...
             "motionThreshLow-0.15_motionJumpThresh-0.3", "motionThreshLow-0.15_motionJumpThresh-0.5", ...
             "motionThreshLow-0.15_motionJumpThresh-0.75", "motionThreshLow-0.15_motionJumpThresh-1", ...
             "motionThreshLow-0.3_motionJumpThresh-0.3", "motionThreshLow-0.3_motionJumpThresh-0.5", ...
             "motionThreshLow-0.3_motionJumpThresh-0.75", "motionThreshLow-0.3_motionJumpThresh-1", ...
             "correct-low0", "correct-low0.15", "correct-low0.3", "anlab"];
    ref = conds(end-1);                                   % correct-low0.3: stands in for a reference
    subj = compose("subj%02d_000000", (1:opts.nSubjects)');
    panels = ["residualLong","brain","relative"; "residualShort","brain","relative"; ...
              "residualLong","csfBorder","relative"; "residualLong","inferior","relative"; ...
              "repMismatch_e1","brain","relative"; "gzEchoDiff","brain","difference"; ...
              "nExcluded","subject","absolute"; "roiAbsDiff_OEF","roi","absolute"];
    rows = {};
    for s = 1:numel(subj)
        for c = 1:numel(conds)
            isRef = conds(c) == ref;
            for p = 1:size(panels, 1)
                switch panels(p,3)
                    case "relative",   v = 0.03;  pr = ~isRef * (-0.06 + 0.04*randn);
                    case "difference", v = 3;     pr = ~isRef * (-0.3 + 0.5*randn);
                    otherwise
                        if panels(p,1) == "nExcluded", v = ~isRef * max(0, round(15*randn)); else, v = ~isRef * abs(0.004*randn); end
                        pr = v;
                end
                rows(end+1, :) = {subj(s), "subj", conds(c), panels(p,1), panels(p,2), v, pr, panels(p,3)}; %#ok<AGROW>
            end
        end
    end
    M = cell2table(rows, 'VariableNames', {'subject','site','condition','metric','region','value','paired','compare'});
    tmp = tempname;  sd = fullfile(tmp, 'sweeps', 'FIGURE-CHECK-made-up-values');
    mkdir(fullfile(sd, 'metrics'));
    fid = fopen(fullfile(sd, 'plan.tsv'), 'w');
    fprintf(fid, 'condition\ttag\tnSubjects\tfitOverrides\n');
    for c = 1:numel(conds), fprintf(fid, '%s\tsw-check-%s\t%d\t{}\n', conds(c), conds(c), numel(subj)); end
    fclose(fid);
    writetable(M, fullfile(sd, 'metrics', 'metrics.csv'));
    fid = fopen(fullfile(sd, 'metrics', 'reference.txt'), 'w');  fprintf(fid, '%s\n', ref);  fclose(fid);
    aseSweepCollect(sd, 'redraw', true, 'verbose', false);
    copyfile(fullfile(sd, 'metrics', 'sweep_metrics.png'), outFile);
    rmdir(tmp, 's');
    fprintf('wrote %s (made-up values)\n', outFile);
end
