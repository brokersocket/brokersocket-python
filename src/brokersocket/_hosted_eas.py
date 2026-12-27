"""What the hosted EA helpers send: files to the upload service, source to the compile service, and
the download of a compiled program. No I/O. Both clients share it.

Those services aren't the API: each request goes to a URL from the API's answer, with the grant
made for it or no credential, and never with the API key.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from typing import Any

import httpx

from ._core import Kind, Service, Spec
from ._http import HEADER_CHARACTERS
from .errors import BrokersocketError
from .types import (
    EaCompileUrl,
    EaFileRef,
    EaFileScan,
    EaFileToUpload,
    EaSourceFile,
    EaUploaded,
    EaUploadFile,
    EaUploadGrants,
)


class Upload:
    """The files of one upload_files() call, hashed before anything is sent."""

    def __init__(self, files: Iterable[EaFileToUpload]) -> None:
        self.contents: list[bytes] = []
        self.requested: list[EaUploadFile] = []
        self.refs: list[EaFileRef] = []
        for file in files:
            content = check_content(file["content"])
            name, size, sha256 = file["name"], len(content), hashlib.sha256(content).hexdigest()
            self.contents.append(content)
            self.requested.append(
                {"name": name, "kind": file["kind"], "size": size, "sha256": sha256}
            )
            self.refs.append({"name": name, "size": size, "sha256": sha256})
        if not self.contents:
            raise ValueError("At least one file is required.")

    def specs(self, grants: EaUploadGrants) -> list[Spec]:
        """One PUT for each file, with that file's own grant."""
        url = grants["url"].rstrip("/") + "/v1/files"
        return [
            Spec(
                "upload_file",
                "PUT",
                "",
                Kind.CHANGE,
                body=content,
                content_type="application/octet-stream",
                service=Service(check_service_url(url), check_grant(file["grant"])),
            )
            for file, content in zip(grants["files"], self.contents, strict=True)
        ]

    def result(self, grants: EaUploadGrants, scans: list[EaFileScan]) -> EaUploaded:
        return {
            "upload": grants["upload"],
            "expires_at": grants["expires_at"],
            "files": self.refs,
            "scans": scans,
        }


def check_grant_source(platform: str | None, grant: EaCompileUrl | None) -> None:
    if (platform is None) == (grant is None):
        raise ValueError("Pass either a platform or a grant from create_compile_url().")


def compile_form(sources: Iterable[EaSourceFile], entry_file: str | None) -> tuple[bytes, str]:
    """The multipart body and its content type, encoded by httpx."""
    parts: list[tuple[str, tuple[str, bytes, str]]] = []
    for source in sources:
        name = source["name"]
        if not isinstance(name, str) or not name:  # pyright: ignore[reportUnnecessaryIsInstance]
            raise ValueError("A source file's name is its relative path, such as Experts/Bot.mq5.")
        content = check_content(source["content"])
        parts.append(("source", (name, content, "application/octet-stream")))
    if not parts:
        raise ValueError("At least one source file is required.")
    data = {} if entry_file is None else {"entry_file": entry_file}
    form = httpx.Request("POST", "https://form.invalid", data=data, files=parts)
    return form.read(), form.headers["Content-Type"]


def compile_spec(form: tuple[bytes, str], grant: EaCompileUrl | None) -> Spec:
    if not isinstance(grant, Mapping) or "compile_url" not in grant:
        raise ValueError("The grant is the whole answer of create_compile_url().")
    body, content_type = form
    return Spec(
        "compile",
        "POST",
        "",
        Kind.CHANGE,
        body=body,
        content_type=content_type,
        service=Service(check_service_url(grant["compile_url"]), check_grant(grant.get("grant"))),
    )


def download_spec(download_url: str) -> Spec:
    """A compiled program's download: a read, whose URL is all it needs."""
    service = Service(check_service_url(download_url), None)
    return Spec("download_compiled", "GET", "", Kind.SAFE, returns_bytes=True, service=service)


# These errors never quote the value: a grant, a download URL and a file's contents are private.


def check_content(content: Any) -> bytes:
    if not isinstance(content, bytes):
        raise ValueError("A file's content is bytes.")
    return content


def check_grant(grant: Any) -> str:
    if not isinstance(grant, str) or not HEADER_CHARACTERS.fullmatch(grant):
        raise BrokersocketError("The grant is missing or has a character a header can't carry.")
    return grant


def check_service_url(url: Any) -> str:
    try:
        parsed = httpx.URL(url) if isinstance(url, str) else None
    except (ValueError, httpx.InvalidURL):
        parsed = None
    if parsed is None or parsed.scheme not in ("http", "https") or not parsed.host:
        raise ValueError("The URL isn't an http or https URL.")
    return url
