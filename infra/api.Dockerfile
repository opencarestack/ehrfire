FROM python:3.14-slim

WORKDIR /app
COPY packages/fhir-r5 /build/fhir-r5
COPY packages/ehrfire-core /build/ehrfire-core
COPY packages/security /build/security
COPY packages/rest-api /build/api
RUN python -m pip install --no-cache-dir /build/fhir-r5 /build/ehrfire-core /build/security "/build/api[standalone]" \
    && useradd --create-home --uid 10001 ehrfire
COPY apps/api/manage.py .
USER ehrfire

EXPOSE 8000
CMD ["gunicorn", "ehrfire_api.wsgi:application", "--bind", "0.0.0.0:8000", "--access-logfile", "/dev/null"]
