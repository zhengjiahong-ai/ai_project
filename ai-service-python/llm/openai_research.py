"""OpenAI transport for the research graph's bounded model requests."""

from dataclasses import replace
import logging

import requests

from llm.client import CompletionHTTPClient
from llm.provider import DEFAULT_RESEARCH_OUTPUT_TOKENS
from llm.responses_transport import API_KEY


logger = logging.getLogger(__name__)

SHARED_EXPERIMENT_STRICT_FORMAT = "shared_binary_factorial_strict_v1"
SHARED_EXPERIMENT_STRICT_BUDGET_FORMAT = "shared_binary_factorial_strict_v2"
SHARED_EXPERIMENT_STRICT_STATE_FORMAT = "shared_binary_factorial_strict_v3"
SHARED_EXPERIMENT_STRICT_PREPARATION_FORMAT = "shared_binary_factorial_strict_v4"
SHARED_EXPERIMENT_STRICT_CLONE_FORMAT = "shared_binary_factorial_strict_v5"
SHARED_EXPERIMENT_STRICT_REPAIR_FORMAT = "shared_experiment_scoped_replacements_v2"


def _shared_experiment_openai_schema(schema, *, omit_empty_minimum=False):
    """Project the frozen experiment schema to the OpenAI Responses subset."""
    projected = {}
    for keyword, value in schema.items():
        if keyword in ("if", "then", "else", "uniqueItems"):
            # The unchanged local schema still enforces these constraints.
            continue
        if omit_empty_minimum and keyword == "minItems" and value == 0:
            continue
        if keyword in ("properties", "$defs"):
            value = {name: _shared_experiment_openai_schema(child, omit_empty_minimum=omit_empty_minimum)
                     for name, child in value.items()}
        elif keyword == "items":
            value = _shared_experiment_openai_schema(value, omit_empty_minimum=omit_empty_minimum)
        elif keyword == "anyOf":
            value = [_shared_experiment_openai_schema(child, omit_empty_minimum=omit_empty_minimum) for child in value]
        elif keyword == "const":
            projected.update(type={str: "string", int: "integer"}[type(value)], enum=[value])
            continue
        projected[keyword] = value
    return projected


def _constrain_shared_preparation_budget(schema):
    """Expose the existing cumulative preparation budget rule to constrained decoding."""
    budgets = schema["properties"]["budgets"]
    row = budgets["items"]
    # Decode allocation before scope and matching, which depend on that choice.
    properties = {name: value for name, value in row["properties"].items() if name != "allocation"}
    budgets["items"] = {"anyOf": [
        {**row, "properties": {"allocation": {"type": "string", "enum": ["single"]}, **properties}},
        {**row, "properties": {
            "allocation": {"type": "string", "enum": ["shared_preparation_total"]},
            **properties,
            "scope": {"type": "string", "enum": ["shared"]},
            "unit": {"type": "string", "enum": ["wall_seconds"]},
            "matching": {"type": "string", "enum": ["native"]},
            "groups": {**properties["groups"], "maxItems": 0},
            "cap": {"type": "number", "exclusiveMinimum": 0},
        }},
    ]}


def scoped_experiment_schema(schema, *, omit_empty_minimum=False):
    projected = _shared_experiment_openai_schema(schema, omit_empty_minimum=omit_empty_minimum)
    _constrain_shared_preparation_budget(projected)
    return projected


class OpenAIResearchLLM(CompletionHTTPClient):
    provider = "openai"
    provider_label = "OpenAI"
    request_flags = {"allow_redirects": False}

    def __init__(self, *, model, api_key, timeout_seconds):
        super().__init__(model=model, api_key=api_key, timeout_seconds=timeout_seconds,
                         base_url="https://api.openai.com/v1")

    def configured_key(self):
        return self.api_key

    def _counted_context(self, messages):
        return {
            "model": self.model, "input": messages, "text": {"format": {"type": "json_object"}},
            "truncation": "disabled", "reasoning": {"effort": "low"},
        }

    def _counted_request(self, request):
        body = request.extra_body
        cap = body.get("max_tokens")
        if (body.get(API_KEY) == "responses" and not request.stop and request.messages
                and isinstance(body.get("response_format"), dict)
                and body["response_format"].get("type") == "json_schema"
                and type(cap) is int and cap > 0):
            return request
        if (request.stop or not request.messages or body.get("response_format") != {"type": "json_object"}
                or API_KEY in body or type(cap) is not int or cap <= 0):
            raise ValueError("Counted audit requires bounded JSON-object Responses input")
        return replace(request, extra_body={API_KEY: "responses", "response_format": body["response_format"],
                                            "max_tokens": cap})

    def count_audit_input(self, request):
        from llm.deadline import call_with_deadline
        from services.operation_control import check_cancelled

        request = self._counted_request(request)
        check_cancelled()
        if not self.configured_key():
            return None
        timeout = min(10, self.timeout_seconds, request.timeout_seconds or self.timeout_seconds)
        payload = self.adapt_payload(self.build_responses_payload(request.messages, request.extra_body),
                                     responses_mode=True)
        context = {key: value for key, value in payload.items() if key not in {"store", "max_output_tokens"}}
        try:
            response = call_with_deadline(lambda: requests.post(
                f"{self.base_url}/responses/input_tokens",
                headers={"Authorization": f"Bearer {self.configured_key()}"},
                json=context,
                timeout=timeout,
                **self.request_flags,
            ), timeout)
            if response.status_code != 200:
                logger.info("OpenAI audit input count returned HTTP %s", response.status_code)
                return None
            body = response.json()
        except (requests.RequestException, TimeoutError, ValueError) as error:
            logger.info("OpenAI audit input count failed: %s", type(error).__name__)
            return None
        if isinstance(body, dict) and body.get("object") == "response.input_tokens":
            count = body.get("input_tokens")
            if type(count) is int and count > 0:
                return count
        logger.info("OpenAI audit input count returned no positive count")
        return None

    def invoke_counted_audit(self, request):
        return self.invoke(self._counted_request(request))

    def build_responses_payload(self, messages, options):
        if options.get("response_format") == {"type": "json_object"}:
            if set(options) != {API_KEY, "response_format", "max_tokens"} or options[API_KEY] != "responses":
                raise ValueError("Invalid OpenAI counted audit transport")
            return {**self._counted_context(messages), "max_output_tokens": options["max_tokens"], "store": False}
        return super().build_responses_payload(messages, options)

    def adapt_payload(self, payload, *, responses_mode):
        # The graph validates returned objects against its own schema, including
        # optional fields and constraints outside OpenAI's strict subset.
        if responses_mode:
            format_spec = payload["text"]["format"]
            if format_spec == {"type": "json_object"}:
                return payload
            format_name = format_spec["name"]
            if format_name == SHARED_EXPERIMENT_STRICT_FORMAT:
                format_spec = {**format_spec, "schema": _shared_experiment_openai_schema(format_spec["schema"])}
            elif format_name == SHARED_EXPERIMENT_STRICT_BUDGET_FORMAT:
                format_spec = {**format_spec, "schema": scoped_experiment_schema(format_spec["schema"])}
            strict_plan = format_name in (SHARED_EXPERIMENT_STRICT_FORMAT, SHARED_EXPERIMENT_STRICT_BUDGET_FORMAT,
                                          SHARED_EXPERIMENT_STRICT_STATE_FORMAT,
                                          SHARED_EXPERIMENT_STRICT_PREPARATION_FORMAT,
                                          SHARED_EXPERIMENT_STRICT_CLONE_FORMAT)
            effort = payload["reasoning"]["effort"]
            return {
                "model": self.model,
                "input": payload["input"],
                "max_output_tokens": payload["max_output_tokens"],
                "reasoning": {"effort": "high" if effort == "max" else effort},
                "text": {"format": {**format_spec, "strict": (strict_plan or
                                     format_spec["name"] == SHARED_EXPERIMENT_STRICT_REPAIR_FORMAT)}},
                "store": False,
            }

        thinking = payload.get("thinking")
        effort = payload.get("reasoning_effort", "low") if thinking == {"type": "enabled"} else "none"
        result = {
            "model": self.model,
            "messages": payload["messages"],
            "reasoning_effort": "high" if effort == "max" else effort,
            "max_completion_tokens": payload.get("max_tokens", DEFAULT_RESEARCH_OUTPUT_TOKENS),
            "store": False,
        }
        if "response_format" in payload:
            result["response_format"] = payload["response_format"]
        if "stop" in payload:
            result["stop"] = payload["stop"]
        return result

    def http_error_code(self, response):
        if response.status_code == 429:
            try:
                data = response.json()
            except ValueError:
                return 429
            error = data.get("error") if isinstance(data, dict) else None
            if isinstance(error, dict) and error.get("code") in {"credit_balance_exhausted", "insufficient_quota"}:
                return 402  # Existing ledger category for a confirmed payment rejection.
        return response.status_code
