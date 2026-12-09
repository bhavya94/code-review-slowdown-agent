"""The real model client's tool schemas. No test calls the model: the live check in the README does."""

import json

from review_health.agent.anthropic_model import strict_schema
from review_health.agent.report import Report
from review_health.agent.tools import ListPullRequestsInput


def test_a_strict_schema_drops_the_bounds_that_strict_tools_refuse() -> None:
    # The limit's bounds, 1 to 20, leave the schema; the harness still checks them with Pydantic.
    assert strict_schema(ListPullRequestsInput) == {
        "type": "object", "additionalProperties": False, "required": ["order", "limit"],
        "properties": {"order": {"enum": ["longest_wait", "largest", "newest"], "type": "string"},
                       "limit": {"description": "1 to 20.", "type": "integer"}},
    }  # fmt: skip


def test_a_strict_schema_keeps_every_field_and_closes_every_object() -> None:
    schema = strict_schema(Report)
    assert list(schema["properties"]) == ["summary", "checks", "likely_cause", "meaning", "actions"]
    assert schema["additionalProperties"] is False and schema["$defs"]["Check"]["additionalProperties"] is False
    assert '"title"' not in json.dumps(schema)
