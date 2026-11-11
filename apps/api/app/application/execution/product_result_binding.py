"""Product selector required by current product tools, using generic relation binding."""

from app.application.execution.result_relation_binding import bind_result_relation


def bound_order_grade(context, handoff, node, dependencies, reader):
    _, keys = bind_result_relation(
        context,
        handoff,
        node,
        dependencies,
        relations=reader.result_relations,
        current_versions=reader.current_versions,
        now=reader.clock(),
    )
    if len(keys) != 1:
        raise ValueError("PRODUCT_SELECTION_REQUIRED")
    (key,) = keys
    if len(key) != 1:
        raise ValueError("PRODUCT_SELECTION_REQUIRED")
    return key[0]
