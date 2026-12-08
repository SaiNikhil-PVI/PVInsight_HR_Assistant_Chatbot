-- Run in a new sample database as its owner, after creating pvinsight_project_reader.
BEGIN;

CREATE SCHEMA project_data;
REVOKE ALL ON SCHEMA project_data FROM PUBLIC;

CREATE TABLE project_data.projects (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_name text NOT NULL,
    status text NOT NULL CHECK (status IN ('Planned', 'In Progress', 'Complete'))
);

CREATE TABLE project_data.milestones (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id integer NOT NULL REFERENCES project_data.projects(id),
    milestone_name text NOT NULL,
    due_date date NOT NULL,
    completed_date date
);

INSERT INTO project_data.projects (project_name, status)
VALUES ('Sample Solar Design', 'In Progress'), ('Sample Substation Design', 'Planned');

INSERT INTO project_data.milestones (project_id, milestone_name, due_date)
SELECT id, 'Design review', current_date + 7
FROM project_data.projects
WHERE project_name = 'Sample Solar Design';

GRANT USAGE ON SCHEMA project_data TO pvinsight_project_reader;
GRANT SELECT (id, project_name, status) ON project_data.projects TO pvinsight_project_reader;
GRANT SELECT (id, project_id, milestone_name, due_date, completed_date)
    ON project_data.milestones TO pvinsight_project_reader;

COMMIT;
