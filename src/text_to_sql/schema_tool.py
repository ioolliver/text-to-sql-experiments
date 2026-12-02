"""Generate SQL with on-demand inspection of table definitions."""

import json
from collections import Counter
from time import perf_counter

from .baseline import extract_sql, new_prediction
from .llm import LLMError, complete_messages

_TOOL = {
    "type": "function",
    "function": {
        "name": "get_table_schema",
        "description": "Return the database definition (DDL) for one listed table or view.",
        "parameters": {
            "type": "object",
            "properties": {"table_name": {"type": "string", "description": "Name as listed"}},
            "required": ["table_name"],
            "additionalProperties": False,
        },
    },
}


def _tool_result(call: dict, definitions: dict[str, str]) -> dict:
    function = call["function"]
    if function["name"] != _TOOL["function"]["name"]:
        return {"error": "Unknown tool. Use get_table_schema."}
    try:
        arguments = json.loads(function["arguments"])
    except (TypeError, ValueError):
        return {"error": "Arguments must be a JSON object with a table_name string."}
    if not isinstance(arguments, dict) or set(arguments) != {"table_name"}:
        return {"error": "Provide exactly one argument named table_name."}
    table = arguments["table_name"]
    if not isinstance(table, str) or table not in definitions:
        return {"error": "Unknown table. Use a name from the initial list."}
    return {"table_name": table, "ddl": definitions[table]}


def predict_with_schema_tool(
    example: dict[str, str],
    *,
    definitions: dict[str, str],
    dialect: str,
    max_tool_rounds: int,
    **settings,
) -> dict:
    prompt = (
        f"Write a single {dialect} SQL query that answers the question. "
        "Use get_table_schema to inspect the definitions you need. "
        "Return only the final SQL query.\n\n"
        f"Available tables and views: {json.dumps(list(definitions), ensure_ascii=False)}\n\n"
        f"Question:\n{example['question']}"
    )
    prediction = new_prediction(example["id"], prompt)
    messages = [{"role": "user", "content": prompt}]
    rounds = []
    usage_total = Counter()
    started = perf_counter()

    try:
        for index in range(max_tool_rounds + 1):
            tool_choice = "none" if index == max_tool_rounds else "auto"
            step = {"tool_choice": tool_choice}
            rounds.append(step)
            call_started = perf_counter()
            try:
                result = complete_messages(
                    messages=messages, tools=[_TOOL], tool_choice=tool_choice, **settings
                )
            except LLMError as exc:
                step["error"] = str(exc)
                raise
            finally:
                step["latency_ms"] = round((perf_counter() - call_started) * 1000, 3)
            step.update(result)
            for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
                count = (result["usage"] or {}).get(field)
                if type(count) is int:
                    usage_total[field] += count
            prediction["response_model"] = result["response_model"]
            prediction["finish_reason"] = result["finish_reason"]

            calls = result["tool_calls"]
            if not calls:
                if result["finish_reason"] == "tool_calls":
                    raise LLMError("Provider reported a tool turn without calls")
                prediction["response"] = result["response"]
                extract_sql(prediction)
                break
            if tool_choice == "none":
                raise LLMError("Provider returned tool calls after the tool-round limit")
            if result["finish_reason"] == "length":
                raise LLMError("Tool-call response exceeded the output token limit")
            try:
                call_ids = [call["id"] for call in calls]
                if not all(isinstance(call_id, str) and call_id for call_id in call_ids):
                    raise ValueError("Invalid tool call IDs")
                if len(set(call_ids)) != len(calls):
                    raise ValueError("Duplicate tool call IDs")
                outputs = [
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps(_tool_result(call, definitions), ensure_ascii=False),
                    }
                    for call in calls
                ]
            except (KeyError, TypeError, ValueError) as exc:
                raise LLMError("Provider returned malformed tool calls") from exc
            step["tool_results"] = outputs
            messages.append({"role": "assistant", "content": result["response"], "tool_calls": calls})
            messages.extend(outputs)
    except LLMError as exc:
        prediction["error"] = str(exc)

    prediction.update(
        usage=dict(usage_total) or None,
        latency_ms=round((perf_counter() - started) * 1000, 3),
        model_call_count=len(rounds),
        tool_call_count=sum(len(step.get("tool_results", ())) for step in rounds),
        rounds=rounds,
    )
    return prediction
