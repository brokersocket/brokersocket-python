"""The hosted EA helpers, which send files to the upload service, source to the compile service and
fetch a compiled program: what each sends and to whom, what it returns, and that no service ever
gets the API key."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from email.message import Message
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest

from brokersocket import (
    APIConnectionError,
    APIError,
    AsyncBrokersocket,
    AuthenticationError,
    Brokersocket,
    BrokersocketError,
    InvalidRequest,
    NotFound,
    RateLimited,
    Unavailable,
)
from brokersocket.types import EaCompileUrl, EaFileToUpload, EaSourceFile

from .fakes import API_KEY, Call, CutShort, answer_lost, respond, run, scripted

ACCOUNT = "acc_0195f1e2a3b47c8d9e0f1a2b3c4d5e6f"
UPLOAD_URL = "https://uploads.example.com"
COMPILE_URL = "https://compile.example.com/v1/compile"
DOWNLOAD_URL = "https://compile.example.com/d/download-secret"
PROGRAM = b"MZ\x00\xff\xfe program"
INDICATOR = b"MZ\x80 indicator"

both = pytest.mark.parametrize("flavour", ["sync", "async"])

FILES: list[EaFileToUpload] = [
    {"name": "Grid.ex5", "kind": "expert", "content": PROGRAM},
    {"name": "Trend.ex5", "kind": "indicator", "content": INDICATOR},
]
SOURCES: list[EaSourceFile] = [{"name": "Experts/TrendBot.mq5", "content": b"void OnTick() {}"}]
GRANT: EaCompileUrl = {
    "compile_url": COMPILE_URL,
    "grant": "compile-grant",
    "platform": "mt5",
    "entry_file": None,
    "expires_at": "2026-12-27T04:15:00Z",
}
COMPILED = {
    "status": "compiled",
    "file": "TrendBot.ex5",
    "entry_file": "Experts/TrendBot.mq5",
    "errors": 0,
    "warnings": 0,
    "diagnostics": [],
    "compile_ms": 1240,
    "dll_import": False,
    "size": len(PROGRAM),
    "sha256": hashlib.sha256(PROGRAM).hexdigest(),
    "download_url": DOWNLOAD_URL,
    "expires_at": "2026-12-27T04:15:00Z",
}


def grants(url: str = UPLOAD_URL, names: tuple[str, ...] = ("Grid.ex5", "Trend.ex5")) -> Any:
    return {
        "upload": "0195f1e2-a3b4-7c8d-9e0f-1a2b3c4d5e6f",
        "url": url,
        "expires_at": "2026-12-27T04:30:00Z",
        "files": [{"name": name, "grant": f"grant-for-{name}"} for name in names],
    }


def clean(content: bytes) -> Any:
    return {"status": "clean", "sha256": hashlib.sha256(content).hexdigest()}


def refused(code: str, **more: Any) -> Any:
    return {"error": code, "message": "Refused.", **more}


@both
def test_upload_files_sends_each_file_with_its_own_grant(flavour: str) -> None:
    clients = scripted(
        respond(200, grants()), respond(200, clean(PROGRAM)), respond(200, clean(INDICATOR))
    )

    outcome = run(lambda c: c.hosted_eas.upload_files(ACCOUNT, FILES), clients, flavour)

    refs = [
        {"name": "Grid.ex5", "size": len(PROGRAM), "sha256": clean(PROGRAM)["sha256"]},
        {"name": "Trend.ex5", "size": len(INDICATOR), "sha256": clean(INDICATOR)["sha256"]},
    ]
    assert outcome == {
        "upload": grants()["upload"],
        "expires_at": grants()["expires_at"],
        "files": refs,
        "scans": [clean(PROGRAM), clean(INDICATOR)],
    }
    asked, first, second = clients.transport.requests
    assert asked.url.path == f"/v1/ea/accounts/{ACCOUNT}/uploads"
    assert json.loads(asked.content) == {
        "files": [{**refs[0], "kind": "expert"}, {**refs[1], "kind": "indicator"}]
    }
    for request, name in ((first, "Grid.ex5"), (second, "Trend.ex5")):
        assert (request.method, str(request.url)) == ("PUT", f"{UPLOAD_URL}/v1/files")
        assert request.headers["Authorization"] == f"Bearer grant-for-{name}"
        assert request.headers["Content-Type"] == "application/octet-stream"


@both
def test_a_refused_file_stops_the_upload(flavour: str) -> None:
    clients = scripted(respond(200, grants()), respond(422, refused("malware")))

    with pytest.raises(InvalidRequest) as caught:
        run(lambda c: c.hosted_eas.upload_files(ACCOUNT, FILES), clients, flavour)

    assert caught.value.code == "malware"
    assert len(clients.transport.requests) == 2, "the second file isn't sent"


@both
def test_compile_asks_for_a_grant_for_the_platform(flavour: str) -> None:
    clients = scripted(respond(200, GRANT), respond(200, COMPILED))

    outcome = run(
        lambda c: c.hosted_eas.compile(SOURCES, platform="mt5", timeout=70), clients, flavour
    )

    assert outcome == COMPILED
    asked, sent = clients.transport.requests
    assert asked.url.path == "/v1/ea/compile-url"
    assert json.loads(asked.content) == {"platform": "mt5"}
    assert (sent.method, str(sent.url)) == ("POST", COMPILE_URL)
    assert sent.headers["Authorization"] == "Bearer compile-grant"
    for request in (asked, sent):
        assert request.extensions["timeout"] == httpx.Timeout(70).as_dict()


@both
def test_source_with_errors_is_an_answer_and_a_grant_is_reused(flavour: str) -> None:
    failed = {
        "status": "failed",
        "entry_file": "Experts/TrendBot.mq5",
        "errors": 1,
        "warnings": 0,
        "diagnostics": [
            {
                "file": "Experts/TrendBot.mq5",
                "line": None,
                "column": None,
                "severity": "error",
                "code": 161,
                "message": "unexpected end of program",
            }
        ],
        "compile_ms": 900,
    }
    clients = scripted(respond(200, failed))

    assert run(lambda c: c.hosted_eas.compile(SOURCES, grant=GRANT), clients, flavour) == failed
    (request,) = clients.transport.requests
    assert str(request.url) == COMPILE_URL
    assert request.extensions["timeout"] == httpx.Timeout(95).as_dict()


def test_a_source_with_several_programs_lists_them() -> None:
    body = refused("entry_required", entries=["A.mq5", "B.mq5"])
    clients = scripted(respond(422, body))

    with pytest.raises(InvalidRequest) as caught:
        clients.sync().hosted_eas.compile(SOURCES, grant=GRANT)

    assert caught.value.body["entries"] == ["A.mq5", "B.mq5"]


COMPILE: Call = lambda c: c.hosted_eas.compile(SOURCES, grant=GRANT)  # noqa: E731
UPLOAD: Call = lambda c: c.hosted_eas.upload_files(ACCOUNT, FILES[:1])  # noqa: E731


@both
@pytest.mark.parametrize(
    ("call", "status", "code", "raised"),
    [
        (COMPILE, 401, "invalid_grant", AuthenticationError),
        (COMPILE, 401, "expired_grant", AuthenticationError),
        (COMPILE, 429, "busy", RateLimited),
        (COMPILE, 503, "compiler_unavailable", Unavailable),
        (COMPILE, 400, "bad_request", InvalidRequest),
        (COMPILE, 413, "too_large", InvalidRequest),
        (COMPILE, 422, "bad_source", InvalidRequest),
        (COMPILE, 422, "entry_not_found", InvalidRequest),
        (COMPILE, 422, "compile_timeout", InvalidRequest),
        (UPLOAD, 503, "busy", RateLimited),
        (UPLOAD, 503, "scanner_unavailable", Unavailable),
        (UPLOAD, 411, "too_large", InvalidRequest),
        (UPLOAD, 422, "file_mismatch", InvalidRequest),
        (UPLOAD, 422, "bad_name", InvalidRequest),
        (UPLOAD, 422, "not_a_program", InvalidRequest),
        (UPLOAD, 422, "dll_import", InvalidRequest),
        (UPLOAD, 422, "not_text", InvalidRequest),
        (UPLOAD, 403, "forbidden", APIError),
    ],
)
def test_a_service_refusal_raises_its_exception_and_is_not_repeated(
    call: Call, status: int, code: str, raised: type[APIError], flavour: str
) -> None:
    refusal = respond(status, refused(code), headers={"Retry-After": "5"})
    before = [respond(200, grants(names=("Grid.ex5",)))] if call is UPLOAD else []
    clients = scripted(*before, refusal)

    with pytest.raises(APIError) as caught:
        run(call, clients, flavour, max_retries=5)

    assert type(caught.value) is raised
    assert (caught.value.status, caught.value.code) == (status, code)
    if isinstance(caught.value, RateLimited):
        assert caught.value.retry_after == 5
    assert clients.clock.sleeps == []


@pytest.mark.parametrize("call", [COMPILE, UPLOAD])
def test_a_compile_or_upload_whose_answer_is_lost_is_not_repeated(call: Call) -> None:
    before = [respond(200, grants(names=("Grid.ex5",)))] if call is UPLOAD else []
    clients = scripted(*before, answer_lost())

    with pytest.raises(APIConnectionError):
        call(clients.sync(max_retries=5))

    assert clients.clock.sleeps == []


@both
@pytest.mark.parametrize(
    "first",
    [
        lambda: respond(503, text="unavailable"),
        answer_lost,
        lambda: httpx.Response(200, stream=CutShort()),
    ],
)
def test_a_download_is_a_read_with_no_credential(first: Any, flavour: str) -> None:
    clients = scripted(first(), httpx.Response(200, content=PROGRAM))
    # A user and password in the URL would otherwise become an Authorization header.
    url = DOWNLOAD_URL.replace("https://", "https://user:pass@")

    assert run(lambda c: c.hosted_eas.download_compiled(url), clients, flavour) == PROGRAM
    for request in clients.transport.requests:
        assert (request.method, request.url.path) == ("GET", "/d/download-secret")
        assert "Authorization" not in request.headers


@both
def test_an_expired_download_is_not_found(flavour: str) -> None:
    clients = scripted(respond(404, refused("not_found")))

    with pytest.raises(NotFound):
        run(lambda c: c.hosted_eas.download_compiled(DOWNLOAD_URL), clients, flavour)


@both
def test_a_redirected_download_is_not_followed(flavour: str) -> None:
    moved = respond(302, text="", headers={"Location": "https://elsewhere.example.com/x"})
    clients = scripted(moved)

    with pytest.raises(APIError) as caught:
        run(lambda c: c.hosted_eas.download_compiled(DOWNLOAD_URL, max_retries=0), clients, flavour)

    assert caught.value.status == 302
    assert len(clients.transport.requests) == 1


SECRET = "s3cret"


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.hosted_eas.upload_files(ACCOUNT, []),
        lambda c: c.hosted_eas.upload_files(
            ACCOUNT, [{"name": "a.csv", "kind": "data_file", "content": SECRET}]
        ),
        lambda c: c.hosted_eas.compile([], platform="mt5"),
        lambda c: c.hosted_eas.compile(SOURCES),
        lambda c: c.hosted_eas.compile(SOURCES, platform="mt5", grant=GRANT),
        lambda c: c.hosted_eas.compile([{"name": "A.mq5", "content": SECRET}], platform="mt5"),
        lambda c: c.hosted_eas.compile([{"name": "", "content": b""}], platform="mt5"),
        lambda c: c.hosted_eas.compile(SOURCES, grant=SECRET),
        lambda c: c.hosted_eas.compile(SOURCES, grant={**GRANT, "compile_url": f"/{SECRET}"}),
        lambda c: c.hosted_eas.download_compiled(f"ftp://example.com/{SECRET}"),
        lambda c: c.hosted_eas.download_compiled(f"https://example.com:{SECRET}/"),
        lambda c: c.hosted_eas.download_compiled(f"https:///{SECRET}"),
        lambda c: c.hosted_eas.download_compiled(f"/d/{SECRET}"),
        lambda c: c.hosted_eas.download_compiled(SECRET.encode()),
        lambda c: c.hosted_eas.download_compiled(None),
    ],
)
@both
def test_bad_arguments_send_nothing_and_are_not_echoed(call: Call, flavour: str) -> None:
    clients = scripted()

    with pytest.raises(ValueError) as caught:
        run(call, clients, flavour)

    assert SECRET not in str(caught.value)
    assert clients.transport.requests == []


@both
@pytest.mark.parametrize("value", [f"{SECRET}\n", f"{SECRET} x", "", None])
def test_a_grant_a_header_cant_carry_is_refused_without_echoing_it(
    value: Any, flavour: str
) -> None:
    clients = scripted()

    with pytest.raises(BrokersocketError) as caught:
        run(
            lambda c: c.hosted_eas.compile(SOURCES, grant={**GRANT, "grant": value}),
            clients,
            flavour,
        )

    assert type(caught.value) is BrokersocketError
    assert SECRET not in str(caught.value)
    assert clients.transport.requests == []


# Over a real socket: what the services receive, byte for byte.


@dataclass
class Received:
    method: str
    path: str
    headers: Message
    body: bytes


@dataclass
class Services:
    """The API, the upload service and the compile service on one local port."""

    url: str = ""
    received: list[Received] = field(default_factory=list[Received])

    def answer(self, request: Received) -> bytes:
        if request.path.startswith(f"/v1/ea/accounts/{ACCOUNT}/uploads"):
            names = tuple(file["name"] for file in json.loads(request.body)["files"])
            return json.dumps(grants(self.url, names)).encode()
        if request.path.startswith("/v1/ea/compile-url"):
            return json.dumps({**GRANT, "compile_url": f"{self.url}/v1/compile"}).encode()
        if request.path == "/v1/files":
            return json.dumps(clean(request.body)).encode()
        if request.path == "/v1/compile":
            return json.dumps({**COMPILED, "download_url": f"{self.url}/d/token"}).encode()
        assert request.path == "/d/token", request.path
        return PROGRAM


@pytest.fixture
def services() -> Iterator[Services]:
    state = Services()

    class Handler(BaseHTTPRequestHandler):
        def handle_any(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            request = Received(self.command, self.path, self.headers, body)
            state.received.append(request)
            content = state.answer(request)
            self.send_response(200)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        do_GET = do_POST = do_PUT = handle_any

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.url = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    yield state
    server.shutdown()
    thread.join()
    server.server_close()


def call_over_http(call: Call, services: Services, flavour: str) -> Any:
    """Make the call with a caller's own httpx client, whose defaults must reach no service."""
    defaults: dict[str, Any] = {
        "headers": {"X-Caller": "caller-header", "Authorization": "Bearer caller-token"},
        "params": {"caller": "caller-param"},
        "cookies": {"caller": "caller-cookie"},
        "auth": ("caller-user", "caller-password"),
    }
    if flavour == "sync":
        with httpx.Client(**defaults) as http:
            return call(Brokersocket(API_KEY, base_url=services.url, http_client=http))

    async def go() -> Any:
        async with httpx.AsyncClient(**defaults) as http:
            outcome = call(AsyncBrokersocket(API_KEY, base_url=services.url, http_client=http))
            return await outcome if inspect.isawaitable(outcome) else outcome

    return asyncio.run(go())


def check_only_the_grant(request: Received, grant: str | None) -> None:
    assert request.headers.get_all("Authorization") == (grant and [f"Bearer {grant}"])
    assert request.headers["User-Agent"].startswith("brokersocket-python/")
    assert "caller" not in str(request.headers).lower()
    assert request.headers["Cookie"] is None
    for private in (API_KEY, "caller"):
        assert private not in str(request.headers)
        assert private not in request.path
        assert private.encode() not in request.body


@both
def test_an_upload_carries_its_exact_length_and_only_its_grant(
    services: Services, flavour: str
) -> None:
    files: list[EaFileToUpload] = [
        {"name": "Grid.ex5", "kind": "expert", "content": bytes(range(256)) * 1024},
        {"name": "Empty.ex5", "kind": "indicator", "content": b""},
    ]

    call_over_http(lambda c: c.hosted_eas.upload_files(ACCOUNT, files), services, flavour)

    _, *sent = services.received
    assert [request.method for request in sent] == ["PUT", "PUT"]
    for request, file in zip(sent, files, strict=True):
        check_only_the_grant(request, f"grant-for-{file['name']}")
        assert request.body == file["content"]
        assert request.headers.get_all("Content-Length") == [str(len(file["content"]))]
        assert request.headers["Transfer-Encoding"] is None


@both
def test_a_compile_sends_a_form_with_each_relative_path_and_only_its_grant(
    services: Services, flavour: str
) -> None:
    sources: list[EaSourceFile] = [
        {"name": "Experts/TrendBot.mq5", "content": b"#include <Risk.mqh>\r\n\xff\xfe"},
        {"name": "Include/Risk.mqh", "content": b"// r\xc3\xa9sum\xc3\xa9"},
    ]

    outcome = call_over_http(
        lambda c: c.hosted_eas.compile(sources, platform="mt5", entry_file="Experts/TrendBot.mq5"),
        services,
        flavour,
    )

    assert outcome["status"] == "compiled"
    _, request = services.received
    check_only_the_grant(request, "compile-grant")
    assert request.headers["Content-Length"] == str(len(request.body))
    assert request.headers["Transfer-Encoding"] is None
    head = f"Content-Type: {request.headers['Content-Type']}\r\n\r\n".encode()
    form = BytesParser(policy=HTTP).parsebytes(head + request.body)
    parts = [
        (
            part.get_param("name", header="Content-Disposition"),
            part.get_filename(),
            part.get_payload(decode=True),
        )
        for part in form.iter_parts()
    ]
    assert sorted(parts, key=lambda part: str(part[0])) == [
        ("entry_file", None, b"Experts/TrendBot.mq5"),
        ("source", "Experts/TrendBot.mq5", sources[0]["content"]),
        ("source", "Include/Risk.mqh", sources[1]["content"]),
    ]


@both
def test_a_download_carries_no_credential_at_all(services: Services, flavour: str) -> None:
    url = f"{services.url}/d/token"

    outcome = call_over_http(lambda c: c.hosted_eas.download_compiled(url), services, flavour)

    assert outcome == PROGRAM
    (request,) = services.received
    check_only_the_grant(request, None)
