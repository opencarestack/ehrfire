import io
import logging
import time
from unittest.mock import Mock, patch

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test import Client, RequestFactory, override_settings
from ehrfire_security.checks import deployment_checks
from ehrfire_security.config import configuration
from ehrfire_security.logging import SafeHTTPFilter
from ehrfire_security.middleware import SafetyMiddleware
from ehrfire_security.models import SessionTermination
from ehrfire_security.sessions import SESSION_KEY, terminate_sessions

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def clear_counters():
    cache.clear()


def test_rate_bound_no_tenant_or_forwarded_header_bypass_and_no_raw_key_data():
    client = Client()
    with patch.object(cache, "add", wraps=cache.add) as add:
        for i in range(3):
            assert (
                client.get(
                    "/probe/",
                    HTTP_X_FORWARDED_FOR=f"untrusted-{i}",
                    HTTP_X_EHRFIRE_TENANT_ID=str(i),
                ).status_code
                == 200
            )
        denied = client.get(
            "/probe/", HTTP_X_FORWARDED_FOR="different", HTTP_X_EHRFIRE_TENANT_ID="different"
        )
    assert denied.status_code == 429
    assert denied["Retry-After"] == "60"
    for call in add.call_args_list:
        assert call.args[0].startswith("security:v1:")
        assert "untrusted" not in call.args[0] and "127.0.0.1" not in call.args[0]


def test_rate_counters_are_service_separated_and_cache_failure_denies():
    client = Client()
    for _ in range(3):
        assert client.get("/probe/").status_code == 200
    with override_settings(
        EHRFIRE_SECURITY={"service_id": "another-service", "requests_per_window": 3}
    ):
        assert Client().get("/probe/").status_code == 200
    with patch.object(cache, "add", side_effect=RuntimeError("credential bearing detail")):
        response = Client().get("/probe/")
    assert response.status_code == 503 and b"credential" not in response.content


@pytest.mark.parametrize(
    "length,status", [("-1", 400), ("invalid", 400), ("99999999999999", 413), ("1048577", 413)]
)
def test_declared_body_bounds_fail_before_read_or_view(length, status):
    request = RequestFactory().post("/probe/", b"", content_type="application/json")
    request.META["CONTENT_LENGTH"] = length
    response = SafetyMiddleware(Mock(side_effect=AssertionError("view must not run")))(request)
    assert response.status_code == status


def test_actual_stream_bounds_reject_lying_length_and_normal_body_is_rewindable():
    request = RequestFactory().post("/probe/", b"", content_type="application/json")
    request._stream = io.BytesIO(b"x" * 1_048_577)
    response = SafetyMiddleware(Mock(side_effect=AssertionError("view must not run")))(request)
    assert response.status_code == 413
    response = Client().post("/probe/", b"synthetic", content_type="application/json")
    assert response.json()["size"] == 9
    assert response["Cache-Control"] == "no-store" and response["Referrer-Policy"] == "no-referrer"
    assert "Cookie" in response["Vary"]


def test_request_target_limit_and_error_headers():
    response = Client().get("/probe/?value=" + "x" * 5000)
    assert response.status_code == 414
    assert response["Cache-Control"] == "no-store"
    assert len(response["X-Correlation-ID"]) == 36


def authenticated():
    user = get_user_model().objects.create_user(username="synthetic")
    client = Client()
    client.force_login(user)
    return user, client


def test_sessions_have_absolute_age_and_termination_does_not_erase_history():
    user, client = authenticated()
    assert client.get("/probe/").status_code == 200
    event = terminate_sessions(user_id=user.pk, reason="incident")
    assert len(event.generation_hash) == 64
    response = client.get("/probe/")
    assert response.status_code == 401
    assert SessionTermination.objects.count() == 1
    client.force_login(user)
    assert client.get("/probe/").status_code == 200
    session = client.session
    value = session[SESSION_KEY]
    value["issued_at"] = int(time.time()) - 901
    session[SESSION_KEY] = value
    session.save()
    assert client.get("/probe/").status_code == 401


@pytest.mark.parametrize("failure", ["foreign_service", "missing", "future", "old_generation"])
def test_session_binding_never_transfers_between_services(failure):
    _, client = authenticated()
    session = client.session
    value = session[SESSION_KEY]
    if failure == "foreign_service":
        value["service_id"] = "other-service"
    if failure == "missing":
        value = {}
    if failure == "future":
        value["issued_at"] = int(time.time()) + 60
    if failure == "old_generation":
        value["generation"] = "not-current"
    session[SESSION_KEY] = value
    session.save()
    assert client.get("/probe/").status_code == 401


def test_session_database_failure_denies_instead_of_trusting_cookie():
    _, client = authenticated()
    with patch(
        "ehrfire_security.middleware.session_is_current", side_effect=RuntimeError("secret")
    ):
        response = client.get("/probe/")
    assert response.status_code == 503 and b"secret" not in response.content


def test_session_termination_evidence_is_immutable():
    user, _ = authenticated()
    event = terminate_sessions(user_id=user.pk, reason="manual")
    with pytest.raises(TypeError):
        event.delete()
    with pytest.raises(TypeError):
        SessionTermination.objects.update(reason="incident")
    with pytest.raises(ValueError):
        terminate_sessions(user_id=user.pk, reason="unreviewed-free-text")


def test_http_logging_removes_payload_extras_and_exception_trace():
    record = logging.LogRecord(
        "django.request",
        logging.ERROR,
        __file__,
        1,
        "private %s",
        ("payload",),
        (RuntimeError, RuntimeError("secret"), None),
    )
    record.request = object()
    record.url = "/patient/private-name?secret"
    record.headers = {"Authorization": "secret"}
    record.status_code = 403
    record.correlation_id = "private-content"
    SafeHTTPFilter().filter(record)
    assert record.getMessage() == "HTTP response status=403"
    assert record.exc_info is None and record.correlation_id == "-"
    assert not {"headers", "request", "url"} & record.__dict__.keys()
    assert "private" not in repr(record.__dict__)


@pytest.mark.parametrize(
    "change",
    [
        {"service_id": ""},
        {"requests_per_window": 0},
        {"max_body_bytes": True},
        {"unknown": "field"},
    ],
)
def test_invalid_configuration_denies(change):
    with (
        override_settings(EHRFIRE_SECURITY={"service_id": "synthetic", **change}),
        pytest.raises(ImproperlyConfigured),
    ):
        configuration()


def test_deployment_checks_cannot_imply_identity_or_release_acceptance():
    with override_settings(
        APP_ENV="production",
        DEBUG=True,
        SECURE_SSL_REDIRECT=False,
        SESSION_COOKIE_SECURE=False,
        CSRF_COOKIE_SECURE=False,
        CSRF_TRUSTED_ORIGINS=["http://invalid"],
    ):
        errors = {error.id for error in deployment_checks(None)}
    assert {
        "ehrfire_security.E001",
        "ehrfire_security.E002",
        "ehrfire_security.E005",
        "ehrfire_security.E006",
        "ehrfire_security.E007",
        "ehrfire_security.E010",
    } <= errors


def test_unknown_environment_cannot_silently_skip_deployment_controls():
    for environment in ("prod", "", None):
        with override_settings(APP_ENV=environment), pytest.raises(ImproperlyConfigured):
            configuration()


def test_postgresql_session_evidence_guard():
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL trigger acceptance requires PostgreSQL")
    from django.db import DatabaseError, transaction

    user, _ = authenticated()
    event = terminate_sessions(user_id=user.pk, reason="incident")
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM ehrfire_security_sessiontermination WHERE id = %s", [event.pk])


@pytest.mark.parametrize(
    "options,location",
    [
        ({"ssl_cert_reqs": "none", "ssl_check_hostname": True}, "rediss://cache.invalid/0"),
        ({"ssl_cert_reqs": "required", "ssl_check_hostname": False}, "rediss://cache.invalid/0"),
        (
            {"ssl_cert_reqs": "required", "ssl_check_hostname": True},
            "rediss://cache.invalid/0?ssl_cert_reqs=none",
        ),
    ],
)
def test_tls_scheme_alone_does_not_prove_cache_certificate_verification(options, location):
    with override_settings(
        APP_ENV="production",
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.redis.RedisCache",
                "LOCATION": location,
                "OPTIONS": options,
            }
        },
    ):
        errors = {error.id for error in deployment_checks(None)}
    assert "ehrfire_security.E006" in errors


def test_authenticated_account_rate_does_not_reset_with_peer_address():
    _, client = authenticated()
    for number in range(3):
        assert client.get("/probe/", REMOTE_ADDR=f"192.0.2.{number}").status_code == 200
    assert client.get("/probe/", REMOTE_ADDR="192.0.2.200").status_code == 429


def test_browser_close_cookie_policy_preserves_absolute_server_lifetime():
    with override_settings(SESSION_EXPIRE_AT_BROWSER_CLOSE=True, SESSION_COOKIE_AGE=900):
        _, client = authenticated()
        session = client.session
        assert session.get_expire_at_browser_close()
        assert 899 <= session.get_expiry_age() <= 900
        assert SESSION_KEY in session


def test_composition_check_injection_is_reusable_but_never_an_approval_token():
    with override_settings(APP_ENV="production", EHRFIRE_SECURITY_DEPLOYMENT_CHECKS=(lambda: [],)):
        errors = {error.id for error in deployment_checks(None)}
    assert "ehrfire_security.E010" not in errors
    assert "ehrfire_security.E005" in errors  # Callback cannot erase infrastructure failures.
    with override_settings(
        APP_ENV="production", EHRFIRE_SECURITY_DEPLOYMENT_CHECKS=(lambda: True,)
    ):
        errors = deployment_checks(None)
    assert "ehrfire_security.E011" in {error.id for error in errors}
    failed = Mock(side_effect=RuntimeError("private identity credential"))
    with override_settings(APP_ENV="production", EHRFIRE_SECURITY_DEPLOYMENT_CHECKS=(failed,)):
        errors = deployment_checks(None)
    assert "private identity credential" not in str(errors)
    assert "ehrfire_security.E011" in {error.id for error in errors}
