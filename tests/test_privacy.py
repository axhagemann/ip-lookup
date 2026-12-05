"""Keep the promises in datenschutz.html / privacy.html deliverable by the code."""

import asyncio
import logging
from pathlib import Path

import httpx

import main  # noqa: F401  (imported for its logging setup)
import upcheck

ROOT = Path(__file__).resolve().parent.parent
POLICIES = [ROOT / "static" / name for name in ("datenschutz.html", "privacy.html")]
CONF = (ROOT / "nginx.docker.conf").read_text(encoding="utf-8")


def _https_block(server_name):
    for block in CONF.split("\nserver {")[1:]:
        if f"server_name {server_name};" in block and "8443 ssl;" in block:
            return block
    raise AssertionError(f"no HTTPS server block for {server_name}")


def test_httpx_does_not_log_checked_urls():
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING


def test_up_checker_is_rate_limited_wherever_it_is_reachable():
    assert "location /api/up {" in _https_block("alexander-hagemann.de")
    assert CONF.count("location /api/up {") == CONF.count("limit_req zone=upcheck")


def test_proxy_sets_client_ip_instead_of_trusting_the_client():
    for name in ("alexander-hagemann.de", "ip4.alexander-hagemann.de", "ip6.alexander-hagemann.de"):
        for location in _https_block(name).split("location ")[1:]:
            if "proxy_pass http://ipinfo;" in location:
                assert "proxy_set_header X-Forwarded-For $remote_addr;" in location, (name, location)


def test_policies_cover_the_up_checker():
    for path in POLICIES:
        assert "Is It Up?" in path.read_text(encoding="utf-8")


def test_rejected_up_check_url_is_not_logged(client, caplog):
    marker = "privacy-marker-7f3a"
    with caplog.at_level(logging.DEBUG):
        res = client.get("/api/up", params={"url": f"https://{marker}.spiegel.de:22/"})
    assert res.json()["stage"] == "input"
    assert all(marker not in record.getMessage() for record in caplog.records)


def test_policies_say_only_the_domain_is_requested():
    datenschutz, privacy = (path.read_text(encoding="utf-8") for path in POLICIES)
    assert "nur die Domain" in datenschutz
    assert "Only the domain is requested" in privacy


def test_entered_path_never_reaches_the_checked_site(monkeypatch):
    marker = "privacy-marker-9d2b"
    monkeypatch.setattr(upcheck, "_lookup", lambda host: ["1.1.1.1"])
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200)

    raw = f"spiegel.de/{marker}?q={marker}"
    result = asyncio.run(upcheck._run_check(raw, httpx.MockTransport(handler)))
    assert result["status"] == "up"
    assert seen and all(marker not in url for url in seen)


def test_www_only_redirects_to_the_apex():
    block = _https_block("www.alexander-hagemann.de")
    assert "return 301 https://alexander-hagemann.de$request_uri;" in block
    assert "proxy_pass" not in block and "location" not in block


def test_www_is_on_the_certificate_and_the_http_listener():
    bootstrap = (ROOT / "bootstrap.sh").read_text(encoding="utf-8")
    assert '-d "www.$DOMAIN"' in bootstrap
    assert "server_name alexander-hagemann.de www.alexander-hagemann.de;" in CONF
