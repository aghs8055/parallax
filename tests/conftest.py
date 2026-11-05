"""Shared fixtures: a real petstore spec, a crafted recursive spec, and default settings."""

from pathlib import Path

import pytest

from parallax.settings import Settings
from parallax.spec import load_spec, load_spec_from_dict

_FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def petstore_spec():
    return load_spec(str(_FIXTURES / "petstore_3.0.json"))


@pytest.fixture
def settings():
    return Settings()


@pytest.fixture
def recursive_spec():
    """A tiny spec with a self-referential Category schema + create/read operations.

    create (POST /categories) returns a Category whose `id` should flow into read
    (GET /categories/{categoryId}); `subcategories` is recursive via `$ref`.
    """
    doc = {
        "openapi": "3.0.3",
        "info": {"title": "cats", "version": "1.0.0"},
        "paths": {
            "/categories": {
                "post": {
                    "operationId": "createCategory",
                    "summary": "Create a category",
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"name": {"type": "string"}},
                                }
                            }
                        }
                    },
                    "responses": {
                        "201": {
                            "description": "created",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Category"}
                                }
                            },
                        }
                    },
                }
            },
            "/categories/{categoryId}": {
                "get": {
                    "operationId": "getCategory",
                    "summary": "Read a category",
                    "parameters": [
                        {
                            "name": "categoryId",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "integer", "format": "int64"},
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Category"}
                                }
                            },
                        }
                    },
                }
            },
        },
        "components": {
            "schemas": {
                "Category": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer", "format": "int64"},
                        "name": {"type": "string"},
                        "subcategories": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/Category"},
                        },
                    },
                }
            }
        },
    }
    return load_spec_from_dict(doc, source="<recursive>")


def _json_ok(schema):
    """A 200 JSON response with `schema`."""
    return {"200": {"description": "ok", "content": {"application/json": {"schema": schema}}}}


def _path_param(name):
    """A required string path parameter."""
    return {"name": name, "in": "path", "required": True, "schema": {"type": "string"}}


@pytest.fixture
def nested_spec():
    """A spec with a nested resource and id-less GETs.

    `listBaskets` (GET /baskets) needs no id; `listItems` (GET /baskets/{basketId}/items) needs one;
    `getItem` (GET /baskets/{basketId}/items/{itemId}) needs two that belong together; `search`
    (GET /search) needs a required query value no relation supplies.
    """
    id_list = {
        "type": "array",
        "items": {"type": "object", "properties": {"id": {"type": "string"}}},
    }
    item = {"type": "object", "properties": {"id": {"type": "string"}}}
    doc = {
        "openapi": "3.0.3",
        "info": {"title": "baskets", "version": "1.0.0"},
        "paths": {
            "/baskets": {"get": {"operationId": "listBaskets", "responses": _json_ok(id_list)}},
            "/baskets/{basketId}/items": {
                "get": {
                    "operationId": "listItems",
                    "parameters": [_path_param("basketId")],
                    "responses": _json_ok(id_list),
                }
            },
            "/baskets/{basketId}/items/{itemId}": {
                "get": {
                    "operationId": "getItem",
                    "parameters": [_path_param("basketId"), _path_param("itemId")],
                    "responses": _json_ok(item),
                }
            },
            "/search": {
                "get": {
                    "operationId": "search",
                    "parameters": [
                        {"name": "q", "in": "query", "required": True, "schema": {"type": "string"}}
                    ],
                    "responses": _json_ok(id_list),
                }
            },
        },
    }
    return load_spec_from_dict(doc, source="<nested>")


@pytest.fixture
def nested_relations():
    """Basket ids feed both basket path params; item ids feed `getItem`'s `itemId`."""

    def rel(source, target, name):
        return {
            "source_key": source,
            "target_key": target,
            "edge": {
                "source": {
                    "status_code": "200",
                    "media_type": "application/json",
                    "json_pointer": "/items/properties/id",
                },
                "target": {"type": "parameter", "name": name, "location": "path"},
            },
        }

    return [
        rel("listBaskets", "listItems", "basketId"),
        rel("listBaskets", "getItem", "basketId"),
        rel("listItems", "getItem", "itemId"),
    ]
