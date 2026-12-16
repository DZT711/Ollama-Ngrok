"""Reject unsafe generation budgets without modifying native request bytes."""


def _count(value, ceiling):
    if type(value) is not int or not 1 <= value <= ceiling:
        raise ValueError("Missing or out-of-range token budget")
    return value


def _default(parameters, key, fallback=None):
    values = [line.split() for line in parameters.splitlines() if line.split()[:1] == [key]]
    if not values:
        return fallback
    if len(values) != 1 or len(values[0]) != 2:
        raise ValueError("Ambiguous model default")
    return int(values[0][1])


def check_budget(body, metadata, settings, owner_context):
    """Resolve explicit options, Modelfile defaults and the owner's startup context."""
    info = metadata.get("model_info") or {}
    family = info.get("general.architecture") or (metadata.get("details") or {}).get("family")
    native = info.get(f"{family}.context_length", metadata.get("context_length"))
    ceiling = settings["APP_CONTEXT_MAX"]
    if native is not None:
        ceiling = min(ceiling, _count(native, 2**32 - 1))
    options = body.get("options", {})
    parameters = metadata.get("parameters") or ""
    context = options.get("num_ctx")
    if "num_ctx" not in options:
        context = _default(parameters, "num_ctx")
        if context is None and owner_context:
            context = int(owner_context)
    context = _count(context, ceiling)
    if "max_completion_tokens" in body:
        # The reviewed native adapter maps max_tokens only. Do not drop or translate.
        raise ValueError("Unsupported completion budget")
    if "max_tokens" in body:
        generation = body["max_tokens"]
    elif "num_predict" in options:
        generation = options["num_predict"]
    else:
        # Ollama's built-in -1 is unlimited. Require a positive model default or request.
        generation = _default(parameters, "num_predict")
    _count(generation, min(context, settings["APP_GENERATION_MAX"]))
