from unittest.mock import patch

import pytest

from core.session import arguments


@pytest.mark.parametrize("reference", ["https://external.example/schema", "file:///private/schema", "../other.json"])
def test_schema_references_never_load_external_data(client, reference):
    with patch("urllib.request.urlopen", side_effect=AssertionError("Network forbidden")):
        response = client.post("/scripts/", json={"name": "remote-ref", "content": "pass", "args_schema": {"$ref": reference}})
    assert response.status_code == 422


def test_local_schema_references_still_validate():
    schema = {"$defs": {"count": {"type": "integer"}}, "type": "object", "properties": {"count": {"$ref": "#/$defs/count"}}}
    arguments.validate_args(schema, {"count": 3})
    with pytest.raises(ValueError):
        arguments.validate_args(schema, {"count": "not-integer"})


def test_recursive_schema_and_oversized_arguments_fail_cleanly():
    with pytest.raises(ValueError):
        arguments.validate_args({"$ref": "#"}, {})
    with pytest.raises(ValueError):
        arguments.validate_args({}, {"value": "x" * 64_001})
