"""Unit tests for `parallax.strategies.context`."""

from parallax.execution.field_repo import FieldRepo
from parallax.spec import load_spec_from_dict, views
from parallax.strategies.base import StrategyContext
from parallax.strategies.context import build_attack_fill_context, build_turn_context
from parallax.strategies.models import AgentMemory


def _spec():
    return load_spec_from_dict(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/items": {
                    "post": {
                        "operationId": "createItem",
                        "parameters": [
                            {
                                "name": "status",
                                "in": "query",
                                "required": True,
                                "schema": {"type": "string", "enum": ["active", "archived"]},
                            }
                        ],
                        "requestBody": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "code": {"type": "string", "pattern": "^[A-Z]{3}$"},
                                            "name": {"type": "string"},
                                        },
                                    }
                                }
                            }
                        },
                        "responses": {"201": {"description": "ok"}},
                    }
                }
            },
        }
    )


def test_operation_view_surfaces_constraints_and_omits_empty(settings):
    """Turn context exposes param/field constraints and omits empty ones from the prompt."""
    spec = _spec()
    ops = views.operations(spec)
    ctx = StrategyContext(
        spec=spec, relations=[], field_repo=FieldRepo(), settings=settings, operations=ops
    )
    doc = build_turn_context(ctx, AgentMemory(), [])
    op = doc["operations"][0]

    status = next(p for p in op["parameters"] if p["name"] == "status")
    assert status["constraints"] == {"enum": ["active", "archived"]}

    fields = op["request_body"][0]["fields"]
    code = next(f for f in fields if f["json_pointer"] == "/properties/code")
    assert code["constraints"] == {"pattern": "^[A-Z]{3}$"}
    name = next(f for f in fields if f["json_pointer"] == "/properties/name")
    assert "constraints" not in name  # empty constraints are omitted from the prompt


def test_operator_notes_emitted_only_when_access_set(settings):
    """operator_notes appear in the turn context only when an access description is set."""
    spec = _spec()
    ops = views.operations(spec)

    with_access = StrategyContext(
        spec=spec,
        relations=[],
        field_repo=FieldRepo(),
        settings=settings,
        operations=ops,
        access="Account id 50 is out of scope; never call it.",
    )
    doc = build_turn_context(with_access, AgentMemory(), [])
    assert doc["operator_notes"] == "Account id 50 is out of scope; never call it."

    without_access = StrategyContext(
        spec=spec, relations=[], field_repo=FieldRepo(), settings=settings, operations=ops
    )
    assert "operator_notes" not in build_turn_context(without_access, AgentMemory(), [])


def test_compact_relations_shrinks_edges_to_flow_pairs():
    """_compact_relations collapses duplicate edges into token-light from/to/into flow pairs."""
    from parallax.strategies.context import _compact_relations

    rels = [
        {
            "source_key": "createX",
            "target_key": "getX",
            "edge": {
                "source": {
                    "status_code": "201",
                    "media_type": "application/json",
                    "json_pointer": "/properties/id",
                },
                "target": {"type": "parameter", "name": "xId", "location": "path"},
            },
        },
        # a duplicate edge (same flow) collapses
        {
            "source_key": "createX",
            "target_key": "getX",
            "edge": {
                "source": {
                    "status_code": "200",
                    "media_type": "application/json",
                    "json_pointer": "/properties/id",
                },
                "target": {"type": "parameter", "name": "xId", "location": "path"},
            },
        },
        {
            "source_key": "createX",
            "target_key": "updateX",
            "edge": {
                "source": {
                    "status_code": "201",
                    "media_type": "application/json",
                    "json_pointer": "/properties/id",
                },
                "target": {
                    "type": "request_body",
                    "media_type": "application/json",
                    "json_pointer": "/properties/parentId",
                },
            },
        },
    ]
    out = _compact_relations(rels)
    assert {"from": "createX", "to": "getX", "into": "xId", "in": "path"} in out
    assert any(e["to"] == "updateX" and e["into"] == "/properties/parentId" for e in out)
    assert len(out) == 2  # the duplicate getX edge is de-duplicated
    # the verbose source coordinates are gone (token-light)
    assert all("edge" not in e and "status_code" not in e for e in out)


def test_attack_fill_context_renders_id_sets_and_plain_ids(nested_spec, nested_relations, settings):
    """Attack-fill context stringifies victim id-sets and plain ids."""
    ctx = StrategyContext(
        spec=nested_spec,
        relations=nested_relations,
        field_repo=FieldRepo(),
        settings=settings,
        operations=views.operations(nested_spec),
    )
    doc = build_attack_fill_context(
        ctx,
        [
            {"op_key": "getItem", "victim_ids": [{"path:basketId": "b1", "path:itemId": 7}]},
            {"op_key": "listItems", "victim_ids": [3]},
        ],
    )
    pairs = doc["instructions_pairs"]
    assert pairs[0]["victim_ids"] == [{"path:basketId": "b1", "path:itemId": "7"}]
    assert pairs[1]["victim_ids"] == ["3"]
