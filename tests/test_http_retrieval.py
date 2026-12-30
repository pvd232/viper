"""Test saved HTTP requests, download implementations, and download records."""

import hashlib
import shutil
import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from pydantic import HttpUrl, ValidationError

from viper import config, http
from viper._file_identity import identify_path
from viper._progress import Reporter
from viper.artifact_values import (
    Readable,
    ResolvedSingleFileArtifact,
)
from viper.authoring import DownloadSpecDraft, _freeze_stage, download
from viper.config import ConfigTypeRef
from viper.execution._materialization import retrieve_download_inputs
from viper.http import (
    BuiltinHttpImplementationSpec,
    ExternalExecutableSpec,
    HttpRequestSpec,
    HttpRetrievalError,
    HttpRetrievalPolicy,
    ObservedHttpResponse,
    ResolvedHttpImplementation,
    ResolvedHttpRetrieval,
    WorkspaceHttpImplementationSpec,
    invoke_http,
    observe_aria2,
    resolve_http,
    validate_request_policy,
)
from viper.http import EnvSecretRef as EnvironmentSecretRef
from viper.outputs import output
from viper.references import CallableRef, SnapshotFileRef
from viper.roles import DataRole
from viper.serialization import parse_yaml_bytes, serialize_document
from viper.stages import DownloadApplication
from viper.workspace import AttemptWorkspace


def _policy(*, host: str, port: int) -> HttpRetrievalPolicy:
    """Build one local-server policy for HTTP tests."""
    return HttpRetrievalPolicy(
        allowed_schemes=frozenset({"http"}),
        allowed_hosts=frozenset({host}),
        allowed_ports=frozenset({port}),
        max_redirects=2,
        max_body_bytes=1024,
        timeout_seconds=5,
    )


def _request(**updates: object) -> HttpRequestSpec:
    """Build one immutable request with fixed response-body identity."""
    values: dict[str, object] = {
        "url": "https://data.example.test/archive.bin",
        "version": "2026-08-23",
        "expected_body_sha256": "a" * 64,
        "expected_body_bytes": 128,
    }
    values.update(updates)
    return HttpRequestSpec.model_validate(values)


@contextmanager
def _serve(
    handler: type[BaseHTTPRequestHandler], *, join_handlers: bool = False
) -> Generator[ThreadingHTTPServer]:
    """Own the local server, its serving thread, and optionally its handlers."""
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        server.daemon_threads = not join_handlers
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def local_http_server() -> Iterator[tuple[str, int, list[tuple[str, str | None]]]]:
    """Serve deterministic bodies while recording credential delivery."""
    received: list[tuple[str, str | None]] = []

    class Handler(BaseHTTPRequestHandler):
        """Serve the redirect, body, and failure responses used by the suite."""

        def do_GET(self) -> None:
            """Record the authorization field and return the selected response."""
            received.append((self.path, self.headers.get("Authorization")))
            if self.path == "/tiny.csv":
                body = b"x,y\n1,2\n2,4\n3,6\n"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/same-origin":
                self.send_response(302)
                self.send_header("Location", "/body")
                self.end_headers()
                return
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header(
                    "Location",
                    f"http://localhost:"
                    f"{cast(ThreadingHTTPServer, self.server).server_port}/body",
                )
                self.end_headers()
                return
            if self.path in ("/stable", "/changed"):
                lease = received.count((self.path, None))
                self.send_response(302)
                self.send_header("Location", f"/body?lease={lease}")
                self.end_headers()
                return
            if self.path == "/body?lease=1" and received.count((self.path, None)) > 1:
                self.send_error(403)
                return
            if self.path == "/body" or self.path.startswith("/body?lease="):
                body = b"verified response"
                self.send_response(206 if self.headers.get("Range") else 200)
                self.send_header("Content-Type", "application/octet-stream")
                if "?lease=" in self.path:
                    changed = (
                        self.path.endswith("=2") and ("/changed", None) in received
                    )
                    self.send_header("ETag", '"different"' if changed else '"stable"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/slow":
                time.sleep(0.1)
                self.send_response(200)
                self.send_header("Content-Length", "1")
                self.end_headers()
                try:
                    self.wfile.write(b"x")
                except BrokenPipeError:
                    pass
                return
            if self.path == "/large":
                body = b"x" * 32
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_error(404)

        def log_message(self, format: str, *args: object) -> None:
            """Keep expected local-server requests out of the test output."""

    with _serve(Handler) as server:
        yield "127.0.0.1", server.server_port, received


TransportFactory = Callable[[Path], ResolvedHttpImplementation]
ARIA2_REQUIRED = pytest.mark.skipif(
    shutil.which("aria2c") is None, reason="aria2c required"
)


@pytest.fixture(
    params=(
        "builtin",
        "project",
        pytest.param(
            "aria2",
            marks=ARIA2_REQUIRED,
        ),
    )
)
def conforming_http(request: pytest.FixtureRequest) -> TransportFactory:
    """Return each HTTP implementation subject to the shared contract."""
    if request.param == "builtin":
        return lambda root: resolve_http(root, BuiltinHttpImplementationSpec())
    if request.param == "aria2":
        return lambda root: resolve_http(root, observe_aria2())

    config_raw = (
        b"from viper import config\n\n"
        b"class ConformingTransportConfig(config.HttpConfig):\n"
        b'    """Validate the conformance transport config."""\n'
    )
    implementation_raw = (
        b"import httpx\n"
        b"from project.transport_params import ConformingTransportConfig\n"
        b"from viper.http import (\n"
        b"    HttpRetrievalError,\n"
        b"    HttpResult,\n"
        b"    ObservedHttpResponse,\n"
        b"    http,\n"
        b")\n\n"
        b"@http(id='conforming', "
        b"config=ConformingTransportConfig)\n"
        b"def transfer(context):\n"
        b"    try:\n"
        b"        response = httpx.get(\n"
        b"            str(context.request.url),\n"
        b"            follow_redirects=True,\n"
        b"            timeout=context.policy.timeout_seconds,\n"
        b"            trust_env=False,\n"
        b"        )\n"
        b"    except httpx.TimeoutException as exc:\n"
        b"        raise HttpRetrievalError(\n"
        b"            'HTTP retrieval exceeded its timeout'\n"
        b"        ) from exc\n"
        b"    context.destination.parent.mkdir(parents=True, exist_ok=True)\n"
        b"    context.destination.write_bytes(response.content)\n"
        b"    headers = {}\n"
        b"    if 'content-length' in response.headers:\n"
        b"        headers['content-length'] = response.headers['content-length']\n"
        b"    return HttpResult(\n"
        b"        body=context.destination,\n"
        b"        response=ObservedHttpResponse(\n"
        b"            response_url=str(response.url),\n"
        b"            status=response.status_code,\n"
        b"            response_headers=headers,\n"
        b"        ),\n"
        b"    )\n"
    )

    def create(root: Path) -> ResolvedHttpImplementation:
        """Write and resolve one exact project-owned HTTP implementation."""
        config_path = root / "project/transport_params.py"
        implementation_path = root / "project/conforming_transport.py"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_bytes(config_raw)
        implementation_path.write_bytes(implementation_raw)
        return resolve_http(
            root,
            WorkspaceHttpImplementationSpec(
                id="conforming",
                implementation=CallableRef(
                    path="project/conforming_transport.py",
                    symbol="transfer",
                    sha256=hashlib.sha256(implementation_raw).hexdigest(),
                    bytes=len(implementation_raw),
                ),
                config_type=ConfigTypeRef(
                    owner="workspace",
                    path="project/transport_params.py",
                    symbol="ConformingTransportConfig",
                    sha256=hashlib.sha256(config_raw).hexdigest(),
                    bytes=len(config_raw),
                ),
                config=config.HttpConfig(),
            ),
        )

    return create


def _invoke_conforming_http(
    root: Path,
    factory: TransportFactory,
    request: HttpRequestSpec,
    policy: HttpRetrievalPolicy,
    *,
    destination: Path | None = None,
) -> bytes:
    """Invoke each transport through the same integrity boundary."""
    workspace = root / "retrieval"
    selected_destination = workspace / "body" if destination is None else destination
    implementation = factory(root)
    if (
        isinstance(implementation.spec, BuiltinHttpImplementationSpec)
        and implementation.spec.id == "aria2"
    ):
        policy = policy.model_copy(update={"request_scope": "probe"})
    result = invoke_http(
        root,
        implementation,
        request,
        policy,
        workspace,
        selected_destination,
    )
    assert not hasattr(result, "identity")
    return result.body.read_bytes()


@pytest.mark.parametrize(
    "pin_sha,pin_size", [(True, True), (True, False), (False, True), (False, False)]
)
def test_http_conformance_accepts_exact_response_body(
    tmp_path: Path,
    local_http_server: tuple[str, int, list[tuple[str, str | None]]],
    conforming_http: TransportFactory,
    pin_sha: bool,
    pin_size: bool,
) -> None:
    """Accept one exact body through built-in and project HTTP implementations."""
    host, port, _ = local_http_server
    body = b"verified response"

    received = _invoke_conforming_http(
        tmp_path,
        conforming_http,
        _request(
            url=f"http://{host}:{port}/body",
            expected_body_sha256=hashlib.sha256(body).hexdigest() if pin_sha else None,
            expected_body_bytes=len(body) if pin_size else None,
        ),
        _policy(host=host, port=port),
    )

    assert received == body


@pytest.mark.parametrize(
    ("path", "request_updates", "policy_updates", "message"),
    (
        ("missing", {}, {}, "status"),
        (
            "body",
            {
                "expected_body_bytes": len(b"verified response") - 1,
                "expected_body_sha256": None,
            },
            {},
            "byte count",
        ),
        (
            "body",
            {"expected_body_sha256": "b" * 64, "expected_body_bytes": None},
            {},
            "SHA-256",
        ),
        (
            "large",
            {"expected_body_bytes": 16},
            {"max_body_bytes": 16},
            "exceeds",
        ),
        (
            "redirect",
            {
                "expected_body_sha256": hashlib.sha256(
                    b"verified response"
                ).hexdigest(),
                "expected_body_bytes": len(b"verified response"),
            },
            {},
            "host",
        ),
        (
            "slow",
            {
                "expected_body_sha256": hashlib.sha256(b"x").hexdigest(),
                "expected_body_bytes": 1,
            },
            {"timeout_seconds": 0.01},
            "timeout",
        ),
    ),
    ids=("status", "bytes", "sha256", "size", "origin", "timeout"),
)
def test_http_conformance_rejects_response_contract_violations(
    tmp_path: Path,
    local_http_server: tuple[str, int, list[tuple[str, str | None]]],
    conforming_http: TransportFactory,
    path: str,
    request_updates: dict[str, object],
    policy_updates: dict[str, object],
    message: str,
) -> None:
    """Apply every response-boundary rejection to the selected transport."""
    host, port, _ = local_http_server
    values: dict[str, object] = {
        "url": f"http://{host}:{port}/{path}",
        "expected_body_sha256": hashlib.sha256(b"verified response").hexdigest(),
        "expected_body_bytes": len(b"verified response"),
    }
    values.update(request_updates)
    policy = _policy(host=host, port=port).model_copy(update=policy_updates)

    with pytest.raises(HttpRetrievalError, match=message):
        _invoke_conforming_http(
            tmp_path,
            conforming_http,
            _request(**values),
            policy,
        )


def test_http_conformance_rejects_destination_escape(
    tmp_path: Path,
    local_http_server: tuple[str, int, list[tuple[str, str | None]]],
    conforming_http: TransportFactory,
) -> None:
    """Keep each HTTP implementation inside the retrieval workspace."""
    host, port, _ = local_http_server
    body = b"verified response"

    with pytest.raises(HttpRetrievalError, match="destination escapes"):
        _invoke_conforming_http(
            tmp_path,
            conforming_http,
            _request(
                url=f"http://{host}:{port}/body",
                expected_body_sha256=hashlib.sha256(body).hexdigest(),
                expected_body_bytes=len(body),
            ),
            _policy(host=host, port=port),
            destination=tmp_path / "escaped-body",
        )


def test_request_rejects_literal_and_unauthorized_credentials() -> None:
    """Keep secret values out and require origin-scoped secret delivery."""
    with pytest.raises(ValidationError, match="literal credential"):
        _request(headers={"authorization": "Bearer secret"})

    secret = EnvironmentSecretRef.model_validate(
        {
            "variable": "DATA_TOKEN",
            "header": "authorization",
            "prefix": "Bearer ",
            "authorized_origins": [
                {"scheme": "https", "host": "other.example.test", "port": 443}
            ],
        }
    )
    with pytest.raises(ValidationError, match="not authorized"):
        _request(credentials=secret)


def test_policy_requires_normalized_exact_hosts() -> None:
    """Represent the request allowlist with exact normalized host values."""
    with pytest.raises(ValidationError, match="normalized"):
        HttpRetrievalPolicy(
            allowed_schemes=frozenset({"https"}),
            allowed_hosts=frozenset({"DATA.EXAMPLE.TEST"}),
            allowed_ports=frozenset({443}),
            max_redirects=2,
            max_body_bytes=1024,
            timeout_seconds=30,
        )


def test_resolved_retrieval_requires_the_expected_body_identity() -> None:
    """Reject a same-length response body with another SHA-256 identity."""
    request = _request()
    body = SnapshotFileRef(
        path="artifacts/datasets/archive/body.bin",
        sha256="b" * 64,
        bytes=128,
    )
    with pytest.raises(ValidationError, match="SHA-256"):
        ResolvedHttpRetrieval(
            input_name="archive",
            request=request,
            http=ResolvedHttpImplementation(spec=BuiltinHttpImplementationSpec()),
            response=ObservedHttpResponse(
                response_url=request.url,
                status=200,
                response_headers={"content-length": "128"},
            ),
            body=body,
            started_at=datetime(2026, 8, 23, 12, tzinfo=UTC),
            completed_at=datetime(2026, 8, 23, 12, 1, tzinfo=UTC),
        )


def test_inferred_policy_follows_only_same_origin_redirects(
    tmp_path: Path,
    local_http_server: tuple[str, int, list[tuple[str, str | None]]],
) -> None:
    """Derive the policy from the request and refuse another host before contact."""
    host, port, received = local_http_server
    body = b"verified response"
    request = _request(
        url=f"http://{host}:{port}/same-origin",
        expected_body_sha256=hashlib.sha256(body).hexdigest(),
        expected_body_bytes=len(body),
    )
    outputs = {
        "body": output(
            relative_path="body", loader=_load_body, data_role=DataRole.TRAIN
        )
    }
    transport = resolve_http(tmp_path, BuiltinHttpImplementationSpec())
    workspace = tmp_path / "retrieval"

    def fetch(request: HttpRequestSpec) -> bytes:
        """Exercise the actual built-in client with the authored default."""
        declared = download(inputs={"body": request}, outputs=outputs)
        assert isinstance(declared.spec, DownloadSpecDraft)
        return invoke_http(
            tmp_path,
            transport,
            request,
            declared.spec.policy,
            workspace,
            workspace / "body",
        ).body.read_bytes()

    assert fetch(request) == body
    request = _request(
        url=f"http://{host}:{port}/redirect",
        expected_body_sha256=hashlib.sha256(body).hexdigest(),
        expected_body_bytes=len(body),
    )
    with pytest.raises(HttpRetrievalError, match="host is disallowed"):
        fetch(request)
    assert received == [("/same-origin", None), ("/body", None), ("/redirect", None)]


@pytest.mark.parametrize(
    ("redirect", "explicit", "credentialed", "allowed"),
    (
        ("https://storage.example.test/body", False, False, True),
        ("http://storage.example.test/body", False, False, False),
        ("https://storage.example.test:8443/body", False, False, False),
        ("https://user@storage.example.test/body", False, False, False),
        ("https://storage.example.test/body", True, False, False),
        ("https://storage.example.test/body", False, True, False),
    ),
)
def test_https_redirect_defaults(
    tmp_path: Path, redirect: str, explicit: bool, credentialed: bool, allowed: bool
) -> None:
    """Exercise the shared initial/redirect policy without external network calls."""
    body = b"verified response"
    request = _request(
        expected_body_bytes=len(body),
        expected_body_sha256=hashlib.sha256(body).hexdigest(),
        credentials=EnvironmentSecretRef.model_validate(
            {
                "variable": "DATA_TOKEN",
                "header": "authorization",
                "authorized_origins": [
                    {"scheme": "https", "host": "data.example.test", "port": 443}
                ],
            }
        )
        if credentialed
        else None,
    )
    restrictive = HttpRetrievalPolicy(
        allowed_schemes=frozenset({"https"}),
        allowed_hosts=frozenset({"data.example.test"}),
        allowed_ports=frozenset({443}),
        max_redirects=5,
        max_body_bytes=len(body),
        timeout_seconds=5,
    )
    declared = download(
        inputs={"body": request},
        outputs={
            "body": output(
                relative_path="body",
                loader=_load_body,
                data_role=DataRole.TRAIN,
            )
        },
        policy=restrictive if explicit else None,
    )
    assert isinstance(declared.spec, DownloadSpecDraft)
    policy = declared.spec.policy
    # Explicit and historical policies retain their original serialized fields.
    assert "allow_https_cross_origin_redirects" not in restrictive.model_dump()
    assert "inactivity_timeout_seconds" not in restrictive.model_dump()
    seen: list[str] = []

    def response(http_request: httpx.Request) -> httpx.Response:
        seen.append(str(http_request.url))
        if len(seen) == 1:
            return httpx.Response(302, headers={"location": redirect})
        assert http_request.headers.get("authorization") is None
        return httpx.Response(200, content=body)

    with httpx.MockTransport(response) as transport:

        def fetch() -> bytes:
            result, _ = http._invoke_http(
                tmp_path,
                resolve_http(tmp_path, BuiltinHttpImplementationSpec()),
                request,
                policy,
                tmp_path,
                tmp_path / "body",
                environment={"DATA_TOKEN": "secret"},
                transport=cast(httpx.HTTPTransport, transport),
            )
            return result.body.read_bytes()

        if allowed:
            assert fetch() == body
            assert seen == [str(request.url), redirect]
            # A redirect allowance must not authorize a different initial request.
            with pytest.raises(HttpRetrievalError, match="host is disallowed"):
                validate_request_policy(
                    request.model_copy(update={"url": HttpUrl(redirect)}), policy
                )
        else:
            with pytest.raises(HttpRetrievalError, match="disallowed|user information"):
                fetch()
            assert seen == [str(request.url)]


@pytest.mark.parametrize(
    "transport_id", ("httpx", pytest.param("aria2", marks=ARIA2_REQUIRED))
)
def test_inactivity_timeout_is_independent_of_transfer_deadline(
    tmp_path: Path, transport_id: str
) -> None:
    """Abort a stalled body well before the generous transfer deadline."""
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"x")
            self.wfile.flush()
            release.wait(timeout=35)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with _serve(Handler, join_handlers=True) as server:
        request = _request(
            url=f"http://127.0.0.1:{server.server_port}/body",
            expected_body_bytes=2,
        )
        policy = _policy(host="127.0.0.1", port=server.server_port).model_copy(
            update={"timeout_seconds": 30, "inactivity_timeout_seconds": 1}
        )
        started = time.monotonic()
        spec = (
            observe_aria2()
            if transport_id == "aria2"
            else BuiltinHttpImplementationSpec()
        )
        if transport_id == "aria2":
            policy = policy.model_copy(update={"request_scope": "probe"})
        try:
            with pytest.raises(
                HttpRetrievalError, match="timeout|aria2 transfer failed"
            ):
                invoke_http(
                    tmp_path,
                    resolve_http(tmp_path, spec),
                    request,
                    policy,
                    tmp_path,
                    tmp_path / "body",
                )
        finally:
            release.set()
        assert time.monotonic() - started < 15
        assert not (tmp_path / "body").exists()


def test_httpx_request_follows_policy_and_strips_cross_origin_secret(
    tmp_path: Path,
    local_http_server: tuple[str, int, list[tuple[str, str | None]]],
) -> None:
    """Enforce redirects and withhold a secret from an unauthorized origin."""
    host, port, received = local_http_server
    body = b"verified response"
    request = _request(
        url=f"http://{host}:{port}/redirect",
        expected_body_sha256=hashlib.sha256(body).hexdigest(),
        expected_body_bytes=len(body),
        credentials=EnvironmentSecretRef.model_validate(
            {
                "variable": "TEST_HTTP_TOKEN",
                "header": "authorization",
                "prefix": "Bearer ",
                "authorized_origins": [{"scheme": "http", "host": host, "port": port}],
            }
        ),
    )
    policy = HttpRetrievalPolicy(
        allowed_schemes=frozenset({"http"}),
        allowed_hosts=frozenset({host, "localhost"}),
        allowed_ports=frozenset({port}),
        max_redirects=2,
        max_body_bytes=1024,
        timeout_seconds=5,
    )
    transport = resolve_http(tmp_path, BuiltinHttpImplementationSpec())
    workspace = tmp_path / "retrieval"

    with pytest.raises(HttpRetrievalError, match="credential"):
        invoke_http(
            tmp_path,
            transport,
            request,
            policy,
            workspace,
            workspace / "body",
            environment={},
        )

    result = invoke_http(
        tmp_path,
        transport,
        request,
        policy,
        workspace,
        workspace / "body",
        environment={"TEST_HTTP_TOKEN": "secret-value"},
    )

    assert result.body.read_bytes() == body
    assert result.response.status == 200
    assert received == [
        ("/redirect", "Bearer secret-value"),
        ("/body", None),
    ]


def test_project_http_receives_typed_configs_and_exact_destination(
    tmp_path: Path,
    local_http_server: tuple[str, int, list[tuple[str, str | None]]],
) -> None:
    """Load one decorated project HTTP callable and verify its completed body."""
    host, port, _ = local_http_server
    body = b"verified response"
    config_raw = (
        b"from pydantic import Field\n"
        b"from viper import config\n\n"
        b"class ProjectTransportConfig(config.HttpConfig):\n"
        b"    chunk_size: int = Field(gt=0)\n"
    )
    implementation_raw = (
        b"import httpx\n"
        b"from project.transport_params import ProjectTransportConfig\n"
        b"from viper.http import (\n"
        b"    HttpResult,\n"
        b"    ObservedHttpResponse,\n"
        b"    http,\n"
        b")\n\n"
        b"@http(id='project_http', "
        b"config=ProjectTransportConfig)\n"
        b"def transfer(context):\n"
        b"    assert context.config.chunk_size == 4\n"
        b"    response = httpx.get(str(context.request.url), "
        b"headers={'Range': 'bytes=0-'}, "
        b"follow_redirects=False, trust_env=False)\n"
        b"    context.destination.write_bytes(response.content)\n"
        b"    return HttpResult(\n"
        b"        body=context.destination,\n"
        b"        response=ObservedHttpResponse(\n"
        b"            response_url=str(response.url),\n"
        b"            status=response.status_code,\n"
        b"            response_headers={\n"
        b"                'content-length': response.headers['content-length']\n"
        b"            },\n"
        b"        ),\n"
        b"    )\n"
    )
    config_path = tmp_path / "project/transport_params.py"
    implementation_path = tmp_path / "project/transport.py"
    config_path.parent.mkdir(parents=True)
    config_path.write_bytes(config_raw)
    implementation_path.write_bytes(implementation_raw)
    spec = WorkspaceHttpImplementationSpec(
        id="project_http",
        implementation=CallableRef(
            path="project/transport.py",
            symbol="transfer",
            sha256=hashlib.sha256(implementation_raw).hexdigest(),
            bytes=len(implementation_raw),
        ),
        config_type=ConfigTypeRef(
            owner="workspace",
            path="project/transport_params.py",
            symbol="ProjectTransportConfig",
            sha256=hashlib.sha256(config_raw).hexdigest(),
            bytes=len(config_raw),
        ),
        config=config.HttpConfig.model_validate({"chunk_size": 4}),
    )
    request = _request(
        url=f"http://{host}:{port}/body",
        expected_body_sha256=hashlib.sha256(body).hexdigest(),
        expected_body_bytes=len(body),
    )
    transport = resolve_http(tmp_path, spec)
    workspace = tmp_path / "retrieval"
    workspace.mkdir()
    policy = _policy(host=host, port=port).model_copy(
        update={"accepted_statuses": frozenset({206})}
    )

    result = invoke_http(
        tmp_path,
        transport,
        request,
        policy,
        workspace,
        workspace / "body",
    )

    assert result.body == workspace / "body"
    assert result.body.read_bytes() == body
    assert result.response.status == 206
    assert not hasattr(result, "identity")
    supplied: dict[str, Any] = dict(
        body=result.body, response=result.response, identity=None
    )
    with pytest.raises(TypeError, match="identity"):
        http.HttpResult(**supplied)

    missing_executable = spec.model_copy(
        update={
            "executables": (
                ExternalExecutableSpec(
                    executable_id="missing",
                    command="viper-definitely-absent-executable",
                    sha256="a" * 64,
                    bytes=1,
                ),
            )
        }
    )
    with pytest.raises(HttpRetrievalError, match="unavailable"):
        resolve_http(tmp_path, missing_executable)

    implementation_path.write_bytes(implementation_raw + b"# modified\n")
    with pytest.raises(HttpRetrievalError, match="byte count"):
        resolve_http(tmp_path, spec)


def test_project_http_rejects_returned_path_escape(tmp_path: Path) -> None:
    """Reject a project HTTP callable that returns a file outside its workspace."""
    config_raw = (
        b"from viper import config\n\n"
        b"class EscapeConfig(config.HttpConfig):\n"
        b'    """Validate the empty escape-test config mapping."""\n'
    )
    implementation_raw = (
        b"from project.config import EscapeConfig\n"
        b"from viper.http import (\n"
        b"    HttpResult,\n"
        b"    ObservedHttpResponse,\n"
        b"    http,\n"
        b")\n\n"
        b"@http(id='escape', config=EscapeConfig)\n"
        b"def transfer(context):\n"
        b"    escaped = context.workspace.parent / 'escaped'\n"
        b"    escaped.write_bytes(b'x')\n"
        b"    return HttpResult(\n"
        b"        body=escaped,\n"
        b"        response=ObservedHttpResponse(\n"
        b"            response_url=context.request.url,\n"
        b"            status=200,\n"
        b"            response_headers={},\n"
        b"        ),\n"
        b"    )\n"
    )
    config_path = tmp_path / "project/config.py"
    implementation_path = tmp_path / "project/escape.py"
    config_path.parent.mkdir(parents=True)
    config_path.write_bytes(config_raw)
    implementation_path.write_bytes(implementation_raw)
    spec = WorkspaceHttpImplementationSpec(
        id="escape",
        implementation=CallableRef(
            path="project/escape.py",
            symbol="transfer",
            sha256=hashlib.sha256(implementation_raw).hexdigest(),
            bytes=len(implementation_raw),
        ),
        config_type=ConfigTypeRef(
            owner="workspace",
            path="project/config.py",
            symbol="EscapeConfig",
            sha256=hashlib.sha256(config_raw).hexdigest(),
            bytes=len(config_raw),
        ),
        config=config.HttpConfig(),
    )
    workspace = tmp_path / "retrieval"
    workspace.mkdir()

    with pytest.raises(HttpRetrievalError, match="another body path"):
        invoke_http(
            tmp_path,
            resolve_http(tmp_path, spec),
            _request(
                url="https://example.com/body",
                expected_body_sha256=hashlib.sha256(b"x").hexdigest(),
                expected_body_bytes=1,
            ),
            HttpRetrievalPolicy(
                allowed_schemes=frozenset({"https"}),
                allowed_hosts=frozenset({"example.com"}),
                allowed_ports=frozenset({443}),
                max_redirects=0,
                max_body_bytes=1,
                timeout_seconds=5,
            ),
            workspace,
            workspace / "body",
        )


def test_file_identity_streams_without_read_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hash large response bodies without copying the complete file into memory."""
    body = tmp_path / "body.bin"
    payload = b"verified chunk" * 100_000
    body.write_bytes(payload)

    def reject_read_bytes(self: Path) -> bytes:
        raise AssertionError(f"read_bytes called for {self}")

    monkeypatch.setattr(Path, "read_bytes", reject_read_bytes)

    identity, _ = identify_path(body)

    assert identity.bytes == len(payload)
    assert identity.sha256 == hashlib.sha256(payload).hexdigest()


@pytest.mark.parametrize(
    "transport_id",
    (
        "httpx",
        pytest.param(
            "aria2",
            marks=ARIA2_REQUIRED,
        ),
    ),
)
def test_streaming_size_limit_aborts_before_complete_body(
    tmp_path: Path, transport_id: str
) -> None:
    """Exercise a real oversized transfer without a Content-Length header."""
    chunk = b"x" * (64 * 1024)
    limit = 2 * len(chunk)
    total_chunks = 128
    sent: list[int] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            try:
                for _ in range(total_chunks):
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    sent.append(len(chunk))
                    time.sleep(0.015)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, format: str, *args: object) -> None:
            pass

    with _serve(Handler, join_handlers=True) as server:
        policy = _policy(host="127.0.0.1", port=server.server_port).model_copy(
            update={"max_body_bytes": limit, "timeout_seconds": 8}
        )
        spec = (
            observe_aria2()
            if transport_id == "aria2"
            else BuiltinHttpImplementationSpec()
        )
        if transport_id == "aria2":
            policy = policy.model_copy(update={"request_scope": "probe"})
        with pytest.raises(HttpRetrievalError, match="exceeds|aria2 transfer failed"):
            invoke_http(
                tmp_path,
                resolve_http(tmp_path, spec),
                _request(
                    url=f"http://127.0.0.1:{server.server_port}/body",
                    expected_body_bytes=None,
                    expected_body_sha256=None,
                ),
                policy,
                tmp_path,
                tmp_path / "body",
            )
    assert sent and sum(sent) < total_chunks * len(chunk)
    assert not (tmp_path / "body").exists()
    partials = [p for p in tmp_path.iterdir() if p.is_file()]
    assert all(p.stat().st_size <= limit for p in partials)
    if transport_id == "aria2":
        assert (tmp_path / ".body.part").stat().st_size == limit


def test_pooled_downloads_reuse_connections_without_sharing_cookies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Observe concurrent, bounded HTTPX retrievals with isolated request state."""
    body = b"verified response"
    active = peak = 0
    ports: set[int] = set()
    cookies: list[str | None] = []
    lock = threading.Lock()
    barrier = threading.Barrier(2)
    checked: list[Path] = []

    def observe_body(path: Path):
        checked.append(path)
        return identify_path(path)

    monkeypatch.setattr(http, "identify_path", observe_body)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
                ports.add(self.client_address[1])
                cookies.append(self.headers.get("Cookie"))
            try:
                if self.path in {"/item_0", "/item_1"}:
                    barrier.wait(timeout=5)
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Set-Cookie", "isolated=1")
                self.end_headers()
                self.wfile.write(body)
            finally:
                with lock:
                    active -= 1

        def log_message(self, format: str, *args: object) -> None:
            pass

    with _serve(Handler) as server:
        names = [f"item_{i}" for i in range(13)]
        inputs = {
            name: _request(
                url=f"http://127.0.0.1:{server.server_port}/{name}",
                expected_body_bytes=None,
                expected_body_sha256=None,
            )
            for name in names
        }
        declared = download(
            inputs=inputs,
            outputs={
                name: output(
                    relative_path=f"{name}.bin",
                    loader=_load_body,
                    data_role=DataRole.TRAIN,
                )
                for name in names
            },
        )
        assert isinstance(declared.spec, DownloadSpecDraft)
        run_id = "01ARZ3NDEKTSV4RRFFQ69G5FAE"
        run_root = f"experiments/example/runs/baseline/{run_id}"
        stage = _freeze_stage(
            Path(__file__).resolve().parents[1], run_root, "download", {}, declared.spec
        )
        assert isinstance(stage, DownloadApplication)
        workspace = AttemptWorkspace.create(tmp_path / "attempts", run_id, 1)
        retrievals, artifacts, paths = retrieve_download_inputs(
            tmp_path, workspace, "download", stage
        )
        assert list(retrievals) == list(artifacts) == list(paths) == names
        assert all(path.read_bytes() == body for path in paths.values())
        assert all(
            r.body.sha256 == hashlib.sha256(body).hexdigest()
            for r in retrievals.values()
        )
        assert all(
            r.body.bytes == len(body) and r.request == inputs[name]
            for name, r in retrievals.items()
        )
        assert all(
            artifact.file == retrievals[name].body
            for name, artifact in artifacts.items()
            if isinstance(artifact, ResolvedSingleFileArtifact)
        )
        assert 2 <= peak <= 12
        assert len(ports) <= 12
        assert cookies == [None] * len(names)
        assert sorted(checked) == sorted(paths.values())


def _load_body(path: Readable) -> bytes:
    """Read test output bytes."""
    return path.read_bytes()


@ARIA2_REQUIRED
def test_authoring_pins_and_resolves_aria2(tmp_path: Path) -> None:
    """Persist the selected executable and reject a changed pin before use."""
    stage = download(
        inputs={"body": _request()},
        outputs={
            "body": output(
                relative_path="body", loader=_load_body, data_role=DataRole.TRAIN
            )
        },
        http="aria2",
    )
    assert isinstance(stage.spec, DownloadSpecDraft)
    assert stage.spec.policy.request_scope == "probe"
    spec = stage.spec.http
    assert isinstance(spec, BuiltinHttpImplementationSpec) and spec.id == "aria2"
    saved = BuiltinHttpImplementationSpec.model_validate(
        parse_yaml_bytes(serialize_document(spec))
    )
    assert saved == spec
    resolved = resolve_http(tmp_path, saved)
    (path,) = resolved.executable_paths
    (executable,) = resolved.spec.executables
    with path.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == executable.sha256
    changed = saved.model_copy(
        update={"executables": (executable.model_copy(update={"sha256": "0" * 64}),)}
    )
    with pytest.raises(HttpRetrievalError, match="executable identity differs"):
        resolve_http(tmp_path, changed)
    assert BuiltinHttpImplementationSpec().model_dump(mode="json") == {
        "kind": "builtin",
        "id": "httpx",
    }
    with pytest.raises(ValidationError, match="executable selection"):
        BuiltinHttpImplementationSpec(id="aria2")


@ARIA2_REQUIRED
def test_aria2_rejects_transfer_scoped_http_policy_before_contact(
    tmp_path: Path,
    local_http_server: tuple[str, int, list[tuple[str, str | None]]],
) -> None:
    """Never silently turn explicit transfer-wide restrictions into probe checks."""
    host, port, received = local_http_server
    request = _request(
        url=f"http://{host}:{port}/body",
        expected_body_sha256=None,
        expected_body_bytes=None,
    )
    outputs = {
        "body": output(
            relative_path="body", loader=_load_body, data_role=DataRole.TRAIN
        )
    }
    policy = _policy(host=host, port=port)
    with pytest.raises(ValidationError, match="cannot enforce transfer-wide"):
        download(inputs={"body": request}, outputs=outputs, http="aria2", policy=policy)

    with pytest.raises(HttpRetrievalError, match="cannot enforce transfer-wide"):
        invoke_http(
            tmp_path,
            resolve_http(tmp_path, observe_aria2()),
            request,
            policy,
            tmp_path,
            tmp_path / "body",
        )
    assert not received
    assert not (tmp_path / "body").exists()

    probe = policy.model_copy(update={"request_scope": "probe"})
    declared = download(
        inputs={"body": request}, outputs=outputs, http="aria2", policy=probe
    )
    assert isinstance(declared.spec, DownloadSpecDraft)
    assert declared.spec.policy == probe
    frozen = _freeze_stage(
        Path(__file__).resolve().parents[1],
        "experiments/download/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV",
        "download",
        {},
        declared.spec,
    )
    assert isinstance(frozen, DownloadApplication)
    assert frozen.policy.request_scope == "probe"
    with pytest.raises(ValidationError, match="cannot enforce transfer-wide"):
        DownloadApplication.model_validate(
            {
                **frozen.model_dump(),
                "policy": policy,
            }
        )
    with pytest.raises(ValidationError, match="probe-only HTTP policy requires aria2"):
        download(inputs={"body": request}, outputs=outputs, http="httpx", policy=probe)
    assert not received


def test_aria2_summary_exposes_only_numeric_progress() -> None:
    """Discard raw logs, paths and signed URLs while showing measured bytes."""
    reporter = Reporter()
    http._read_summaries(
        BytesIO(
            b"FILE: https://host.invalid/private?signature=hidden\n"
            b"[#bcdd85 1024B/4096B(25%) CN:8 DL:1024B ETA:3s]\n"
            b"malformed 8B/9B DL:10B\n"
        ),
        reporter,
    )
    assert "25.0%" in reporter.detail
    assert "1.0 KiB/s" in reporter.detail and "ETA 00:03" in reporter.detail
    assert "private" not in reporter.detail and "hidden" not in reporter.detail


@ARIA2_REQUIRED
@pytest.mark.parametrize("source", ["/stable", "/changed"])
def test_aria2_refreshes_expired_redirect_once(
    tmp_path: Path, local_http_server, source: str
) -> None:
    """Refresh the expired link once and refuse to mix bytes from changed sources."""
    host, port, received = local_http_server
    request = HttpRequestSpec.model_validate(
        dict(url=f"http://{host}:{port}{source}", version="one")
    )
    policy = _policy(host=host, port=port).model_copy(update={"request_scope": "probe"})
    destination = tmp_path / "body"
    args = (
        tmp_path,
        resolve_http(tmp_path, observe_aria2()),
        request,
        policy,
        tmp_path,
        destination,
    )
    if source == "/changed":
        (tmp_path / ".body.part").write_bytes(b"ve")
        with pytest.raises(HttpRetrievalError, match="cannot resume"):
            invoke_http(*args)
        assert not destination.exists()
    else:
        value = invoke_http(*args)
        assert value.body.read_bytes() == b"verified response"
        assert value.response.response_url.query == "lease=2"
    assert received.count((source, None)) == 2


def test_executable_paths_require_exact_arity_and_private_credential(
    tmp_path: Path,
) -> None:
    """Reject surplus and missing paths. A transient secret stays out of repr."""
    spec = ExternalExecutableSpec(
        executable_id="aria2c", command="aria2c", sha256="a" * 64, bytes=1
    )
    with pytest.raises(ValidationError, match="executables differ"):
        ResolvedHttpImplementation(
            spec=BuiltinHttpImplementationSpec(id="aria2", executables=(spec,)),
        )
    with pytest.raises(ValidationError, match="executables differ"):
        ResolvedHttpImplementation(
            spec=BuiltinHttpImplementationSpec(), executable_paths=(tmp_path,)
        )
    context = http.HttpContext(
        request=_request(),
        credential="test-secret",
        workspace=tmp_path,
        destination=tmp_path / "out",
        policy=_policy(host="data.example.test", port=443),
        config=config.HttpConfig(),
        executables={},
    )
    assert "test-secret" not in repr(context)
