function T = aseSweepMotionDecide(allSubjDir, subjects, tag, motionFile, opts)
% aseSweepMotionDecide  Motion decision of one sweep condition for each subject, from the session's
% own anchor registration (calibration-sweep-plan.md, stage 1; called by aseSweep.sh).
%
%   T = aseSweepMotionDecide(allSubjDir, {'s1','s2'}, 'sw-s1-c1', 'units/c1.motion', 'resultFile', 'r.tsv')
%
% motionFile: key=value lines of the condition's motion settings (config key names, written by
% aseSweepPlan): motionThreshLow, motionJumpRule, motionJumpThresh, motionJumpTransMM,
% motionJumpRotRad, motionJumpAction, motionThreshHigh, motionHighAction, motionRepDropFrac,
% motionApplyInterp; optionally motionAnchorMaxDTE (the anchor window, ms).
% A window other than the session's (its decision's settings.anchorMaxDTE_ms) uses that window's own
% anchor registration in outDir, made by aseSweep.sh: ase_e1_mc_anchor_w<W>.frames (the anchor frames,
% 0-based, comma-separated), ase_e1_mc_anchor_mat_w<W>.aff12.1D and ase_e1_mc_anchor_w<W>.1D; the
% interpolated per-frame transforms go to ase_e1_mc_mat_w<W>.aff12.1D there (matFile), for the window's
% own corrected image set. The session's window uses the session's files, as before.
% Per subject, in <allSubjDir>/<subject>/<aseSubjDir>/<outDir>/ (aseSweep.sh: sweeps/<sweep>), it writes
% ase_frame_use_<tag>.1D and ase_motion_decision_<tag>.json. The session's anchors, their transforms and the anchor window come
% from its own decision file (asePreProcess.sh, motionMode=anchors); nothing of the session changes.
% A subject that cannot be decided (no anchors, no brain mask, ...) gets ok = 0 and a message.
%
% resultFile (TSV, for aseSweep.sh): subject, ok, decision, applied, nExcluded, repDropped, nEchos,
% raw (raw NIfTI per echo, comma-separated), matFile, baseFile, message, window (the anchor window when
% it is not the session's, else "-"); empty fields are written "-".
    arguments
        allSubjDir (1,:) char
        subjects
        tag (1,:) char
        motionFile (1,:) char
        opts.resultFile (1,:) char = ''
        opts.aseSubjDir (1,:) char = 'ase'
        opts.outDir (1,:) char = ''                         % relative to the session folder
        opts.hdrFileName (1,:) char = ''
        opts.baseName (1,:) char = ''
        opts.rawNii (1,:) char = ''
        opts.motionDecisionName (1,:) char = ''
        opts.motionAnchorMatName (1,:) char = ''
        opts.motionAnchorParName (1,:) char = ''
        opts.motionMatName (1,:) char = ''
    end
    % names not given: from the settings (hemoSessionName)
    if isempty(opts.hdrFileName), opts.hdrFileName = hemoSessionName('hdrFileName'); end
    if isempty(opts.baseName), opts.baseName = hemoSessionName('baseName'); end
    if isempty(opts.rawNii), opts.rawNii = hemoSessionName('rawNii'); end
    if isempty(opts.motionDecisionName), opts.motionDecisionName = hemoSessionName('motionDecisionName'); end
    if isempty(opts.motionAnchorMatName), opts.motionAnchorMatName = hemoSessionName('motionAnchorMatName'); end
    if isempty(opts.motionAnchorParName), opts.motionAnchorParName = hemoSessionName('motionAnchorParName'); end
    if isempty(opts.motionMatName), opts.motionMatName = hemoSessionName('motionMatName'); end
    if ischar(subjects) && isfile(subjects)                 % a subject list file
        L = strtrim(splitlines(fileread(subjects)));  subjects = L(strlength(L) > 0);
    end
    subjects = cellstr(string(subjects(:)));
    M = readKV(motionFile);
    num = @(k) str2double(M.(k));
    dset = {'threshLow', num('motionThreshLow'), 'jumpRule', M.motionJumpRule, 'jumpThresh', num('motionJumpThresh'), ...
        'jumpTransMM', num('motionJumpTransMM'), 'jumpRotRad', num('motionJumpRotRad'), 'jumpAction', M.motionJumpAction, ...
        'threshHigh', num('motionThreshHigh'), 'highAction', M.motionHighAction, 'repDropFrac', num('motionRepDropFrac'), ...
        'applyInterp', M.motionApplyInterp};

    n = numel(subjects);
    T = table(string(subjects), false(n,1), strings(n,1), strings(n,1), nan(n,1), strings(n,1), nan(n,1), ...
        strings(n,1), strings(n,1), strings(n,1), strings(n,1), strings(n,1), 'VariableNames', ...
        {'subject','ok','decision','applied','nExcluded','repDropped','nEchos','raw','matFile','baseFile','message','window'});
    for k = 1:n
        sd = fullfile(aseSessionRoot(allSubjDir, subjects{k}), opts.aseSubjDir);
        F = @(f) fullfile(sd, f);
        O = @(f) fullfile(sd, opts.outDir, f);                 % the sweep's files
        if ~isempty(opts.outDir) && ~isfolder(fullfile(sd, opts.outDir)), mkdir(fullfile(sd, opts.outDir)); end
        try
            need = {opts.hdrFileName, opts.baseName, opts.motionDecisionName, opts.motionAnchorMatName, ...
                opts.motionAnchorParName, opts.motionMatName};
            miss = need(~cellfun(@(f) isfile(F(f)), need));
            assert(isempty(miss), 'missing in %s: %s (preprocess with motionMode=anchors)', sd, strjoin(miss, ', '));
            J = jsondecode(fileread(F(opts.motionDecisionName)));
            assert(isfield(J, 'motionMode') && strcmp(J.motionMode, 'anchors'), 'the session was not motion corrected with anchors');
            mask = char(J.brainMask);
            assert(~isempty(mask) && ~startsWith(mask, '3dAutomask') && isfile(F(mask)), ...
                'no brain mask file recorded in the session decision (%s)', mask);
            % the anchor window: the session's registration, or this window's own (aseSweep.sh)
            sessW = J.settings.anchorMaxDTE_ms;  W = sessW;  win = "";
            if isfield(M, 'motionAnchorMaxDTE'), W = str2double(M.motionAnchorMaxDTE); end
            anchMat = F(opts.motionAnchorMatName);  anchPar = F(opts.motionAnchorParName);
            anchors = J.anchorFrames(:)';  mat = opts.motionMatName;  extra = {};
            if abs(W - sessW) > 1e-9
                win = string(M.motionAnchorMaxDTE);  ws = char(win);
                fr = O(['ase_e1_mc_anchor_w' ws '.frames']);
                anchMat = O(['ase_e1_mc_anchor_mat_w' ws '.aff12.1D']);  anchPar = O(['ase_e1_mc_anchor_w' ws '.1D']);
                miss = {fr, anchMat, anchPar};  miss = miss(~cellfun(@isfile, miss));
                assert(isempty(miss), 'anchor window %s ms: its registration is missing (aseSweep.sh makes it): %s', ...
                    ws, strjoin(miss, ', '));
                anchors = str2double(strsplit(strtrim(fileread(fr)), ','));
                assert(all(isfinite(anchors)), 'anchor window %s ms: unreadable anchor list %s', ws, fr);
                mat = fullfile(opts.outDir, ['ase_e1_mc_mat_w' ws '.aff12.1D']);
                extra = {'outMat', F(mat)};
            end
            R = aseMotionDecide('hdrFile', F(opts.hdrFileName), 'baseFile', F(opts.baseName), 'maskFile', F(mask), ...
                'maskLabel', mask, 'anchorMatFile', anchMat, 'anchorParFile', anchPar, ...
                'anchors', anchors, 'baseFrame', getfieldOr(J, 'baseFrame', 0), ...
                'anchorMaxDTE', W, dset{:}, ...
                'volregOpts', char(string(J.settings.volregOpts)), 'schema', 2, 'reason', ['sweep condition ' tag], ...
                'outUse', O(['ase_frame_use_' tag '.1D']), 'outDecision', O(['ase_motion_decision_' tag '.json']), extra{:});
            h = jsondecode(fileread(F(opts.hdrFileName)));
            e = h.echos;  if ~iscell(e), e = num2cell(e); end
            raw = cellfun(@(x) strrep(opts.rawNii, '%SERIES%', char(string(x.series))), e, 'UniformOutput', false);
            miss = raw(~cellfun(@(f) isfile(F(f)), raw));
            assert(isempty(miss), 'raw NIfTI missing in %s: %s', sd, strjoin(miss, ', '));
            T.ok(k) = true;  T.decision(k) = R.decision;  T.applied(k) = R.applied;
            T.nExcluded(k) = numel(R.excluded);  T.repDropped(k) = strjoin(string(R.repDropped), ' ');
            T.nEchos(k) = numel(raw);  T.raw(k) = strjoin(raw, ',');
            T.matFile(k) = mat;  T.baseFile(k) = opts.baseName;  T.window(k) = win;
        catch ME
            T.message(k) = string(strrep(ME.message, newline, ' '));
        end
    end
    if ~isempty(opts.resultFile)
        fid = fopen(opts.resultFile, 'w');  assert(fid > 0, 'Cannot write %s', opts.resultFile);
        fprintf(fid, 'subject\tok\tdecision\tapplied\tnExcluded\trepDropped\tnEchos\traw\tmatFile\tbaseFile\tmessage\twindow\n');
        d = @(x) dash(x);                                  % no empty fields: bash's read would merge them
        for k = 1:n
            fprintf(fid, '%s\t%d\t%s\t%s\t%g\t%s\t%g\t%s\t%s\t%s\t%s\t%s\n', T.subject(k), T.ok(k), d(T.decision(k)), ...
                d(T.applied(k)), T.nExcluded(k), d(T.repDropped(k)), T.nEchos(k), d(T.raw(k)), d(T.matFile(k)), ...
                d(T.baseFile(k)), d(strrep(T.message(k), sprintf('\t'), ' ')), d(T.window(k)));
        end
        fclose(fid);
    end
end

function x = dash(x)
    if strlength(x) == 0, x = "-"; end
end

function M = readKV(f)
    M = struct();
    L = strtrim(splitlines(fileread(f)));
    for i = 1:numel(L)
        if isempty(L{i}) || startsWith(L{i}, '#'), continue, end
        p = strsplit(L{i}, '=');
        M.(strtrim(p{1})) = strtrim(strjoin(p(2:end), '='));
    end
    need = {'motionThreshLow','motionJumpRule','motionJumpThresh','motionJumpTransMM','motionJumpRotRad', ...
        'motionJumpAction','motionThreshHigh','motionHighAction','motionRepDropFrac','motionApplyInterp'};
    miss = need(~isfield(M, need));
    assert(isempty(miss), '%s lacks: %s', f, strjoin(miss, ', '));
end

function v = getfieldOr(S, f, d)
    % S.f if present (decision files from before a field was recorded lack it), else d
    if isfield(S, f), v = S.(f); else, v = d; end
end
