FROM python:3.14-slim

WORKDIR /app
COPY packages/ehrfire-models /build/models
COPY packages/security /build/security
COPY packages/ehrfire-api /build/api
RUN python -m pip install --no-cache-dir /build/models /build/security "/build/api[standalone]" \
    && useradd --create-home --uid 10001 ehrfire
COPY manage.py .
USER ehrfire

EXPOSE 8000
CMD ["gunicorn", "ehrfire_api.wsgi:application", "--bind", "0.0.0.0:8000", "--access-logfile", "/dev/null"]
