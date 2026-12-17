function d = aseSessionRoot(allSubjDir, id)
% aseSessionRoot  A session's folder: <allSubjDir>/sub-<subject>/ses-<session> for the ID sub-<subject>_ses-<session>
% (docs/sessions.md; lib/hemoSessions.py session_dir, lib/aseConfigLib.sh ase_session_root). Its modality
% folders (ase/, anat/, session_<source>/) are inside it. With no arguments but allSubjDir: every session ID
% under allSubjDir (a string column), from its sub-*/ses-* folders.
    arguments
        allSubjDir {mustBeTextScalar}
        id = []
    end
    if isempty(id)
        d = strings(0,1);
        subs = dir(fullfile(allSubjDir, 'sub-*'));
        for s = subs([subs.isdir]).'
            ses = dir(fullfile(allSubjDir, s.name, 'ses-*'));
            for t = ses([ses.isdir]).'
                d(end+1,1) = string(s.name) + "_" + string(t.name); %#ok<AGROW>
            end
        end
        return
    end
    tok = regexp(char(id), '^sub-([A-Za-z0-9]+)_ses-([A-Za-z0-9]+)$', 'tokens', 'once');
    assert(~isempty(tok), 'aseSessionRoot:id', '%s is not a session ID (sub-<subject>_ses-<session>).', char(id));
    d = fullfile(char(allSubjDir), ['sub-' tok{1}], ['ses-' tok{2}]);
    if isstring(id), d = string(d); end
end
