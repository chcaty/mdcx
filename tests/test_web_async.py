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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status, headers, body, expected",
    [
        (403, {"cf-mitigated": "challenge"}, "secret", "安全验证"),
        (403, {"server": "cloudflare"}, "Error <span>1005</span> secret", "1005"),
        (403, {"server": "CloudFront"}, "Request blocked. secret", "CloudFront"),
        (403, {"server": "CloudFront"}, "Sorry! This sites not available in your region. secret", "地区不可用"),
        (403, {}, "secret", "站点拒绝访问"),
        (200, {}, '<title>One moment, please...</title><div class="throbber spinner">secret</div>', "等待页"),
        (200, {}, "<title>Just a moment...</title><script>window._cf_chl_opt = {secret:1}</script>", "安全验证"),
    ],
)
async def test_denial_cause_without_page_content(monkeypatch, status, headers, body, expected):
    client = AsyncWebClient(timeout=1, retry=3)
    response = Mock(status_code=status, headers=headers, content=body.encode(), text=body)
    request = AsyncMock(return_value=response)
    monkeypatch.setattr(client.curl_session, "request", request)
    try:
        text, error = await client.get_text("https://example.org/")
        assert text is None and expected in error and "secret" not in error
        if status == 403:
            assert "HTTP 403" in error
        request.assert_awaited_once()
    finally:
        await client.curl_session.close()
