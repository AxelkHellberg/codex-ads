from __future__ import annotations

import codecs
import json
import os
from pathlib import Path
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest


TITLE = "Café — Élan"
DESCRIPTION = "L’été, déjà."
HEADING = "Crème brûlée"
PAGE = ('<title>' + TITLE + '</title><meta name="description" content="' +
        DESCRIPTION + '"><h1>' + HEADING + '</h1>')


@pytest.fixture
def html_server():
    response = {"body": b"", "content_type": "text/html"}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            if response["content_type"] is not None:
                self.send_header("Content-Type", response["content_type"])
            self.send_header("Content-Length", str(len(response["body"])))
            self.end_headers()
            self.wfile.write(response["body"])

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield response, f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join(timeout=5)


def run_installed_dna(tmp_path, url):
    executable = Path(sys.executable).parent / ("codex-ads.exe" if os.name == "nt" else "codex-ads")
    environment = dict(os.environ)
    environment.pop("PYTHONPATH", None)
    result = subprocess.run(
        [str(executable), "dna", "--url", url, "--output-dir", str(tmp_path / "out")],
        cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    profile = json.loads((tmp_path / "out" / "brand-profile.json").read_text(encoding="utf-8"))
    assert profile["brand_name"] == TITLE
    assert profile["description"] == DESCRIPTION
    assert profile["headline_themes"] == [HEADING]


@pytest.mark.parametrize("declaration", [
    '<meta charset="windows-1252">',
    "<META CHARSET=Windows-1252>",
    "<meta charset='cp1252' data-source='brand'>",
    '<meta http-equiv="Content-Type" content="text/html; charset=windows-1252">',
    '<meta content="text/html; charset=windows-1252" HTTP-EQUIV="content-type">',
])
def test_installed_dna_honors_early_html_charset(html_server, tmp_path, declaration):
    response, url = html_server
    response["body"] = (declaration + PAGE).encode("cp1252")

    run_installed_dna(tmp_path, url)


@pytest.mark.parametrize("content_type", [
    None,
    "text/html; charset=unknown-encoding",
    "text/html; charset=base64",
    "text/html; charset=undefined",
])
def test_installed_dna_uses_meta_when_http_charset_is_unavailable(html_server, tmp_path, content_type):
    response, url = html_server
    response.update(body=('<meta charset="windows-1252">' + PAGE).encode("cp1252"),
                    content_type=content_type)

    run_installed_dna(tmp_path, url)


def test_installed_dna_prefers_valid_http_charset_over_meta(html_server, tmp_path):
    response, url = html_server
    response.update(body=('<meta charset="utf-8">' + PAGE).encode("cp1252"),
                    content_type="text/html; charset=windows-1252")

    run_installed_dna(tmp_path, url)


@pytest.mark.parametrize(("bom", "encoding"), [
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
])
def test_installed_dna_prefers_bom_over_http_and_meta(html_server, tmp_path, bom, encoding):
    response, url = html_server
    response.update(body=bom + ('<meta charset="windows-1252">' + PAGE).encode(encoding),
                    content_type="text/html; charset=windows-1252")

    run_installed_dna(tmp_path, url)


@pytest.mark.parametrize("prefix", [
    '<!-- <meta charset="windows-1252"> -->',
    '<script>const text = \'<meta charset="windows-1252">\';</script>',
    '<meta content="text/html; charset=windows-1252">',
    '<meta http-equiv="refresh" content="text/html; charset=windows-1252">',
    '<meta charset="unknown-encoding">',
    '<meta charset="base64">',
    '<!--' + 'x' * 1024 + '--><meta charset="windows-1252">',
    ' ' * 1005 + '<meta charset="windows-1252">',
    '<meta charset="utf-16">',
])
def test_installed_dna_keeps_utf8_fallback_for_unusable_declarations(html_server, tmp_path, prefix):
    response, url = html_server
    response["body"] = (prefix + PAGE).encode("utf-8")

    run_installed_dna(tmp_path, url)


@pytest.mark.parametrize("charset", ["unknown-encoding", "base64", "undefined"])
def test_installed_dna_skips_unsupported_meta_before_valid_declaration(html_server, tmp_path, charset):
    response, url = html_server
    response["body"] = (f'<meta charset="{charset}"><meta charset="windows-1252">' + PAGE).encode("cp1252")

    run_installed_dna(tmp_path, url)
