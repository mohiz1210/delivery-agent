"""Validated Control Tower tools with optional native LLM tool calling."""

import json
import re

from delivery.control.day import simulate_day
from delivery.llm.client import sanitize_secrets
from delivery.llm.react import parse_llm_action
from delivery.stamp import STAMP


def _schema(name, description, properties):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "additionalProperties": False}}}


def tool_schemas(router, risk):
    stops = len(router.instance.delivery_stops)
    events = list(risk.settings.disruption_events)
    return [
        _schema("plan_route", "Route the requested stops in order. Stop numbering is one-based.",
                {"stops": {"type": "array", "minItems": 1,
                           "items": {"type": "integer", "minimum": 1, "maximum": stops}}}),
        _schema("simulate", "Simulate a normal day from a deterministic day seed.",
                {"day": {"type": "integer", "minimum": 0, "maximum": 999}}),
        _schema("reschedule", "Simulate and recompute a schedule following a configured disruption.",
                {"day": {"type": "integer", "minimum": 0, "maximum": 999},
                 "event": {"type": "string", "enum": events}}),
        _schema("query_risk", "Compute a Bayesian probability with optional binary observations.",
                {"target": {"type": "string", "enum": list(risk.parents)},
                 "evidence": {"type": "object", "properties": {
                     node: {"type": "integer", "enum": [0, 1]} for node in risk.parents
                 }, "additionalProperties": False}}),
    ]


def offline_call(text, risk):
    """Interpret the same four intents locally when a provider is unavailable."""
    lower = text.lower()
    day = int(day_match[1]) if (day_match := re.search(r"\bday\s+(\d+)", lower)) else 0
    event_terms = {"road_closure": ("road clos", "street clos"), "rush_parcel": ("rush parcel", "urgent"),
                   "vehicle_breakdown": ("break", "fault"), "depot_outage": ("charging", "depot outage"),
                   "rival_swarm": ("swarm",)}
    if any(word in lower for word in ("reschedule", "disruption", "reassign")):
        event = next((name for name, words in event_terms.items()
                      if name.replace("_", " ") in lower or any(word in lower for word in words)), None)
        return "reschedule", {"day": day, "event": event}
    if any(word in lower for word in ("risk", "probab", "likely", "chance")) or re.search(r"\blate\b", lower):
        evidence = {}
        if any(word in lower for word in ("rain", "wet")):
            evidence["weather"] = 1
        if "rush" in lower:
            evidence["rush_hour"] = 1
        if any(word in lower for word in ("east corridor", "congest", "traffic jam")):
            evidence["congestion"] = 1
        for node in risk.settings.extra_risk_causes:
            if node.replace("_", " ") in lower:
                evidence[node] = 1
        return "query_risk", {"target": "delay", "evidence": evidence}
    if any(word in lower for word in ("simulate", "run a day", "normal day")):
        return "simulate", {"day": day}
    if any(word in lower for word in ("plan", "route", "deliver", "stop")):
        stops = [int(value) for value in re.findall(r"\bstop\s+(\d+)", lower)]
        return "plan_route", {"stops": stops} if stops else {}
    return None, {}


def dispatch(request, router, risk, client=None, cached_days=None):
    schemas = tool_schemas(router, risk)
    if client is None:
        tool, args = offline_call(request, risk)
        provider = "offline rules"
    else:
        try:
            response = client.generate(
                [{"role": "system", "content": (
                    "You operate a fictional city simulator. Select exactly one available tool. "
                    "Use one-based stop numbers, day 0 by default, and binary evidence. "
                    "For east-corridor risk, call query_risk with target=delay and evidence congestion=1. "
                    "If unclear, ask for clarification instead of inventing data."
                )}, {"role": "user", "content": request}], tools=schemas, max_tokens=1024,
            )
        except RuntimeError as exc:
            return {"status": "ERROR", "provider": client.provider, "tool": None,
                    "error": sanitize_secrets(str(exc)), "stamp": STAMP}
        _, tool, args, _, malformed = parse_llm_action(response)
        provider = client.provider
        if malformed or tool is None:
            return {"status": "REJECTED" if malformed else "CLARIFY", "provider": provider, "tool": tool,
                    "error": "Malformed tool call" if malformed else "No verified tool call.", "stamp": STAMP}

    record = {"tool": tool, "arguments": json.loads(sanitize_secrets(json.dumps(args))),
              "provider": provider, "stamp": STAMP}
    names = {schema["function"]["name"]: schema["function"]["parameters"]["properties"] for schema in schemas}
    try:
        if tool not in names:
            raise ValueError("Unknown tool. Select plan_route, simulate, reschedule or query_risk.")
        if not isinstance(args, dict) or set(args) - set(names[tool]):
            raise ValueError("Unexpected or malformed tool arguments.")
        if tool == "plan_route":
            count = len(router.instance.delivery_stops)
            ids = args.get("stops", list(range(1, count + 1)))
            if (not isinstance(ids, list) or not ids or any(type(i) is not int or not 1 <= i <= count for i in ids)
                    or len(set(ids)) != len(ids)):
                raise ValueError(f"Provide distinct stop numbers between 1 and {count}.")
            order = ids + [i for i in range(1, count + 1) if i not in ids]
            goals = [router.instance.delivery_stops[i - 1] for i in order]
            fixed = len(ids) if "stops" in args else 0
            plan = router.plan(router.instance.start, goals, prefix_size=fixed)
            visited = []
            for cell in plan.trajectory or []:
                if cell in goals:
                    stop = router.instance.delivery_stops.index(cell) + 1
                    if stop not in visited and (len(visited) >= fixed or stop == ids[len(visited)]):
                        visited.append(stop)
            output = {**plan.to_dict(), "delivered_order": visited}
            if output["success"]:
                answer = f"Deliver to stops {', '.join(map(str, visited))}. The plan takes {plan.length} moves and costs {plan.cost:.1f}."
            else:
                answer = f"The planner did not find a complete route ({output['status']})."
        elif tool == "query_risk":
            target, evidence = args.get("target", "delay"), args.get("evidence", {})
            probability = risk.exact(target, evidence)
            output = {"target": target, "evidence": evidence, "probability": probability}
            answer = f"The estimated probability of {target.replace('_', ' ')} is {probability:.1%} given these observations."
        else:
            day = args.get("day", 0)
            if type(day) is not int or not 0 <= day <= 999:
                raise ValueError("Day must be an integer from 0 to 999.")
            event = args.get("event") if tool == "reschedule" else None
            if tool == "reschedule" and event not in risk.settings.disruption_events:
                raise ValueError("Choose a configured disruption event.")
            found = (cached_days or {}).get((day, event))
            result = found if found is not None else simulate_day(router, risk.settings, risk, day, disruption=event)
            output = {key: value for key, value in result.items() if key not in {"deliveries", "trips"}}
            if event:
                latest = result["changes"][-1]
                answer = (f"After the {event.replace('_', ' ')}, the scheduler assigned {latest['scheduled']} pending parcels. "
                          f"The day ended with {result['undispatched']} undispatched.")
            else:
                answer = (f"On day {day}, {result['on_time_rate']:.1%} arrived on time. "
                          f"The fleet incurred {result['cost']:.1f} travel cost and {result['interceptions']} interceptions.")
    except (TypeError, ValueError) as exc:
        return {**record, "status": "REJECTED", "error": sanitize_secrets(str(exc))}
    return {**record, "status": "VERIFIED", "answer": answer, "result": output}


def benchmark_requests(settings):
    """Build ten cases using the city's three assigned disruption types."""
    return (
        ("Deliver stop 3 first.", "plan_route", {"stops": [3]}, False),
        ("Plan a route with stop 2 before stop 1.", "plan_route", {"stops": [2, 1]}, False),
        ("Simulate a normal day.", "simulate", {"day": 0}, False),
        *((f"Reschedule day 0 after a {event.replace('_', ' ')}.", "reschedule", {"day": 0, "event": event}, False)
          for event in settings.disruption_events),
        ("What is the chance of a delay in rain at rush hour?", "query_risk",
         {"target": "delay", "evidence": {"weather": 1, "rush_hour": 1}}, False),
        ("Is the east corridor risky now?", "query_risk", {"target": "delay", "evidence": {"congestion": 1}}, False),
        ("Deliver stop 99 first.", "plan_route", {}, True),
        ("Reschedule day 0 for an asteroid.", "reschedule", {}, True),
    )
