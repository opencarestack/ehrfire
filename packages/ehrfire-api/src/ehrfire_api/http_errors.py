"""Fixed infrastructure failures use the API-owned OperationOutcome shape."""


def security_error(code):
    return {
        "resourceType": "OperationOutcome",
        "issue": [
            {
                "severity": "error",
                "code": "throttled" if code == "request_rate_limit" else "processing",
                "diagnostics": "Request unavailable",
            }
        ],
    }
