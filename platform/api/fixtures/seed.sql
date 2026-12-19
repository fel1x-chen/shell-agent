INSERT INTO projects (id) VALUES ('support'), ('research');

INSERT INTO project_members (project_id, user_id, role) VALUES
    ('support', 'alice', 'requester'),
    ('support', 'alice', 'reviewer'),
    ('support', 'bob', 'reviewer'),
    ('support', 'carol', 'reviewer'),
    ('support', 'auditor', 'auditor'),
    ('support', 'admin', 'administrator'),
    ('research', 'mallory', 'requester'),
    ('research', 'mallory', 'reviewer'),
    ('research', 'eve', 'reviewer'),
    ('research', 'research-auditor', 'auditor'),
    ('research', 'research-admin', 'administrator');

INSERT INTO workspaces (project_id, id, runner_id, snapshot_id) VALUES
    ('support', 'logs', 'linux-01', 'logs-17'),
    ('research', 'logs', 'linux-01', 'research-logs-1');
