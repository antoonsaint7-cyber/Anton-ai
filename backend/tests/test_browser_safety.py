import pytest

from app.browser import BrowserInputError, validate_http_url


def test_accepts_https_public_ip():
    assert validate_http_url("https://8.8.8.8") == "https://8.8.8.8"


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "file:///etc/passwd",
        "http://localhost",
        "http://127.0.0.1",
        "http://192.168.1.10",
    ],
)
def test_rejects_unsafe_or_non_http_urls(url):
    with pytest.raises(BrowserInputError):
        validate_http_url(url)
