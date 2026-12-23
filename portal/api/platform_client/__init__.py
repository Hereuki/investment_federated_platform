"""platform_client: the ONLY module of the portal that calls out (docs/contracts/api/portal.md, 4.1).

    platform_client.keycloak   the Keycloak client: sign-in address, code swap, refresh, token
                               exchange, sign-out, public keys
    platform_client.ask        the typed client for ask-service: service assertion + the
                               person's exchanged token on every call

A test fails if any other module imports an HTTP client library (tests/test_static.py, PRT-15).
"""
