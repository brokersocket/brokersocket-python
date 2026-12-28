"""scripts/generate.py: how it prepares the document for the type generator, and what it makes of
the committed snapshot.

- A schema both requests and answers use, enum or object, is open in answers and closed in
  requests, however deeply a request nests it.
- An object declared in place gets a name from its owner and field, never a numbered one.
- Every schema is public in brokersocket.types under its own name.
- Every operation in the snapshot is in OPERATIONS, and an account's operations keep their path
  under the account.
"""

from __future__ import annotations

import ast
import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal, get_args, get_origin

import pytest

import brokersocket.types
from brokersocket._generated.operations import OPERATIONS

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))
ACCOUNT_PREFIX = "/v1/accounts/{account}"
METHODS = ("get", "post", "put", "patch", "delete")


def load_generator() -> Any:
    spec = importlib.util.spec_from_file_location("generate", ROOT / "scripts" / "generate.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


generate = load_generator()


def ref(name: str) -> dict[str, str]:
    return {"$ref": f"#/components/schemas/{name}"}


def body(name: str) -> dict[str, Any]:
    return {"content": {"application/json": {"schema": ref(name)}}}


def document(schemas: dict[str, Any]) -> dict[str, Any]:
    """One operation that takes SettingsInput and answers Settings."""
    return {
        "paths": {
            "/v1/things": {
                "post": {
                    "requestBody": body("SettingsInput"),
                    "responses": {"200": body("Settings")},
                }
            }
        },
        # Renamed to SentRequest whatever the document.
        "components": {"schemas": {"TradeRequest": {"type": "object"}, **schemas}},
    }


SHARED = {
    "Mode": {"type": "string", "enum": ["a", "b"]},
    "Sizing": {
        "type": "object",
        "properties": {"mode": ref("Mode"), "unit": {"type": "string", "enum": ["x", "y"]}},
    },
    "Settings": {"type": "object", "properties": {"sizing": ref("Sizing")}},
    "SettingsInput": {"type": "object", "properties": {"sizing": ref("Sizing")}},
}


def test_a_shared_object_is_open_in_answers_and_closed_in_requests() -> None:
    schemas = generate.prepare(document(SHARED))["components"]["schemas"]

    any_string = {"type": "string"}
    assert schemas["Settings"]["properties"]["sizing"] == ref("Sizing")
    assert schemas["Sizing"]["properties"]["mode"] == ref("Mode")
    assert schemas["Sizing"]["properties"]["unit"] == {
        "anyOf": [{"type": "string", "enum": ["x", "y"]}, any_string]
    }
    assert schemas["Mode"] == {"anyOf": [{"type": "string", "enum": ["a", "b"]}, any_string]}

    assert schemas["SettingsInput"]["properties"]["sizing"] == ref("SizingParam")
    assert schemas["SizingParam"]["properties"]["mode"] == ref("ModeParam")
    assert schemas["SizingParam"]["properties"]["unit"] == {"type": "string", "enum": ["x", "y"]}
    assert schemas["ModeParam"] == {"type": "string", "enum": ["a", "b"]}


def test_a_closed_copy_never_takes_an_existing_name() -> None:
    schemas = {**SHARED, "SizingParam": {"type": "object", "properties": {}}}
    with pytest.raises(SystemExit, match="SizingParam"):
        generate.prepare(document(schemas))


def test_an_object_declared_in_place_is_named_after_its_owner_and_field() -> None:
    headers = {"type": "object", "properties": {"content-type": {"type": "string"}}}
    schemas = {
        "Settings": {
            "type": "object",
            "properties": {
                "response": {"type": "object", "properties": {"headers": headers}},
                "headers": headers,
            },
        },
        "SettingsInput": {"type": "object", "properties": {}},
    }
    prepared = generate.prepare(document(schemas))["components"]["schemas"]

    assert prepared["Settings"]["properties"] == {
        "response": ref("SettingsResponse"),
        "headers": ref("SettingsHeaders"),
    }
    assert prepared["SettingsResponse"]["properties"]["headers"] == ref("SettingsResponseHeaders")
    assert prepared["SettingsResponseHeaders"]["properties"] == headers["properties"]

    schemas["SettingsHeaders"] = {"type": "object", "properties": {}}
    with pytest.raises(SystemExit, match="SettingsHeaders"):
        generate.prepare(document(schemas))


# The committed snapshot, as the type generator sees it.


def schema_refs(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref":
                yield value.removeprefix("#/components/schemas/")
            else:
                yield from schema_refs(value)
    elif isinstance(node, list):
        for item in node:
            yield from schema_refs(item)


def reached(schemas: dict[str, Any], roots: Iterator[str]) -> set[str]:
    seen: set[str] = set()
    todo = list(roots)
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(schema_refs(schemas[name]))
    return seen


def is_open(node: dict[str, Any]) -> bool:
    return {"type": "string"} in node.get("anyOf", [])


def closed_string_enums(node: Any) -> Iterator[list[Any]]:
    """Each string enum that isn't a branch of an open enum."""
    if isinstance(node, dict):
        if is_open(node):
            return
        values = node.get("enum")
        if isinstance(values, list) and all(isinstance(v, str) or v is None for v in values):
            yield values
        for value in node.values():
            yield from closed_string_enums(value)
    elif isinstance(node, list):
        for item in node:
            yield from closed_string_enums(item)


def open_enums(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        if is_open(node):
            yield node
        for value in node.values():
            yield from open_enums(value)
    elif isinstance(node, list):
        for item in node:
            yield from open_enums(item)


def test_answers_are_open_and_requests_closed_in_the_snapshot() -> None:
    prepared = generate.prepare(SNAPSHOT)
    schemas = prepared["components"]["schemas"]
    operations = [item[m] for item in prepared["paths"].values() for m in METHODS if m in item]
    answers = reached(schemas, schema_refs([op["responses"] for op in operations]))
    requests = reached(schemas, schema_refs([op.get("requestBody") for op in operations]))

    assert answers
    assert requests
    assert not answers & requests, "a request reaches a schema answers use"
    for name in answers:
        assert list(closed_string_enums(schemas[name])) == [], name
    for name in requests:
        assert list(open_enums(schemas[name])) == [], name


# The types of the hosted EA helpers and the Partner API, which the document doesn't have.
HELPER_TYPES = {
    "EaSourceAnalysis",
    "EaCompileFailed",
    "EaCompileResult",
    "EaCompiled",
    "EaDiagnostic",
    "EaFileToUpload",
    "EaSourceInput",
    "EaSourceInputOption",
    "EaPreflightWarning",
    "EaFileScan",
    "EaSourceFile",
    "EaUploaded",
    "PartnerAccount",
    "PartnerAccountCreate",
    "PartnerAccountDeleted",
    "PartnerAccountList",
    "PartnerAccountStatus",
    "PartnerAccountStatusReason",
    "PartnerAccountUpdate",
    "PartnerCapacity",
    "PartnerCapacityEnvironment",
    "PartnerCredentials",
    "PartnerCredentialsUpdate",
    "PartnerDelivery",
    "PartnerDeliveryAttempt",
    "PartnerDeliveryDetail",
    "PartnerDeliveryPage",
    "PartnerDeliveryState",
    "PartnerEnvironmentStatus",
    "PartnerEvent",
    "PartnerEventAccount",
    "PartnerEventPatternParam",
    "PartnerEventType",
    "PartnerPlatform",
    "PartnerServer",
    "PartnerServerCheck",
    "PartnerServerList",
    "PartnerTradeDisabledReason",
    "PartnerWebhook",
    "PartnerWebhookCreate",
    "PartnerWebhookDeleted",
    "PartnerWebhookList",
    "PartnerWebhookStatus",
    "PartnerWebhookUpdate",
    "PartnerWebhookWithSecret",
}


def test_every_schema_is_public_under_its_own_name() -> None:
    schemas = set(generate.prepare(SNAPSHOT)["components"]["schemas"])
    tree = ast.parse((ROOT / "src" / "brokersocket" / "_generated" / "types.py").read_text())
    generated: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            generated.add(node.name)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            generated.add(node.target.id)
        elif isinstance(node, ast.Assign):
            generated.update(t.id for t in node.targets if isinstance(t, ast.Name))
    public = {name for name in vars(brokersocket.types) if not name.startswith("_")}

    assert generated == schemas, "the type generator named a type the document doesn't"
    assert public == generated | HELPER_TYPES
    assert "TradeRequest" not in public, "the SDK's TradeRequest is the recorded request"


def literal_values(alias: Any) -> set[str]:
    return {
        value for arg in get_args(alias) if get_origin(arg) is Literal for value in get_args(arg)
    }


def test_webhook_types_include_the_rules_events() -> None:
    events = literal_values(brokersocket.types.WebhookEventType)
    patterns = literal_values(brokersocket.types.WebhookEventPattern)

    assert {
        "rule.triggered",
        "rule.warning",
        "rule.locked",
        "rule.unlocked",
        "rule.attention",
    } <= events
    assert {"rules.*", "rule.*"} <= patterns


def test_every_operation_in_the_snapshot_is_listed() -> None:
    documented = {
        (method.upper(), template, item[method]["operationId"])
        for template, item in SNAPSHOT["paths"].items()
        for method in METHODS
        if method in item
    }
    listed = {(op.method, op.template, op.id) for op in OPERATIONS}

    assert listed == documented
    assert len(OPERATIONS) == len({op.id for op in OPERATIONS})
    for op in OPERATIONS:
        if op.template.startswith(f"{ACCOUNT_PREFIX}/") or op.template == ACCOUNT_PREFIX:
            assert ACCOUNT_PREFIX + op.path.rstrip("/") == op.template.rstrip("/"), op.id
        else:
            assert op.path == op.template, op.id
