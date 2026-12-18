"""Build a JSON grammar from the current read-only capability set."""


def record(**fields):
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


def action_schema(payload):
    visible = payload["windows"]
    ids = list(payload["files"])
    choices = []
    for i, view in visible.items():
        lines = [int(row.split("|", 1)[0]) for row in view.split("\n")]
        location = {"type": "integer", "enum": lines}
        choices.append(
            record(
                file={"type": "integer", "const": i},
                start=location,
                end=location,
                code={"type": "string"},
            )
        )
    enum = ["edit"]
    if "staged" in payload:
        enum.append("stage")
    identifier = {"type": "integer", "enum": ids}
    actions = []
    if choices:
        actions.append(
            record(
                action={"type": "string", "enum": enum},
                edits={
                    "type": "array",
                    "items": {"oneOf": choices},
                    "minItems": 1,
                    "maxItems": 4,
                },
            )
        )
    if payload["steps_left"] > 1:
        actions.extend(
            [
                record(
                    action={"const": "read"},
                    file=identifier,
                    line={"type": "integer", "minimum": 1},
                ),
                record(
                    action={"const": "follow"},
                    file=identifier,
                    symbol={"type": "string"},
                ),
                record(action={"const": "search"}, query={"type": "string"}),
            ]
        )
    final = ["stop"]
    if payload.get("staged"):
        final.extend(["commit", "discard"])
    actions.append(record(action={"type": "string", "enum": final}))
    return {"oneOf": actions}
