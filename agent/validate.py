"""Walk retrieved objects to build the set of admissible source IDs."""


def sources(obj):
    if isinstance(obj, dict):
        for k, value in obj.items():
            if k.endswith("_id") and isinstance(value, str):
                yield value
            yield from sources(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from sources(value)
