function aseMatlab(entry, argsFile)
% aseMatlab  The MATLAB steps of asePreProcess.sh, behind one entry point: the bash pipeline writes
% the arguments to a JSON file and calls
%   aseMatlab('<entry>', '<args.json>')
% with matlab -batch, or as a compiled program (one program for every entry: no MATLAB license).
%
% Entries (the JSON fields are the named arguments of the function called, plus the ones listed):
%   motionDecide  aseMotionDecide(...); outR: .mat file for the result R (for motionReport),
%                 outResult: key=value text read back by the pipeline (decision, metric, frames)
%   motionReport  motionReport(sessDir, 'decision', R, ...); sessDir, decisionMat (the outR file)
%   motionCohort  motionCohortReport(allSubjDir, ...); allSubjDir
% Numeric lists are passed as row vectors and empty strings as 1x0 char (JSON loses both shapes).
    arguments
        entry (1,:) char
        argsFile (1,:) char
    end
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
        otherwise
            error('aseMatlab: unknown entry "%s" (motionDecide, motionReport, motionCohort).', entry);
    end
end

function [v, A] = take(A, f)
    assert(isfield(A, f), 'aseMatlab: argument "%s" missing.', f);
    v = A.(f);  A = rmfield(A, f);
end

function A = tidy(A)
    for f = fieldnames(A)'
        v = A.(f{1});
        if isnumeric(v) && isvector(v), A.(f{1}) = v(:)'; end
        if ischar(v) && isempty(v), A.(f{1}) = blanks(0); end
    end
end
