#!/usr/bin/env python3
"""Typed request models for the Carbon operations we call, from Carbon's OpenAPI spec.

Carbon serves its API description at ``GET {base}/api/v1/openapi.json`` (it is
generated at runtime and is not in Carbon's repository). This script reads it
from a file or URL and:

* ``--out FILE``: writes pydantic models (``extra="forbid"``) for every
  operation in ``mfgr.carbon.http_backend.OPERATIONS``;
* ``--check``: compares the hand-written ``REQUEST_MODELS`` with the spec and
  exits 1 on a drift (a field we send that the spec does not have, a required
  field we cannot send, an enum value we use that is no longer allowed);
* ``--manifest FILE``: also checks every operation name against Carbon's
  ``tool-manifest.digest.json`` (names only; the digest holds no schemas).

Usage:
    python scripts/gen_carbon_ops.py --spec openapi.json --check
    CARBON_API_KEY=crbn_... python scripts/gen_carbon_ops.py --spec https://host/api/v1/openapi.json --out ops.py
"""

from __future__ import annotations

import argparse
import json
import keyword
import os
import re
import sys
import typing
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


# ---------------------------------------------------------------- spec loading


def load_spec(src: str, api_key: str | None = None) -> dict:
    if re.match(r"^https?://", src):
        import httpx
        headers = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        r = httpx.get(src, headers=headers, timeout=30)
        r.raise_for_status()
        return r.json()
    return json.loads(Path(src).read_text(encoding="utf-8"))


def _resolve(spec: dict, node: Any, depth: int = 0) -> Any:
    if depth > 50:
        raise ValueError("schema $ref nesting too deep")
    if isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        if not ref.startswith("#/"):
            raise ValueError(f"external $ref not supported: {ref}")
        target: Any = spec
        for part in ref[2:].split("/"):
            target = target[part.replace("~1", "/").replace("~0", "~")]
        return _resolve(spec, target, depth + 1)
    return node


def _merge_all_of(spec: dict, schema: dict) -> dict:
    schema = _resolve(spec, schema)
    if "allOf" not in schema:
        return schema
    out: dict[str, Any] = {"type": "object", "properties": {}, "required": []}
    for part in schema["allOf"]:
        p = _merge_all_of(spec, part)
        out["properties"].update(p.get("properties", {}))
        out["required"] += p.get("required", [])
    return out


def args_schema(spec: dict, op: str) -> dict | None:
    """The input schema for ``module/operation`` (unwrapping a ``{"args": ...}`` body)."""
    item = spec.get("paths", {}).get(f"/api/v1/{op}") or spec.get("paths", {}).get(f"/{op}")
    if not item or "post" not in item:
        return None
    body = _resolve(spec, item["post"].get("requestBody", {}))
    schema = _resolve(spec, body.get("content", {}).get("application/json", {}).get("schema", {}))
    schema = _merge_all_of(spec, schema)
    props = schema.get("properties", {})
    if set(props) == {"args"} or ("args" in props and "args" in schema.get("required", [])):
        schema = _merge_all_of(spec, props["args"])
    return schema


def _variants(spec: dict, s: dict) -> list[dict]:
    s = _resolve(spec, s)
    for k in ("anyOf", "oneOf"):
        if k in s:
            return [v for sub in s[k] for v in _variants(spec, sub)]
    return [s]


def _non_null(spec: dict, s: dict) -> tuple[list[dict], bool]:
    vs = _variants(spec, s)
    nullable = any(v.get("type") == "null" or (isinstance(v.get("type"), list) and "null" in v["type"])
                   or v.get("nullable") or None in (v.get("enum") or []) for v in vs)
    out = []
    for v in vs:
        t = v.get("type")
        if t == "null":
            continue
        if isinstance(t, list):
            v = {**v, "type": [x for x in t if x != "null"]}
            if len(v["type"]) == 1:
                v["type"] = v["type"][0]
        out.append(v)
    return out, nullable


# ---------------------------------------------------------------- generation


def _py_type(spec: dict, s: dict, name_hint: str, extra_models: list[str]) -> str:
    vs, nullable = _non_null(spec, s)
    parts = []
    for v in vs:
        if "enum" in v:
            vals = [x for x in v["enum"] if x is not None]
            parts.append("Literal[" + ", ".join(json.dumps(x) for x in vals) + "]")
            continue
        t = v.get("type")
        if t == "string":
            parts.append("str")
        elif t == "integer":
            parts.append("int")
        elif t == "number":
            parts.append("float")
        elif t == "boolean":
            parts.append("bool")
        elif t == "array":
            parts.append(f"list[{_py_type(spec, v.get('items', {}), name_hint + 'Item', extra_models)}]")
        elif t == "object" and v.get("properties"):
            extra_models.append(_model(spec, name_hint, v, extra_models))
            parts.append(name_hint)
        elif t == "object":
            parts.append("dict[str, Any]")
        else:
            parts.append("Any")
    parts = list(dict.fromkeys(parts)) or ["Any"]
    out = " | ".join(parts)
    return out + " | None" if nullable and out != "Any" else out


def _field_args(s: dict) -> list[str]:
    s = {k: v for k, v in s.items() if not isinstance(v, (dict, list)) or k == "pattern"}
    out = []
    for key, arg in (("minLength", "min_length"), ("maxLength", "max_length"), ("minimum", "ge"),
                     ("maximum", "le"), ("exclusiveMinimum", "gt"), ("exclusiveMaximum", "lt"),
                     ("pattern", "pattern")):
        if key in s and not isinstance(s[key], bool):
            out.append(f"{arg}={s[key]!r}")
    return out


def _model(spec: dict, name: str, schema: dict, extra_models: list[str]) -> str:
    schema = _merge_all_of(spec, schema)
    req = set(schema.get("required", []))
    lines = [f"class {name}(_Args):"]
    props = schema.get("properties", {})
    if not props:
        lines.append("    pass")
    for prop, ps in props.items():
        py_name = prop if prop.isidentifier() and not keyword.iskeyword(prop) else None
        if py_name is None:
            lines.append(f"    # skipped {prop!r}: not a Python identifier")
            continue
        sub = name + prop[:1].upper() + prop[1:]
        t = _py_type(spec, ps, sub, extra_models)
        vs, _ = _non_null(spec, ps)
        fargs = _field_args(vs[0]) if len(vs) == 1 else []
        if prop in req:
            lines.append(f"    {py_name}: {t}" + (f" = Field({', '.join(fargs)})" if fargs else ""))
        else:
            if "None" not in t and t != "Any":
                t += " | None"
            lines.append(f"    {py_name}: {t} = " + (f"Field(default=None, {', '.join(fargs)})" if fargs else "None"))
    return "\n".join(lines)


def class_name(op: str) -> str:
    _, name = op.split("/")
    return name[:1].upper() + name[1:] + "Args"


def generate(spec: dict, ops: list[str]) -> str:
    header = [
        '"""Request models generated by scripts/gen_carbon_ops.py from Carbon\'s OpenAPI spec. Do not edit."""',
        "", "from __future__ import annotations", "", "from typing import Any, Literal", "",
        "from pydantic import BaseModel, ConfigDict, Field", "", "",
        "class _Args(BaseModel):", '    model_config = ConfigDict(extra="forbid")', "", "",
    ]
    body: list[str] = []
    missing = []
    for op in ops:
        schema = args_schema(spec, op)
        if schema is None:
            missing.append(op)
            continue
        extra: list[str] = []
        main = _model(spec, class_name(op), schema, extra)
        body += extra + [main]
    table = ["REQUEST_MODELS = {"] + [f"    {op!r}: {class_name(op)}," for op in ops if op not in missing] + ["}"]
    text = "\n".join(header) + "\n\n\n".join(body) + "\n\n\n" + "\n".join(table) + "\n"
    if missing:
        text += "\n# operations not in the spec: " + ", ".join(missing) + "\n"
    return text


# ---------------------------------------------------------------- drift check


def _literal_values(annotation: Any) -> set | None:
    vals: set = set()
    found = False
    for a in (typing.get_args(annotation) or ()):
        sub = _literal_values(a)
        if sub is not None:
            vals |= sub
            found = True
    if typing.get_origin(annotation) is typing.Literal:
        return set(typing.get_args(annotation))
    return vals if found else None


def _nested_model(annotation: Any):
    from pydantic import BaseModel
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation, False
    for a in typing.get_args(annotation) or ():
        m, is_list = _nested_model(a)
        if m is not None:
            return m, is_list or typing.get_origin(annotation) is list
    return None, False


def check_model(spec: dict, model, schema: dict, where: str) -> list[str]:
    problems: list[str] = []
    schema = _merge_all_of(spec, schema)
    props = schema.get("properties", {})
    required = set(schema.get("required", []))
    fields = model.model_fields
    if props or schema.get("additionalProperties") is False:
        for name, f in fields.items():
            key = f.alias or name
            if key not in props:
                problems.append(f"{where}: we send {key!r}, the spec has no such field")
    for r in sorted(required - {f.alias or n for n, f in fields.items()}):
        problems.append(f"{where}: the spec requires {r!r}, our model cannot send it")
    for name, f in fields.items():
        key = f.alias or name
        if key not in props:
            continue
        vs, _ = _non_null(spec, props[key])
        allowed: set | None = None
        for v in vs:
            if "enum" in v:
                allowed = (allowed or set()) | {x for x in v["enum"] if x is not None}
            elif v.get("type") == "array" and "enum" in _resolve(spec, v.get("items", {})):
                pass
        ours = _literal_values(f.annotation)
        if allowed is not None and ours is not None and not ours <= allowed:
            problems.append(f"{where}.{key}: we may send {sorted(ours - allowed)}, the spec allows {sorted(allowed)}")
        sub, is_list = _nested_model(f.annotation)
        if sub is not None:
            for v in vs:
                target = _resolve(spec, v.get("items", {})) if v.get("type") == "array" else v
                if target.get("properties"):
                    problems += check_model(spec, sub, target, f"{where}.{key}")
                    break
    return problems


def check(spec: dict) -> list[str]:
    from mfgr.carbon.http_backend import REQUEST_MODELS
    problems: list[str] = []
    for op, model in REQUEST_MODELS.items():
        schema = args_schema(spec, op)
        if schema is None:
            problems.append(f"{op}: not in the spec")
            continue
        problems += check_model(spec, model, schema, op)
    return problems


def check_manifest(path: str) -> list[str]:
    from mfgr.carbon.http_backend import REQUEST_MODELS
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    tools = data.get("tools", []) if isinstance(data, dict) else data
    names = {t.get("name") for t in tools if isinstance(t, dict)}  # "<module>_<operation>"
    out = []
    for op in REQUEST_MODELS:
        module, name = op.split("/")
        if f"{module}_{name}" not in names:
            out.append(f"{op}: not in the tool manifest")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", required=True, help="openapi.json path or URL")
    ap.add_argument("--out", help="write generated models here")
    ap.add_argument("--check", action="store_true", help="compare our request models with the spec")
    ap.add_argument("--manifest", help="Carbon tool-manifest.digest.json to check operation names against")
    a = ap.parse_args(argv)
    spec = load_spec(a.spec, os.environ.get("CARBON_API_KEY"))
    from mfgr.carbon.http_backend import REQUEST_MODELS
    rc = 0
    if a.out:
        Path(a.out).write_text(generate(spec, list(REQUEST_MODELS)), encoding="utf-8")
        print(f"wrote {a.out} ({len(REQUEST_MODELS)} operations)")
    problems: list[str] = []
    if a.check:
        problems += check(spec)
    if a.manifest:
        problems += check_manifest(a.manifest)
    for p in problems:
        print("DRIFT", p)
    if a.check or a.manifest:
        print(f"{len(problems)} problems in {len(REQUEST_MODELS)} operations")
        rc = 1 if problems else 0
    return rc


if __name__ == "__main__":
    sys.exit(main())
