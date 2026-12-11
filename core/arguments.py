"""JSON Schema offline: nunca descarrega referências externas ao validar argumentos."""
import json

from jsonschema import Draft202012Validator, SchemaError, ValidationError
from referencing import Registry
from referencing.exceptions import NoSuchResource, Unresolvable


def no_remote_resources(uri):
    raise NoSuchResource(ref=uri)


OFFLINE = Registry(retrieve=no_remote_resources)


def bounded(value, max_bytes):
    if len(json.dumps(value, ensure_ascii=False).encode()) > max_bytes:
        raise ValueError("Conteúdo excede o limite")
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > 32:
            raise ValueError("Estrutura demasiado profunda")
        if isinstance(item, dict):
            stack.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)


def check_schema(schema):
    try:
        bounded(schema, 100_000)
        stack = [schema]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                for key, value in item.items():
                    if key in ("$ref", "$dynamicRef", "$recursiveRef") and (not isinstance(value, str) or not value.startswith("#")):
                        raise ValueError("Referências externas não são permitidas")
                    stack.append(value)
            elif isinstance(item, list):
                stack.extend(item)
        Draft202012Validator.check_schema(schema)
    except (SchemaError, RecursionError, TypeError):
        raise ValueError("Schema inválido") from None


def validate_args(schema, arguments):
    try:
        check_schema(schema)
        bounded(arguments, 64_000)
        Draft202012Validator(schema, registry=OFFLINE).validate(arguments)
    except (SchemaError, ValidationError, Unresolvable, RecursionError, TypeError):
        raise ValueError("Argumentos ou referências inválidos") from None
