"""Compare two copies of the OpenAPI document, as parsed JSON (never as bytes).

    python scripts/spec_diff.py OLD NEW [--report FILE]   exit 0 if the same, 1 if not
    python scripts/spec_diff.py --fingerprint FILE         print the document's fingerprint

Exit 2 means there was nothing to compare: a file is missing or isn't JSON, or a document isn't
the API document (no operations, an operation without an id, no error table). The daily job fails
on that instead of reporting it as a change.

The report covers every operation (account, Trade copier, webhook, rules, journal and hosted EA
calls alike), the schemas, and what a general OpenAPI diff doesn't understand: the
`x-brokersocket` extension's error codes and retcodes. The published document is minified and
writes whole numbers without a decimal point, so comparing bytes would report changes that aren't
there.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import traceback
from collections import Counter
from pathlib import Path
from typing import Any, NamedTuple

Json = Any

METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
# Top-level parts of the document the report has its own section for.
OWN_SECTIONS = ("paths", "components", "x-brokersocket")


class DocumentError(Exception):
    """A file that can't be read as the API document."""


class Operation(NamedTuple):
    id: Json  # a str in a valid document
    key: str
    area: str
    body: Json


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("documents", nargs="*", type=Path)
    parser.add_argument("--report", type=Path, help="write a Markdown report here")
    parser.add_argument("--fingerprint", type=Path, help="print the document's fingerprint")
    args = parser.parse_args()

    try:
        if args.fingerprint:
            print(fingerprint(load(args.fingerprint)))
            return 0
        if len(args.documents) != 2:
            parser.error("give OLD and NEW")
        old, new = (load(path) for path in args.documents)
    except DocumentError as error:
        print(error, file=sys.stderr)
        return 2

    lines = report(old, new)
    text = "\n".join(lines) + "\n"
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if old == new else 1


def load(path: Path) -> Json:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise DocumentError(f"{path}: {error}") from error
    problem = invalid(document)
    if problem:
        raise DocumentError(f"{path} is not the API document: {problem}")
    return document


def invalid(document: Json) -> str | None:
    if not is_object(document):
        return "not a JSON object"
    version: Json = document.get("openapi")
    if not isinstance(version, str) or not version.startswith("3."):
        return "no OpenAPI 3 version"
    extension: Json = document.get("x-brokersocket")
    if not (
        is_object(extension)
        and isinstance(extension.get("errors"), list)
        and isinstance(extension.get("retcodes"), list)
    ):
        return "no x-brokersocket errors and retcodes"
    if not is_object(document.get("paths")):
        return "no paths"
    found = operations(document)
    ids = Counter(operation.id for operation in found)
    for operation in found:
        if not isinstance(operation.id, str) or not operation.id:
            return f"{operation.key} has no operationId"
        if ids[operation.id] > 1:
            return f"operationId {operation.id} is used twice"
    return None if found else "no operations"


def is_object(value: Json) -> bool:
    # A plain bool, not a type guard: narrowing Any to a bare dict leaves pyright's strict mode
    # with unknown keys and values.
    return isinstance(value, dict)


def operations(document: Json) -> list[Operation]:
    """Every operation, with its path item's shared parameters, which are part of the call too."""
    found: list[Operation] = []
    paths: dict[str, Json] = document["paths"]
    for path, item in paths.items():
        for method in METHODS:
            operation: Json = item.get(method)
            if operation is None:
                continue
            found.append(
                Operation(
                    id=operation.get("operationId"),
                    key=f"{method.upper()} {path}",
                    area=area(path),
                    body={**operation, "path parameters": item.get("parameters")},
                )
            )
    return found


def area(path: str) -> str:
    """The part of the API a path belongs to: accounts, copiers, webhooks, rules."""
    parts = [part for part in path.split("/") if part]
    if parts and re.fullmatch(r"v\d+", parts[0]):
        parts = parts[1:]
    return parts[0] if parts else "/"


def count_line(document: Json, before: Json) -> str:
    found = operations(document)
    areas = ", ".join(f"{name} {count}" for name, count in Counter(o.area for o in found).items())
    previous = len(operations(before))
    was = "" if previous == len(found) else f" (the snapshot has {previous})"
    return f"{len(found)} operations{was}: {areas}"


def fingerprint(document: Json) -> str:
    """A short hash of the parsed document, the same however it is formatted."""
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()[:12]


def report(old: Json, new: Json) -> list[str]:
    if old == new:
        return [f"The document is unchanged ({fingerprint(new)}, {count_line(new, old)})."]
    lines = [f"The document changed: {fingerprint(old)} to {fingerprint(new)}.", ""]
    lines += operations_section(old, new)
    lines += schemas_section(old, new)
    elsewhere = [key for key in changed_keys(old, new) if key not in OWN_SECTIONS]
    elsewhere += [
        f"components.{key}"
        for key in changed_keys(old.get("components", {}), new.get("components", {}))
        if key != "schemas"
    ]
    if elsewhere:
        lines += ["Also changed: " + ", ".join(elsewhere) + ".", ""]
    lines += section("Error codes", by_key(old, "errors", "code"), by_key(new, "errors", "code"))
    lines += section("Retcodes", by_key(old, "retcodes", "code"), by_key(new, "retcodes", "code"))
    extension_old, extension_new = old.get("x-brokersocket", {}), new.get("x-brokersocket", {})
    others = sorted(
        key
        for key in set(extension_old) | set(extension_new)
        if key not in ("errors", "retcodes") and extension_old.get(key) != extension_new.get(key)
    )
    if others:
        lines += ["### Other x-brokersocket entries", "", "Changed: " + ", ".join(others), ""]
    return lines


def operations_section(old: Json, new: Json) -> list[str]:
    before = {operation.id: operation for operation in operations(old)}
    after = {operation.id: operation for operation in operations(new)}
    lines = ["### Operations", "", count_line(new, old) + ".", ""]
    lines += [f"- added `{name}`: {after[name].key}" for name in after if name not in before]
    for name, operation in before.items():
        now = after.get(name)
        if now is None:
            lines.append(f"- removed `{name}`: {operation.key}")
            continue
        if now.key != operation.key:
            lines.append(f"- moved `{name}`: {operation.key} to {now.key}")
        fields = changed_keys(operation.body, now.body)
        if fields:
            lines.append(f"- changed `{name}` ({now.key}): {', '.join(fields)}")
    return [*lines, ""]


def schemas_section(old: Json, new: Json) -> list[str]:
    before = old.get("components", {}).get("schemas", {})
    after = new.get("components", {}).get("schemas", {})
    lines: list[str] = []
    for name in changed_keys(before, after):
        if name not in before:
            lines.append(f"- added `{name}`")
        elif name not in after:
            lines.append(f"- removed `{name}`")
        else:
            lines.append(f"- changed `{name}`")
    return ["### Schemas", "", *lines, ""] if lines else []


def changed_keys(old: dict[str, Json], new: dict[str, Json]) -> list[str]:
    return sorted(key for key in set(old) | set(new) if old.get(key) != new.get(key))


def by_key(document: Json, table: str, key: str) -> dict[str, Json]:
    entries = document.get("x-brokersocket", {}).get(table, [])
    return {str(entry[key]): entry for entry in entries}


def section(title: str, old: dict[str, Json], new: dict[str, Json]) -> list[str]:
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = sorted(key for key in set(old) & set(new) if old[key] != new[key])
    if not (added or removed or changed):
        return []
    lines = [f"### {title}", ""]
    lines += [f"- added `{key}`: {describe(new[key])}" for key in added]
    lines += [f"- removed `{key}`" for key in removed]
    for key in changed:
        before, after = old[key], new[key]
        fields = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        moves = ", ".join(f"{f} {before.get(f)!r} to {after.get(f)!r}" for f in fields)
        lines.append(f"- changed `{key}`: {moves}")
    return [*lines, ""]


def describe(entry: Json) -> str:
    return ", ".join(f"{k} {v!r}" for k, v in entry.items() if k != "code")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        # Python exits 1 on an uncaught error, which callers read as "the documents differ".
        traceback.print_exc()
        sys.exit(2)
