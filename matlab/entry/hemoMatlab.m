function hemoMatlab(entry, argsFile)
% hemoMatlab  The MATLAB steps of asePreProcess.sh, behind one entry point: the bash pipeline writes
% the arguments to a JSON file and calls
%   hemoMatlab('<entry>', '<args.json>')
% with matlab -batch, or as a compiled program (one program for every entry: no MATLAB license).
%
% Entries (the JSON fields are the named arguments of the function called, plus the ones listed):
%   motionDecide  aseMotionDecide(...); outR: .mat file for the result R (for motionReport),
%                 outResult: key=value text read back by the pipeline (decision, metric, frames)
%   motionReport  motionReport(sessDir, 'decision', R, ...); sessDir, decisionMat (the outR file)
%   motionCohort  motionCohortReport(allSubjDir, ...); allSubjDir
%   fit           runASEFromConfig for each of jobs (aseFit.sh), each in its own try/catch; failFile:
%                 the run log, which gets "+<subject>" or "Failed <subject> (MATLAB error):" per job.
%                 A job: subject, index, n, B0, hdrFile, aseFiles (one per echo), runOutDir, outPref,
%                 cfgFile, overrides, segFiles, segLUTs, qualityMaskFiles, frameUseFile
%   sweepPlan     aseSweepPlan(specFile, ...); specFile, then its options (allSubjDir, config, infoFile,
%                 only, repo: aseSweep.sh passes repo, which a compiled build cannot find itself)
%   sweepMotionDecide  aseSweepMotionDecide(allSubjDir, subjects, tag, motionFile, ...)
%   sweepCollect  aseSweepCollect(sweep, ...); sweep (the sweep folder), then its options
%   sweepSensitivity  aseSweepSensitivity(sweep, ...); a sensitivity sweep's tables and figures
%   regionStats   regionTable for each of jobs (hemoRegionStats.sh; lib/hemoSources.py prepare), each in its
%                 own try/catch: subject, table, measureNames, measureFiles, labelFiles, luts; missing,
%                 normalized (rules) and normInfo (where the reference values are written, JSON)
% Numeric lists are passed as row vectors and empty strings as 1x0 char (JSON loses both shapes).
    arguments
        entry (1,:) char
        argsFile (1,:) char
    end
    %#function metricFrameUse metricResidualCommon metricRepMismatch metricZshim metricZshimInfo metricAnchorCoupling metricValues metricRoiChange
    % (aseSweepCollect's default metrics, function handles in an arguments block: named for mcc)
    n = str2double(getenv('SLURM_CPUS_PER_TASK'));          % a SLURM job: its cores, not the node's
    if isfinite(n) && n >= 1, maxNumCompThreads(n); end
    A = jsondecode(fileread(argsFile));
    A = tidy(A);
    switch entry
        case 'motionDecide'
            [outR, A] = take(A, 'outR');  [outResult, A] = take(A, 'outResult');
            nv = namedargs2cell(A);
            R = aseMotionDecide(nv{:});
            save(outR, 'R');
            L = @(v) strjoin(string(v(:)'), ',');
            fid = fopen(outResult, 'w');  assert(fid > 0, 'Cannot write %s', outResult);
            fprintf(fid, ['decision=%s\nmetric=%.4f\nworstFrame=%d\nnExcluded=%d\nexcluded=%s\n' ...
                'jumpFrames=%s\nhighFrames=%s\nrepDropped=%s\n'], R.decision, R.metric, R.worstFrame, ...
                numel(R.excluded), L(R.excluded), L(find(R.flagJump)-1), L(find(R.flagHigh)-1), L(R.repDropped));
            fclose(fid);
        case 'motionReport'
            [sessDir, A] = take(A, 'sessDir');  [decisionMat, A] = take(A, 'decisionMat');
            S = load(decisionMat, 'R');
            nv = namedargs2cell(A);
            motionReport(sessDir, 'decision', S.R, nv{:});
        case 'motionCohort'
            [root, A] = take(A, 'allSubjDir');
            nv = namedargs2cell(A);
            motionCohortReport(root, nv{:});
        case 'fit'
            [jobs, A] = take(A, 'jobs');  failFile = take(A, 'failFile');
            if isstruct(jobs), jobs = num2cell(jobs); end
            for k = 1:numel(jobs)
                fitOne(jobs{k}, failFile);
            end
        case 'sweepPlan'
            [specFile, A] = take(A, 'specFile');
            if isfield(A, 'only'), A.only = string(A.only); end   % one name arrives as char
            nv = namedargs2cell(A);
            aseSweepPlan(specFile, nv{:});
        case 'sweepMotionDecide'
            [root, A] = take(A, 'allSubjDir');  [subjects, A] = take(A, 'subjects');
            [tag, A] = take(A, 'tag');  [motionFile, A] = take(A, 'motionFile');
            nv = namedargs2cell(A);
            aseSweepMotionDecide(root, subjects, tag, motionFile, nv{:});
        case 'sweepCollect'
            [sweep, A] = take(A, 'sweep');
            nv = namedargs2cell(A);
            aseSweepCollect(sweep, nv{:});
        case 'sweepSensitivity'
            [sweep, A] = take(A, 'sweep');
            nv = namedargs2cell(A);
            aseSweepSensitivity(sweep, nv{:});
        case 'regionStats'
            jobs = take(A, 'jobs');
            if isstruct(jobs), jobs = num2cell(jobs); end
            nFail = 0;
            for k = 1:numel(jobs)
                J = jobs{k};
                try
                    miss = [];  norm = struct([]);
                    if isfield(J, 'missing'), miss = double(J.missing(:)'); end
                    if isfield(J, 'normalized') && ~isempty(J.normalized), norm = J.normalized; end
                    [~, info] = regionTable(string(J.measureNames), cellstr(J.measureFiles), cellstr(J.labelFiles), ...
                        cellstr(J.luts), J.table, 'missing', miss, 'normalized', norm);
                    if isfield(J, 'normInfo') && ~isempty(info)
                        fid = fopen(J.normInfo, 'w');  assert(fid > 0, 'Cannot write %s', J.normInfo);
                        fprintf(fid, '%s', jsonencode(info));  fclose(fid);
                    end
                    fprintf('%s: %s\n', J.subject, J.table);
                catch ME
                    nFail = nFail + 1;
                    fprintf(2, 'ERROR for %s: %s\n', J.subject, ME.message);
                end
            end
            if nFail > 0, fprintf(2, '%d of %d region table(s) failed.\n', nFail, numel(jobs)); end
        otherwise
            error('hemoMatlab: unknown entry "%s" (motionDecide, motionReport, motionCohort, fit, sweepPlan, sweepMotionDecide, sweepCollect, sweepSensitivity, regionStats).', entry);
    end
end

function fitOne(J, failFile)
    % one subject: runASEFromConfig, its outcome appended to the run log
    cells = @(v) reshape(cellstr(v(:)), 1, []);                 % a JSON list (or one string) -> row cell
    lst = @(v) cellsOrEmpty(v, cells);
    bm = '';  if isfield(J, 'brainMaskFile'), bm = J.brainMaskFile; end   % job files before 2026-12-08 lack it
    try
        runWithProgress(@() runASEFromConfig(J.B0, J.hdrFile, reshape(cellstr(J.aseFiles(:)), [], 1), J.runOutDir, ...
            'cfgFile', J.cfgFile, 'overrides', J.overrides, 'segFiles', lst(J.segFiles), 'segLUTs', lst(J.segLUTs), ...
            'qualityMaskFiles', lst(J.qualityMaskFiles), 'frameUseFile', J.frameUseFile, 'brainMaskFile', bm, 'outPref', J.outPref), ...
            J.subject, J.index, J.n);
        logLine(failFile, sprintf('+%s\n', J.subject));
    catch ME
        fprintf(2, 'ERROR for %s: %s\n', J.subject, ME.message);
        logLine(failFile, sprintf('Failed %s (MATLAB error):\n  - %s\n', J.subject, strrep(ME.message, newline, ' ')));
    end
end

function c = cellsOrEmpty(v, cells)
    if isempty(v), c = {}; else, c = cells(v); end
end

function logLine(f, txt)
    fid = fopen(f, 'at');
    if fid ~= -1, fprintf(fid, '%s', txt); fclose(fid); end
end

function [v, A] = take(A, f)
    assert(isfield(A, f), 'hemoMatlab: argument "%s" missing.', f);
    v = A.(f);  A = rmfield(A, f);
end

function A = tidy(A)
    for f = fieldnames(A)'
        v = A.(f{1});
        if isnumeric(v) && isvector(v), A.(f{1}) = v(:)'; end
        if ischar(v) && isempty(v), A.(f{1}) = blanks(0); end
    end
end
