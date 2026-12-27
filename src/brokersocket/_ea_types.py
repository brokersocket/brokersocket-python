"""What the hosted EA helpers take and return, written by hand: the compile and upload services
aren't in the OpenAPI document. Fields are named as those services send them, and
`brokersocket.types` exports every type here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, TypeAlias, TypedDict

from ._generated.types import EaFileRef

if TYPE_CHECKING:
    from typing_extensions import NotRequired


class EaFileToUpload(TypedDict):
    """A file for `hosted_eas.upload_files()`."""

    name: str
    kind: Literal["expert", "indicator", "data_file"]
    content: bytes


class EaFileScan(TypedDict):
    """The upload service's answer to one file it scanned and stored."""

    status: Literal["clean"] | str
    sha256: str


class EaUploaded(TypedDict):
    """What `hosted_eas.upload_files()` returns. `files` and `scans` are in the order given, and
    each of `files` goes as it is into `attach()` or `replace()`."""

    upload: str
    expires_at: str
    files: list[EaFileRef]
    scans: list[EaFileScan]


class EaSourceFile(TypedDict):
    """A source file for `hosted_eas.compile()`: `name` is its relative path, such as
    `Experts/TrendBot.mq5`, and `content` an .mq5, .mq4, .mqh, resource or .zip file."""

    name: str
    content: bytes


class EaDiagnostic(TypedDict):
    """One of the compiler's messages. `file` is the path as sent, or `Include/...` for the
    standard library."""

    file: str
    line: int | None
    column: int | None
    severity: Literal["error", "warning"] | str
    code: int | None
    message: str


class EaSourceInputOption(TypedDict):
    value: str
    name: str
    label: str | None


class EaSourceInput(TypedDict):
    """One of the program's inputs. `options` lists the values of an enum the source declares."""

    name: str
    mql_type: str
    default: str
    label: str | None
    group: str | None
    options: list[EaSourceInputOption] | None


class EaPreflightWarning(TypedDict):
    code: (
        Literal[
            "web_request_detected",
            "dynamic_web_request",
            "non_https_web_request",
            "custom_indicator_detected",
            "indicator_in_subfolder",
            "missing_magic_input",
        ]
        | str
    )
    message: str


class EaSourceAnalysis(TypedDict):
    """What the source asks for, read from it without running it."""

    inputs: list[EaSourceInput]
    web_requests: list[str]
    has_dynamic_web_request: bool
    custom_indicators: list[str]
    has_magic_input: bool
    preflight_warnings: list[EaPreflightWarning]


class EaCompiled(TypedDict):
    """The source compiled. `download_url` is a secret: it needs no key, and works until
    `expires_at`."""

    status: Literal["compiled"]
    file: str
    entry_file: str
    errors: int
    warnings: int
    diagnostics: list[EaDiagnostic]
    compile_ms: int
    dll_import: bool
    size: int
    sha256: str
    download_url: str
    expires_at: str
    analysis: NotRequired[EaSourceAnalysis]


class EaCompileFailed(TypedDict):
    """The source has errors: `diagnostics` says where."""

    status: Literal["failed"]
    entry_file: str
    errors: int
    warnings: int
    diagnostics: list[EaDiagnostic]
    compile_ms: int
    analysis: NotRequired[EaSourceAnalysis]


# Tell them apart by `status`.
EaCompileResult: TypeAlias = EaCompiled | EaCompileFailed
