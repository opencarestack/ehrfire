FROM python:3.14-slim

WORKDIR /app
COPY pyproject.toml /build/workspace.toml
COPY packages/ehrfire-models /build/models
COPY packages/security /build/security
COPY packages/rest-api /build/api
RUN PYDANTIC_DJMODEL_REV="$(python -c 'import tomllib; print(tomllib.load(open("/build/workspace.toml", "rb"))["tool"]["poetry"]["group"]["workspace"]["dependencies"]["pydantic-djmodel"]["rev"])')" \
    && python -m pip install --no-cache-dir \
        "https://github.com/opencarestack/pydantic-djmodel/archive/${PYDANTIC_DJMODEL_REV}.tar.gz" \
        /build/models /build/security "/build/api[standalone]" \
    && useradd --create-home --uid 10001 ehrfire
COPY apps/api/manage.py .
USER ehrfire

EXPOSE 8000
CMD ["gunicorn", "ehrfire_api.wsgi:application", "--bind", "0.0.0.0:8000", "--access-logfile", "/dev/null"]
