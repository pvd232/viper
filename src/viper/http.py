"""Execute frozen HTTP retrievals through verified HTTP implementations."""

from __future__ import annotations

import inspect
import os
import re
import shutil
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from threading import Thread
from typing import Annotated, Any, BinaryIO, Generic, Literal, Protocol, TypeVar, cast
from urllib.parse import urljoin

import httpx
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    TypeAdapter,
    field_validator,
    model_validator,
)

from . import _progress
from . import _subprocess as subprocess
from ._config.validation import (
    instantiate_config,
    verify_config_type_bytes,
)
from ._file_identity import identify_path
from ._modules import load_module
from ._schema import (
    SHA256,
    NonEmptyStr,
    ProtocolModel,
)
from .config import Config, ConfigTypeRef, HttpConfig
from .ids import HumanId, InputName
from .references import CallableRef, FileIdentity, SnapshotFileRef, mismatch

HttpHeaderName = Annotated[
    str,
    Field(pattern=r"^[!#$%&'*+.^_`|~0-9a-z-]+$", min_length=1),
]


class HttpOrigin(ProtocolModel):
    """Identify one normalized HTTP origin including its effective port."""

    scheme: Literal["http", "https"]
    host: NonEmptyStr
    port: int = Field(ge=1, le=65535)

    @field_validator("host")
    @classmethod
    def validate_normalized_host(cls, value: str) -> str:
        """Require the lower-case host representation used for exact matching."""
        if value != value.lower().rstrip("."):
            raise ValueError("HTTP origin host must be normalized")
        return value


class EnvSecretRef(ProtocolModel):
    """Select one runtime secret and the HTTP origins authorized to receive it."""

    kind: Literal["env"] = "env"
    variable: NonEmptyStr
    header: HttpHeaderName
    prefix: str = ""
    authorized_origins: frozenset[HttpOrigin] = Field(min_length=1)

    @field_validator("variable")
    @classmethod
    def validate_variable_name(cls, value: str) -> str:
        """Require a portable env-variable name."""
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value) is None:
            raise ValueError("secret variable must be an env-variable name")
        return value


class HttpRequestSpec(ProtocolModel):
    """Freeze one experimental HTTP request and optional body expectations."""

    kind: Literal["http"] = "http"
    method: Literal["GET"] = "GET"
    url: HttpUrl
    headers: dict[HttpHeaderName, NonEmptyStr] = Field(default_factory=dict)
    version: NonEmptyStr
    expected_body_sha256: SHA256 | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    expected_body_bytes: int | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    credentials: EnvSecretRef | None = None

    @model_validator(mode="after")
    def validate_public_headers_and_credential_origin(self) -> HttpRequestSpec:
        """Keep literal credentials out and authorize the initial request origin."""
        if self.url.username is not None or self.url.password is not None:
            raise ValueError("HTTP request URL must not contain user information")
        if self.url.fragment is not None:
            raise ValueError("HTTP request URL must not contain a fragment")
        sensitive = {"authorization", "cookie", "proxy-authorization"}
        if sensitive & set(self.headers):
            raise ValueError("HTTP request headers contain a literal credential")
        if self.credentials is not None:
            if self.credentials.header in self.headers:
                raise ValueError("credential header must not appear in public headers")
            if http_origin(self.url) not in self.credentials.authorized_origins:
                raise ValueError(
                    "request origin is not authorized to receive credential"
                )
        return self


class HttpRetrievalPolicy(ProtocolModel):
    """Bound the network and response behavior of one logical retrieval."""

    allowed_schemes: frozenset[Literal["http", "https"]] = Field(min_length=1)
    allowed_hosts: frozenset[NonEmptyStr] = Field(min_length=1)
    allowed_ports: frozenset[Annotated[int, Field(ge=1, le=65535)]] = Field(
        min_length=1
    )
    accepted_statuses: frozenset[Annotated[int, Field(ge=100, le=599)]] = frozenset(
        {200}
    )
    max_redirects: int = Field(ge=0)
    max_body_bytes: int = Field(gt=0)
    timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    request_scope: Literal["transfer", "probe"] = Field(
        default="transfer",
        exclude_if=lambda value: value == "transfer",
        description="Scope of origin, redirect and status rules (transfer or probe).",
    )
    allow_https_cross_origin_redirects: bool = Field(
        default=False, exclude_if=lambda value: not value
    )
    inactivity_timeout_seconds: int | None = Field(
        default=None, ge=1, le=600, exclude_if=lambda value: value is None
    )

    @field_validator("allowed_hosts")
    @classmethod
    def validate_normalized_hosts(cls, value: frozenset[str]) -> frozenset[str]:
        """Require exact lower-case host policy members."""
        if any(host != host.lower().rstrip(".") for host in value):
            raise ValueError("HTTP policy hosts must be normalized")
        return value


def http_origin(url: HttpUrl) -> HttpOrigin:
    """Return the normalized effective origin of one validated HTTP URL."""
    raw_scheme = url.scheme
    if raw_scheme not in {"http", "https"}:
        raise ValueError("HTTP request URL must use HTTP or HTTPS")
    scheme: Literal["http", "https"] = "http" if raw_scheme == "http" else "https"
    host = url.host
    if host is None:
        raise ValueError("HTTP request URL must contain a host")
    port = url.port or (80 if scheme == "http" else 443)
    return HttpOrigin(scheme=scheme, host=host.lower().rstrip("."), port=port)


class ExternalExecutableSpec(ProtocolModel):
    """Freeze the exact executable selected by one workspace HTTP implementation."""

    executable_id: HumanId
    command: NonEmptyStr
    sha256: SHA256
    bytes: int = Field(gt=0)


class BuiltinHttpImplementationSpec(ProtocolModel):
    """Select a built-in transport and pin its external executable, if any."""

    kind: Literal["builtin"] = "builtin"
    id: Literal["httpx", "aria2"] = "httpx"
    executables: tuple[ExternalExecutableSpec, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )

    @model_validator(mode="after")
    def validate_executables(self) -> BuiltinHttpImplementationSpec:
        """Require the exact executable selection for the chosen transport."""
        expected = () if self.id == "httpx" else (("aria2c", "aria2c"),)
        if tuple((e.executable_id, e.command) for e in self.executables) != expected:
            raise ValueError(
                "built-in HTTP executable selection differs from transport"
            )
        return self


class WorkspaceHttpImplementationSpec(ProtocolModel):
    """Select one frozen workspace-owned HTTP implementation."""

    kind: Literal["workspace"] = "workspace"
    id: HumanId
    implementation: CallableRef
    config_type: ConfigTypeRef
    config: HttpConfig
    executables: tuple[ExternalExecutableSpec, ...] = ()

    @model_validator(mode="after")
    def validate_unique_executables(self) -> WorkspaceHttpImplementationSpec:
        """Require one external executable requirement per identifier."""
        identifiers = tuple(value.executable_id for value in self.executables)
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("external executable IDs must be unique")
        return self


HttpImplementationSpec = Annotated[
    BuiltinHttpImplementationSpec | WorkspaceHttpImplementationSpec,
    Field(discriminator="kind"),
]


class ObservedHttpResponse(ProtocolModel):
    """Persist response metadata (for aria2, the observed retrieval probe)."""

    response_url: HttpUrl
    status: int = Field(ge=100, le=599)
    response_headers: dict[HttpHeaderName, str]

    @model_validator(mode="after")
    def validate_persisted_headers(self) -> ObservedHttpResponse:
        """Restrict persisted headers to representation and content identity."""
        if not set(self.response_headers) <= _PERSISTED_RESPONSE_HEADERS:
            raise ValueError("response contains a non-persistable HTTP header")
        return self


class ResolvedExternalExecutable(ProtocolModel):
    """Bind one frozen executable requirement to its verified host path."""

    spec: ExternalExecutableSpec
    path: Path


class ResolvedHttpImplementation(ProtocolModel):
    """Record the HTTP and executable identities used for retrieval."""

    spec: HttpImplementationSpec
    external_executables: tuple[ResolvedExternalExecutable, ...] = ()

    @model_validator(mode="after")
    def validate_executable_resolution(self) -> ResolvedHttpImplementation:
        """Resolve every declared executable exactly once."""
        if (
            tuple(value.spec for value in self.external_executables)
            != self.spec.executables
        ):
            raise ValueError("resolved HTTP executables differ from the specification")
        return self


class ResolvedHttpRetrieval(ProtocolModel):
    """Bind one request to its HTTP implementation, response, and snapshot body."""

    input_name: InputName
    request: HttpRequestSpec
    http: ResolvedHttpImplementation
    response: ObservedHttpResponse
    body: SnapshotFileRef
    started_at: AwareDatetime
    completed_at: AwareDatetime

    @model_validator(mode="after")
    def validate_timing_and_content(self) -> ResolvedHttpRetrieval:
        """Require positive duration and every supplied body expectation."""
        if self.completed_at <= self.started_at:
            raise ValueError("HTTP retrieval completion must follow its start")
        if (
            self.request.expected_body_sha256 is not None
            and self.body.sha256 != self.request.expected_body_sha256
        ):
            raise ValueError("retrieved body SHA-256 differs from frozen request")
        if (
            self.request.expected_body_bytes is not None
            and self.body.bytes != self.request.expected_body_bytes
        ):
            raise ValueError("retrieved body byte count differs from frozen request")
        return self


HttpConfigT = TypeVar("HttpConfigT", bound=HttpConfig)
DecoratedHttp = TypeVar("DecoratedHttp", bound=Callable[..., object])
_HTTP_URL_ADAPTER = TypeAdapter(HttpUrl)
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_PERSISTED_RESPONSE_HEADERS = frozenset(
    {
        "content-type",
        "content-encoding",
        "content-length",
        "etag",
        "last-modified",
        "digest",
        "content-digest",
    }
)


class HttpRetrievalError(RuntimeError):
    """Report one rejected request, HTTP implementation, response, or body."""


@dataclass(frozen=True)
class RuntimeHttpCredential:
    """Carry one resolved secret only for the active HTTP invocation."""

    header: HttpHeaderName
    prefix: str
    value: str


@dataclass(frozen=True)
class HttpContext(Generic[HttpConfigT]):
    """Supply one HTTP implementation with its request and destination."""

    request: HttpRequestSpec
    credential: RuntimeHttpCredential | None
    workspace: Path
    destination: Path
    policy: HttpRetrievalPolicy
    config: HttpConfigT
    executables: Mapping[HumanId, Path]


@dataclass(frozen=True)
class HttpResult:
    """Return one completed response body and its terminal HTTP response."""

    body: Path
    response: ObservedHttpResponse
    identity: FileIdentity | None = None


class CustomHttpDraft(BaseModel, Generic[HttpConfigT]):
    """Hold one configured workspace HTTP callable before freezing."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid", frozen=True)

    implementation: Callable[[HttpContext[HttpConfigT]], HttpResult]
    config: HttpConfigT
    executables: tuple[ExternalExecutableSpec, ...] = ()


HttpDraft = BuiltinHttpImplementationSpec | CustomHttpDraft[Any]


@dataclass(frozen=True)
class HttpDefinition(Generic[HttpConfigT]):
    """Store authoring metadata attached to one workspace HTTP callable."""

    id: HumanId
    config_type: type[HttpConfigT]
    executables: tuple[ExternalExecutableSpec, ...]


class HttpCallable(Protocol[HttpConfigT]):
    """Describe the callable interface shared by workspace HTTP implementations."""

    def __call__(
        self,
        context: HttpContext[HttpConfigT],
    ) -> HttpResult:
        """Transfer one request into the assigned destination."""
        ...


def http(
    *,
    id: HumanId,
    config: type[HttpConfigT] = HttpConfig,
    executables: tuple[ExternalExecutableSpec, ...] = (),
) -> Callable[[DecoratedHttp], DecoratedHttp]:
    """Declare one workspace-owned HTTP callable with its config type."""
    if not issubclass(config, Config):
        raise TypeError("HTTP config type must subclass viper.config.Config")
    definition = HttpDefinition(
        id=id,
        config_type=config,
        executables=executables,
    )

    def decorate(function: DecoratedHttp) -> DecoratedHttp:
        """Validate the callable signature and attach its authoring metadata."""
        parameters = tuple(inspect.signature(function).parameters.values())
        if len(parameters) != 1:
            raise TypeError("an HTTP callable must accept one HttpContext")
        setattr(function, "__viper_http__", definition)
        return function

    return decorate


def _verify_implementation_bytes(
    reference: CallableRef,
    raw: bytes,
) -> None:
    """Compare one workspace HTTP file with its frozen identity."""
    if difference := mismatch(raw, reference.bytes, reference.sha256):
        raise HttpRetrievalError(f"HTTP implementation {difference[0]} differs")


def _load_workspace_http(
    repository_root: Path,
    spec: WorkspaceHttpImplementationSpec,
) -> HttpCallable[Any]:
    """Load the exact decorated top-level callable selected by one stage."""
    root = repository_root.resolve()
    path = (root / spec.implementation.path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HttpRetrievalError("HTTP implementation is unavailable")
    _verify_implementation_bytes(spec.implementation, path.read_bytes())
    try:
        with load_module(path, root=root) as (module, _):
            value = getattr(module, spec.implementation.symbol, None)
            if value is None or not callable(value):
                raise HttpRetrievalError("HTTP symbol is not callable")
            if getattr(value, "__module__", None) != module.__name__:
                raise HttpRetrievalError("HTTP symbol must be top-level")
            definition = getattr(value, "__viper_http__", None)
            if not isinstance(definition, HttpDefinition):
                raise HttpRetrievalError("HTTP callable lacks a VIPER decorator")
            if definition.id != spec.id:
                raise HttpRetrievalError("HTTP decorator ID differs")
            if definition.config_type.__name__ != spec.config_type.symbol:
                raise HttpRetrievalError("HTTP config class differs")
            config_source = inspect.getsourcefile(definition.config_type)
            if (
                config_source is None
                or Path(config_source).resolve()
                != (root / spec.config_type.path).resolve()
            ):
                raise HttpRetrievalError("HTTP config source differs")
    except Exception as exc:
        if isinstance(exc, HttpRetrievalError):
            raise
        raise HttpRetrievalError("HTTP module raised during import") from exc
    return cast(HttpCallable[Any], value)


def validate_transport_policy(
    http: HttpDraft | HttpImplementationSpec, policy: HttpRetrievalPolicy
) -> None:
    """Reject a policy whose HTTP-level scope does not match the transport."""
    aria2 = isinstance(http, BuiltinHttpImplementationSpec) and http.id == "aria2"
    if aria2 and policy.request_scope != "probe":
        raise ValueError(
            "aria2 cannot enforce transfer-wide HTTP restrictions; "
            "use HTTPX or explicitly select request_scope='probe' for a trusted source"
        )
    if not aria2 and policy.request_scope == "probe":
        raise ValueError("probe-only HTTP policy requires aria2")


def validate_request_policy(
    request: HttpRequestSpec,
    policy: HttpRetrievalPolicy,
    *,
    redirect_url: HttpUrl | None = None,
) -> None:
    """Check an initial request or a redirect against its original request policy."""
    url = request.url if redirect_url is None else redirect_url
    origin = http_origin(url)
    if url.username is not None or url.password is not None:
        raise HttpRetrievalError("HTTP URL must not contain user information")
    if origin.scheme not in policy.allowed_schemes:
        raise HttpRetrievalError("HTTP request scheme is disallowed")
    if origin.host not in policy.allowed_hosts and not (
        redirect_url is not None
        and policy.allow_https_cross_origin_redirects
        and request.credentials is None
        and request.url.scheme == origin.scheme == "https"
    ):
        raise HttpRetrievalError("HTTP request host is disallowed")
    if origin.port not in policy.allowed_ports:
        raise HttpRetrievalError("HTTP request port is disallowed")
    if (
        request.expected_body_bytes is not None
        and request.expected_body_bytes > policy.max_body_bytes
    ):
        raise HttpRetrievalError("expected HTTP body exceeds the policy limit")


def _resolve_credential(
    reference: EnvSecretRef | None,
    environment: Mapping[str, str],
) -> RuntimeHttpCredential | None:
    """Resolve the required environment secret for transient use."""
    if reference is None:
        return None
    value = environment.get(reference.variable)
    if value is None or value == "":
        raise HttpRetrievalError("required HTTP credential is unavailable")
    return RuntimeHttpCredential(
        header=reference.header,
        prefix=reference.prefix,
        value=value,
    )


def _observe_executable(command: str) -> tuple[Path, FileIdentity]:
    """Locate and fingerprint one external executable."""
    selected = shutil.which(command)
    if selected is None:
        raise HttpRetrievalError(f"required HTTP executable {command!r} is unavailable")
    path = Path(selected).resolve()
    if not path.is_file():
        raise HttpRetrievalError("resolved HTTP executable is not a regular file")
    identity, _ = identify_path(path)
    return path, identity


def observe_aria2() -> BuiltinHttpImplementationSpec:
    """Pin the local aria2 executable when the author selects that transport."""
    _, identity = _observe_executable("aria2c")
    return BuiltinHttpImplementationSpec(
        id="aria2",
        executables=(
            ExternalExecutableSpec(
                executable_id="aria2c",
                command="aria2c",
                sha256=identity.sha256,
                bytes=identity.bytes,
            ),
        ),
    )


def _resolve_executable(spec: ExternalExecutableSpec) -> ResolvedExternalExecutable:
    """Require the observed executable to match its frozen identity."""
    path, identity = _observe_executable(spec.command)
    if identity.bytes != spec.bytes or identity.sha256 != spec.sha256:
        raise HttpRetrievalError("resolved HTTP executable identity differs")
    return ResolvedExternalExecutable(spec=spec, path=path)


def resolve_http(
    repository_root: Path,
    spec: HttpImplementationSpec,
) -> ResolvedHttpImplementation:
    """Validate source and executable identities before one HTTP call."""
    if isinstance(spec, WorkspaceHttpImplementationSpec):
        root = repository_root.resolve()
        implementation_path = root / spec.implementation.path
        _verify_implementation_bytes(
            spec.implementation, implementation_path.read_bytes()
        )
        config_path = root / spec.config_type.path
        verify_config_type_bytes(spec.config_type, config_path.read_bytes())
        _load_workspace_http(root, spec)
        instantiate_config(config_path, spec.config_type, spec.config, HttpConfig)
    executables = tuple(_resolve_executable(value) for value in spec.executables)
    return ResolvedHttpImplementation(spec=spec, external_executables=executables)


def _credential_headers(
    request: HttpRequestSpec,
    credential: RuntimeHttpCredential | None,
    url: HttpUrl,
) -> dict[str, str]:
    """Combine public headers with a credential authorized for this origin."""
    headers = dict(request.headers)
    if credential is None or request.credentials is None:
        return headers
    if http_origin(url) in request.credentials.authorized_origins:
        headers[credential.header] = f"{credential.prefix}{credential.value}"
    return headers


class _BorrowedTransport(httpx.BaseTransport):
    """Share a connection pool while keeping each retrieval's client state local."""

    def __init__(self, transport: httpx.HTTPTransport) -> None:
        self.transport = transport

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Use the stage-owned pool without taking ownership of it."""
        return self.transport.handle_request(request)


def _remaining(context: HttpContext[HttpConfig], started: float) -> float:
    """Return the remaining time in the request's frozen timeout."""
    remaining = context.policy.timeout_seconds - (time.monotonic() - started)
    if remaining <= 0:
        raise HttpRetrievalError("HTTP retrieval exceeded its timeout")
    return remaining


@contextmanager
def _open_response(
    context: HttpContext[HttpConfig],
    started: float,
    *,
    transport: httpx.HTTPTransport | None = None,
    identity_encoding: bool = False,
) -> Iterator[httpx.Response]:
    """Open a policy-checked response, inspecting redirects before contact."""
    current_url = context.request.url
    try:
        with httpx.Client(
            follow_redirects=False,
            trust_env=False,
            transport=None if transport is None else _BorrowedTransport(transport),
            headers={"Accept-Encoding": "identity"} if identity_encoding else None,
        ) as client:
            for redirects in range(context.policy.max_redirects + 1):
                validate_request_policy(
                    context.request,
                    context.policy,
                    redirect_url=current_url if redirects else None,
                )
                remaining = _remaining(context, started)
                with client.stream(
                    context.request.method,
                    str(current_url),
                    headers=_credential_headers(
                        context.request, context.credential, current_url
                    ),
                    timeout=min(
                        remaining,
                        context.policy.inactivity_timeout_seconds or remaining,
                    ),
                ) as response:
                    if response.status_code in _REDIRECT_STATUSES:
                        location = response.headers.get("location")
                        if location is None:
                            raise HttpRetrievalError("HTTP redirect omitted Location")
                        if redirects >= context.policy.max_redirects:
                            raise HttpRetrievalError("HTTP redirect limit exceeded")
                        current_url = _HTTP_URL_ADAPTER.validate_python(
                            urljoin(str(current_url), location)
                        )
                        continue
                    if response.status_code not in context.policy.accepted_statuses:
                        raise HttpRetrievalError("HTTP terminal status is unaccepted")
                    yield response
                    return
    except httpx.TimeoutException as exc:
        raise HttpRetrievalError("HTTP retrieval exceeded its timeout") from exc
    except httpx.HTTPError as exc:
        raise HttpRetrievalError("HTTP request failed") from exc


def _observed_response(response: httpx.Response) -> ObservedHttpResponse:
    """Record the metadata of an actually observed response."""
    return ObservedHttpResponse(
        response_url=_HTTP_URL_ADAPTER.validate_python(str(response.url)),
        status=response.status_code,
        response_headers={
            name: value
            for name, value in response.headers.items()
            if name.lower() in _PERSISTED_RESPONSE_HEADERS
        },
    )


def _httpx_request(
    context: HttpContext[HttpConfig],
    *,
    transport: httpx.HTTPTransport | None = None,
) -> HttpResult:
    """Retrieve one exact response body through a bounded HTTPX client."""
    started = time.monotonic()
    destination = context.destination
    with _open_response(context, started, transport=transport) as response:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=destination.parent, prefix=f".{destination.name}."
        )
        temporary_path = Path(temporary_name)
        try:
            size = 0
            reporter = _progress.active()
            length = response.headers.get("content-length", "")
            total = context.request.expected_body_bytes
            if (
                length.isdigit()
                and response.headers.get("content-encoding", "identity") == "identity"
            ):
                total = int(length)
            next_update = started + 1
            with os.fdopen(descriptor, "wb") as body:
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > context.policy.max_body_bytes:
                        raise HttpRetrievalError("HTTP body exceeds the policy limit")
                    _remaining(context, started)
                    body.write(chunk)
                    if reporter and (now := time.monotonic()) >= next_update:
                        reporter.update(
                            _progress.transfer(size, total, int(size / (now - started)))
                        )
                        next_update = now + 1
                body.flush()
                os.fsync(body.fileno())
            os.replace(temporary_path, destination)
            return HttpResult(body=destination, response=_observed_response(response))
        finally:
            temporary_path.unlink(missing_ok=True)


def _read_summaries(stream: BinaryIO, reporter: _progress.Reporter) -> None:
    """Extract numeric counters only. Child logs can contain signed URLs."""
    for line in stream:
        match = re.match(
            rb"^\[#[0-9a-f]+ (\d{1,20})B/(\d{1,20})B.*? DL:(\d{1,20})B", line
        )
        if match:
            done, total, rate = map(int, match.groups())
            reporter.update(_progress.transfer(done, total, rate))


def _run_aria2(command: list[str], timeout: float) -> int:
    """Drain live summaries without buffering logs or extending the deadline."""
    reporter = _progress.active()
    with subprocess.Popen(
        command,
        stdout=subprocess.PIPE if reporter else subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as process:
        reader = None
        try:
            if reporter and process.stdout:
                reader = Thread(
                    target=_read_summaries, args=(process.stdout, reporter), daemon=True
                )
                reader.start()
            return process.wait(timeout=timeout)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            if reader and reader.is_alive():
                reader.join()


def _aria2_probe(
    context: HttpContext[HttpConfig], started: float
) -> ObservedHttpResponse:
    """Validate a terminal URL within the original request's policy and deadline."""
    with _open_response(context, started, identity_encoding=True) as response:
        observed = _observed_response(response)
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise HttpRetrievalError("aria2 requires identity response encoding")
        length = response.headers.get("content-length")
        if length is not None and int(length) > context.policy.max_body_bytes:
            raise HttpRetrievalError("HTTP body exceeds the policy limit")
        return observed


def _aria2_request(context: HttpContext[HttpConfig]) -> HttpResult:
    """Retrieve a trusted source using pinned aria2 and a capped output file."""
    if context.credential is not None:
        raise HttpRetrievalError("aria2 requires a credential-free trusted source")
    if context.request.headers.get("accept-encoding", "identity").lower() != "identity":
        raise HttpRetrievalError("aria2 requires identity response encoding")
    started = time.monotonic()
    # Enforce the file-size limit in the child before exec, including range writes.
    # aria2 owns its later requests. The receipt records the accepted probe.
    partial_path = context.destination.with_name(f".{context.destination.name}.part")
    if (
        partial_path.is_symlink()
        or partial_path.with_name(partial_path.name + ".aria2").is_symlink()
    ):
        raise HttpRetrievalError("aria2 partial files must not be symlinks")
    if partial_path.exists() and (
        not partial_path.is_file()
        or partial_path.stat().st_size > context.policy.max_body_bytes
    ):
        raise HttpRetrievalError(
            "aria2 partial file exceeds the policy limit or is irregular"
        )
    headers = {"accept-encoding": "identity", **context.request.headers}
    command = [
        sys.executable,
        "-I",
        "-c",
        "import os, resource, sys; n=int(sys.argv[1]); "
        "resource.setrlimit(resource.RLIMIT_FSIZE,(n,n)); "
        "os.execv(sys.argv[2],sys.argv[2:])",
        str(context.policy.max_body_bytes),
        str(context.executables["aria2c"]),
        "--no-conf=true",
        "--no-netrc=true",
        "--all-proxy=",
        "--http-proxy=",
        "--https-proxy=",
        "--ftp-proxy=",
        "--check-certificate=true",
        "--follow-torrent=false",
        "--follow-metalink=false",
        "--http-accept-gzip=false",
        "--use-head=false",
        "--continue=true",
        "--allow-overwrite=true",
        "--auto-file-renaming=false",
        "--file-allocation=none",
        "--split=8",
        "--max-connection-per-server=8",
        "--min-split-size=16M",
        "--max-tries=3",
        "--retry-wait=1",
        "--summary-interval=2" if _progress.active() else "--summary-interval=0",
        "--enable-color=false",
        "--show-console-readout=false",
        "--human-readable=false",
        "--console-log-level=warn",
        "--download-result=hide",
        *(
            (f"--timeout={idle}", f"--connect-timeout={idle}")
            if (idle := context.policy.inactivity_timeout_seconds) is not None
            else ()
        ),
        f"--stop-with-process={os.getpid()}",
        f"--dir={partial_path.parent}",
        f"--out={partial_path.name}",
        *(f"--header={name}: {value}" for name, value in headers.items()),
    ]

    def transfer(response: ObservedHttpResponse) -> int:
        """Keep the same command and deadline when a signed URL expires."""
        return _run_aria2(
            [*command, str(response.response_url)], _remaining(context, started)
        )

    observed = _aria2_probe(context, started)
    try:
        code = transfer(observed)
        # A redirected lease can expire during a long transfer. Refresh once,
        # and only splice partial data with a stable validator or a pinned hash.
        if code == 22 and observed.response_url != context.request.url:
            fresh = _aria2_probe(context, started)
            etag = observed.response_headers.get("etag", "")
            same = (
                etag.startswith('"')
                and etag.endswith('"')
                and etag == fresh.response_headers.get("etag")
                and http_origin(observed.response_url)
                == http_origin(fresh.response_url)
                and observed.response_url.path == fresh.response_url.path
                and observed.response_headers.get("content-length")
                == fresh.response_headers.get("content-length")
            )
            if partial_path.exists() and not (
                same or context.request.expected_body_sha256
            ):
                raise HttpRetrievalError(
                    "aria2 cannot resume an unverified changed source"
                )
            if fresh.response_url != observed.response_url:
                observed = fresh
                if reporter := _progress.active():
                    reporter.update("Refreshing download link")
                code = transfer(observed)
    except subprocess.TimeoutExpired:
        raise HttpRetrievalError("HTTP retrieval exceeded its timeout") from None
    if code:
        raise HttpRetrievalError(f"aria2 transfer failed (exit {code})")
    length = observed.response_headers.get("content-length")
    if length is not None and partial_path.stat().st_size != int(length):
        raise HttpRetrievalError("aria2 body length differs from the HTTP probe")
    os.replace(partial_path, context.destination)
    return HttpResult(body=context.destination, response=observed)


def invoke_http(
    repository_root: Path,
    implementation: ResolvedHttpImplementation,
    request: HttpRequestSpec,
    policy: HttpRetrievalPolicy,
    workspace: Path,
    destination: Path,
    *,
    env: Mapping[str, str] | None = None,
    environment: Mapping[str, str] | None = None,
    _transport: httpx.HTTPTransport | None = None,
) -> HttpResult:
    """Invoke the selected HTTP implementation and verify its result."""
    root = repository_root.resolve()
    try:
        validate_transport_policy(implementation.spec, policy)
    except ValueError as exc:
        raise HttpRetrievalError(str(exc)) from exc
    validate_request_policy(request, policy)
    selected_env = env if environment is None else environment
    credential = _resolve_credential(
        request.credentials,
        os.environ if selected_env is None else selected_env,
    )
    resolved_workspace = workspace.resolve()
    resolved_destination = destination.resolve()
    if not resolved_destination.is_relative_to(resolved_workspace):
        raise HttpRetrievalError("HTTP destination escapes its retrieval workspace")
    if destination.is_symlink():
        raise HttpRetrievalError("HTTP destination must not be a symlink")
    if isinstance(implementation.spec, BuiltinHttpImplementationSpec):
        resolved_destination.parent.mkdir(parents=True, exist_ok=True)
        values = HttpConfig()
        function: HttpCallable[Any] = (
            _aria2_request
            if implementation.spec.id == "aria2"
            else partial(_httpx_request, transport=_transport)
        )
    else:
        workspace_spec = implementation.spec
        values = cast(
            HttpConfig,
            instantiate_config(
                root / workspace_spec.config_type.path,
                workspace_spec.config_type,
                workspace_spec.config,
                HttpConfig,
            ),
        )
        function = _load_workspace_http(root, workspace_spec)
    context = HttpContext(
        request=request,
        credential=credential,
        workspace=resolved_workspace,
        destination=resolved_destination,
        policy=policy,
        config=values,
        executables={
            value.spec.executable_id: value.path
            for value in implementation.external_executables
        },
    )
    started = time.monotonic()
    result = function(context)
    _remaining(context, started)
    if result.body.resolve() != resolved_destination:
        raise HttpRetrievalError("HTTP implementation returned another body path")
    if result.body.is_symlink() or not result.body.is_file():
        raise HttpRetrievalError("HTTP implementation returned no regular body file")
    if result.response.status not in policy.accepted_statuses:
        raise HttpRetrievalError("HTTP terminal status is unaccepted")
    validate_request_policy(request, policy, redirect_url=result.response.response_url)
    if reporter := _progress.active():
        elapsed = time.monotonic() - started
        size = result.body.stat().st_size
        rate = int(size / elapsed) if elapsed else 0
        reporter.update(f"{_progress.transfer(size, size, rate)}  ·  Checking SHA-256")
    try:
        identity, _ = identify_path(result.body)
    except ValueError as exc:
        raise HttpRetrievalError("HTTP body changed during verification") from exc
    if identity.bytes > policy.max_body_bytes:
        raise HttpRetrievalError("HTTP body exceeds the policy limit")
    if (
        request.expected_body_bytes is not None
        and identity.bytes != request.expected_body_bytes
    ):
        raise HttpRetrievalError("HTTP body byte count differs from frozen request")
    if (
        request.expected_body_sha256 is not None
        and identity.sha256 != request.expected_body_sha256
    ):
        raise HttpRetrievalError("HTTP body SHA-256 differs from frozen request")
    return replace(result, identity=identity)
