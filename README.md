# PVInsight Modular Chatbot

The same Streamlit app and Qwen3.5 9B query engine can work with different PostgreSQL datasets. The HR profile is the default. The Projects profile is a fictional example with projects and milestones.

## Folder structure

| Folder | Contents |
| --- | --- |
| `frontend/` | Streamlit interface, branding, and browser history component |
| `backend/` | Question processing, query orchestration, timing, and history |
| `backend/connections/` | Local Ollama connection and model selection |
| `backend/prompts/` | Shared query instructions and one `domain.txt` per profile |
| `db/connection/` | PostgreSQL reader connection, SQL validation, and execution |
| `db/schema/` | Schema catalog loader and a folder for each dataset profile |

## Run with your existing HR database on Windows

1. Extract the ZIP into a new folder and copy your working `.env` from the old chatbot into the new root. If you are setting up from scratch, run `Copy-Item .env.example .env` and fill in the reader credentials.
2. Keep `CHATBOT_PROFILE=hr` or leave it unset. Your existing PostgreSQL database and Ollama installation can be reused. For local testing, use `CHATBOT_BIND_ADDRESS=127.0.0.1`. The existing `HR_BIND_ADDRESS` variable also works when `CHATBOT_BIND_ADDRESS` is unset.
3. Open PowerShell in the extracted project folder and run these commands. The Windows launcher creates a fresh Python environment if needed.

```powershell
.\Run_Qwen.cmd --check
.\Run_Qwen.cmd
```

The launcher prints the Streamlit URL. The model defaults to `qwen3.5:9b` and must be available in local Ollama. To carry over your HR conversation history, copy your own `chat_history_*.json` files into the new root or keep your configured `CHAT_HISTORY_PATH`. The new archive omits the original `.env`, Python environment, stored chats, and HR initializer with company records.

## Use your own project tables

Create matching folders under `backend/prompts/` and `db/schema/profiles/`. Start by copying the `projects` example to your own lowercase profile name.

| File | Supply this information |
| --- | --- |
| `backend/prompts/<profile>/domain.txt` | Business rules for interpreting questions, statuses, dates, names, and totals |
| `db/schema/profiles/<profile>/profile.json` | PostgreSQL schema and reader role, plus optional reference-label columns, display copy, and suggestions |
| `db/schema/profiles/<profile>/schema.json` | Allowed table names and their readable columns |
| `db/schema/profiles/<profile>/semantic_schema.json` | Table and column meanings, verified joins, and the questions those tables can answer |
| `db/schema/profiles/<profile>/schema.sql` | Optional provisioning SQL for a new database, applied separately by a database owner |

Use lowercase PostgreSQL identifiers. The runtime supports one PostgreSQL schema per profile. If your data spans schemas, expose approved views in the configured schema and list those views in both JSON catalogs. The table and column names in the two catalogs must match. The allowlist is used by the chatbot and the PostgreSQL reader role must have matching grants. Use a dedicated non-admin reader with schema usage and SELECT grants on the approved relations and columns.

In `.env`, set `CHATBOT_PROFILE` to the folder name and set `TAG_PG_DSN` to that database's reader connection. Restart the app and run `--check` to verify the profile, database, and table/column permissions before starting Streamlit. Refreshing the browser alone does not reload the profile. Each launch selects one profile.

### Run the bundled Projects example

In PostgreSQL SQL Shell, connect as your administrator. Create the sample reader and database, connect to the new database, and run the included SQL. Replace the example path with your extracted folder path.

```sql
CREATE ROLE pvinsight_project_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
\password pvinsight_project_reader
CREATE DATABASE pvinsight_projects;
GRANT CONNECT ON DATABASE pvinsight_projects TO pvinsight_project_reader;
\connect pvinsight_projects
\i 'C:/path/PVInsight_Modular_Chatbot/db/schema/profiles/projects/schema.sql'
```

Set these values in `.env` and use the same `Run_Qwen.cmd --check` and `Run_Qwen.cmd` commands.

```dotenv
CHATBOT_PROFILE=projects
TAG_PG_DSN="host=127.0.0.1 port=5432 dbname=pvinsight_projects user=pvinsight_project_reader password='REPLACE_WITH_READER_PASSWORD'"
```

Try “How many projects are in progress?” or “List milestones and their project names.”

## Create a fresh HR database when needed

Create the `pvinsight_hr` database and the unprivileged reader role in PostgreSQL SQL Shell. If these already exist, use your existing objects.

```sql
CREATE ROLE pvinsight_hr_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
\password pvinsight_hr_reader
CREATE DATABASE pvinsight_hr;
GRANT CONNECT ON DATABASE pvinsight_hr TO pvinsight_hr_reader;
```

With the HR profile active, pass your original initializer to the Windows launcher. The importer creates `hr_data`, loads the records, clears employee and candidate email and phone fields, and grants column-level reader access. It refuses to overwrite an existing `hr_data` schema.

```powershell
.\Run_Qwen.cmd --import --admin-dsn "host=127.0.0.1 port=5432 dbname=pvinsight_hr user=postgres" --initializer "C:\path\DbInitializer.cs"
```

### Optional fictional HR database

Create a separate `pvinsight_hr_demo` database and grant `CONNECT` to the same HR reader. Set its reader connection in `TAG_PG_DEMO_DSN` and run the following with the HR profile active.

```powershell
.\Run_Qwen.cmd --import --demo --admin-dsn "host=127.0.0.1 port=5432 dbname=pvinsight_hr_demo user=postgres"
.\Run_Qwen.cmd --demo --check
.\Run_Qwen.cmd --demo
```

The HR reader validates a database marker to distinguish company and fictional data.
