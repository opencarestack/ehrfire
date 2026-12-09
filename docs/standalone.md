# Standalone development

The reference API and the frontend shell use independent toolchains. Use
synthetic data and leave the default-deny backend in place.

## Python

Use Python 3.14 and Poetry. The included Conda environment runs Poetry directly
against the activated environment.

```sh
conda env create -f conda.yaml
conda activate ehrfire
poetry install --no-root
bash scripts/check-python.sh
```

The default database for local tests is SQLite. Set `EHRFIRE_TEST_DATABASE_URL`
and `EHRFIRE_SECURITY_TEST_DATABASE_URL` to a disposable PostgreSQL database to
exercise PostgreSQL-specific checks. For a local development server:

```sh
python manage.py migrate
python manage.py runserver 127.0.0.1:8001
```

New source checkouts default to `emrfire-development.sqlite3` in the repository
root. If only the previous `apps/api/emrfire-development.sqlite3` exists, the
standalone launcher still uses it. Set `EHRFIRE_DATABASE_URL` to select a database
explicitly.

Django app labels `emrfire_tenancy` and `emrfire_fhir_store`, SQL names, content
types and migration keys carry existing data identities. Rehearse upgrades in
a disposable environment before considering any retained database. See
[kernel operations](kernel-operations.md) and the [API limitations](api-contracts.md).

## Select R5 models

The standalone server reads comma-separated model names from its environment.
For example, to serve Patient and Encounter:

```sh
export EHRFIRE_R5_INCLUDE_MODELS=Patient,Encounter
```

To serve everything the API supports except Observation, leave the include
variable unset and set `EHRFIRE_R5_EXCLUDE_MODELS=Observation`. An explicitly
empty include variable selects no models. Docker Compose accepts the same
variables from the shell or the project's `.env` file.

Restart the server or recreate the API container after changing the settings.
`/fhir/R5/metadata` lists the enabled REST resources. The standalone server
uses the versioned record store. Hosts that also install the schema-derived
Django app can use the [same selection for its tables](../packages/ehrfire-models/README.md#select-r5-models).

## Frontend

Use Node 24 and pnpm 11.22. Run the API on localhost port 8001 for the frontend
development proxy.

```sh
pnpm install --frozen-lockfile
pnpm lint
pnpm typecheck
pnpm test
pnpm build
pnpm dev:web
```

Open [localhost:3100](http://localhost:3100). The shell checks public R5 metadata.
Set `VITE_EHRFIRE_BRAND_NAME` before building to customize the displayed name.

## Containers

Use a disposable Compose project and set a local, URL-safe
`POSTGRES_PASSWORD` in your shell or ignored `.env`. Apply migrations explicitly.

```sh
docker compose up -d --wait db
docker compose run --rm api python /app/manage.py migrate
docker compose up -d
curl --fail http://localhost:3100/fhir/R5/metadata
```

The web and API ports bind to loopback. The database stays on the Compose
network. `docker compose down` stops services and retains the development database.
