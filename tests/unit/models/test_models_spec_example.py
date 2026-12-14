"""The example collection from docs/DATA_MODEL.md section 3 loads and round-trips."""

import json

from requester.core.models import (
    Collection,
    Folder,
    Request,
    find_item,
    from_json,
    iter_items,
    path_names,
    to_json,
)

# Copied verbatim from docs/DATA_MODEL.md section 3 ("Пример файла коллекции").
SPEC_COLLECTION = """
{
  "schema": "requester.collection/1",
  "id": "3f2a9c1e-5b7d-4c1a-9a51-0d7f3e2b8c10",
  "name": "Petstore API",
  "description": "Demo API",
  "auth": {"type": "bearer", "configs": {"bearer": {"token": "{{token}}"}}},
  "variables": [
    {"key": "baseUrl", "value": "https://petstore.example.com/v1"}
  ],
  "items": [
    {
      "kind": "folder",
      "id": "b1c2d3e4-0000-4000-8000-000000000001",
      "name": "pets",
      "items": [
        {
          "kind": "request",
          "id": "b1c2d3e4-0000-4000-8000-000000000002",
          "name": "Get pet",
          "method": "GET",
          "url": {
            "raw": "{{baseUrl}}/pets/:id?limit=10",
            "query": [
              {"key": "limit", "value": "10"},
              {"key": "debug", "value": "true", "enabled": false}
            ],
            "path_variables": [{"key": "id", "value": "42"}]
          },
          "headers": [{"key": "Accept", "value": "application/json"}]
        }
      ]
    }
  ]
}
"""


def test_spec_collection_loads() -> None:
    c = from_json(SPEC_COLLECTION, Collection)
    assert c.name == "Petstore API"
    assert c.auth.type == "bearer"
    assert c.auth.configs["bearer"]["token"] == "{{token}}"
    assert c.variables[0].key == "baseUrl"
    folder = c.items[0]
    assert isinstance(folder, Folder)
    request = folder.items[0]
    assert isinstance(request, Request)
    assert request.method == "GET"
    assert request.url.query[1].enabled is False
    assert request.url.path_variables[0].value == "42"
    assert request.headers[0].key == "Accept"
    # Defaults that are absent from the file:
    assert folder.auth.type == "inherit"
    assert request.auth.type == "inherit"
    assert request.settings.max_redirects == 10
    assert request.settings.encode_url is True


def test_spec_collection_detected_without_type() -> None:
    assert from_json(SPEC_COLLECTION) == from_json(SPEC_COLLECTION, Collection)


def test_spec_collection_serializes_back_to_same_data() -> None:
    c = from_json(SPEC_COLLECTION, Collection)
    # The example has no default-valued fields except "method": "GET" (a default), so
    # compare after dropping it from the source.
    expected = json.loads(SPEC_COLLECTION)
    del expected["items"][0]["items"][0]["method"]
    assert json.loads(to_json(c)) == expected


def test_spec_collection_tree_helpers() -> None:
    c = from_json(SPEC_COLLECTION, Collection)
    assert [i.name for i in iter_items(c)] == ["pets", "Get pet"]
    found = find_item(c, "b1c2d3e4-0000-4000-8000-000000000002")
    assert found is not None
    assert [f.name for f in found[1]] == ["pets"]
    assert path_names(c, found[0]) == ["pets", "Get pet"]
