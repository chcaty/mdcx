from unittest.mock import AsyncMock, Mock

import pytest
from curl_cffi.const import CurlECode
from curl_cffi.requests.exceptions import CertificateVerifyError, SSLError, Timeout

from mdcx.web_async import AsyncWebClient


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method, first_response, attempts",
    [
        ("GET", SSLError("TLS handshake", CurlECode.SSL_CONNECT_ERROR), 2),
        ("GET", Timeout("timeout"), 2),
        ("GET", CertificateVerifyError("invalid certificate", CurlECode.PEER_FAILED_VERIFICATION), 1),
        ("GET", Mock(status_code=403), 1),
        ("GET", Mock(status_code=404), 1),
        ("POST", Timeout("timeout"), 1),
    ],
)
async def test_retry_transient_read_errors(monkeypatch, method, first_response, attempts):
    sleep = AsyncMock()
    monkeypatch.setattr("mdcx.web_async.asyncio.sleep", sleep)
    client = AsyncWebClient(timeout=1, retry=2)
    success = Mock(status_code=200)
    request = AsyncMock(side_effect=[first_response, success])
    monkeypatch.setattr(client.curl_session, "request", request)
    try:
        response, error = await client.request(method, "https://example.org/")
        assert request.await_count == attempts
        assert sleep.await_count == attempts - 1
        if attempts == 2:
            assert response is success and error == ""
        else:
            assert response is None and error
    finally:
        await client.curl_session.close()
