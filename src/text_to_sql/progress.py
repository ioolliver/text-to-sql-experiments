"""Report generation progress using token counts returned by the provider."""

import math
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Pricing:
    input_rate: float
    output_rate: float
    long_context_rates: tuple[float, float] | None = None

    def estimate(self, input_tokens: int, output_tokens: int) -> float:
        rates = self.input_rate, self.output_rate
        if self.long_context_rates is not None and input_tokens > 100_000:
            rates = self.long_context_rates
        return (input_tokens * rates[0] + output_tokens * rates[1]) / 1_000_000


def resolve_pricing(config: dict | None, hostname: str, model: str) -> Pricing | None:
    if config is not None:
        keys = ("input_usd_per_million", "output_usd_per_million")
        rates = [config.get(key) if isinstance(config, dict) else None for key in keys]
        if any(
            type(rate) not in (int, float) or not math.isfinite(rate) or rate < 0
            for rate in rates
        ):
            raise ValueError("pricing requires nonnegative input_usd_per_million and output_usd_per_million")
        return Pricing(*rates)
    if hostname == "api.anthropic.com" and model == "claude-haiku-5-5":
        return Pricing(input_rate=0.10, output_rate=0.50, long_context_rates=(0.50, 2.50))
    return None


class Progress:
    def __init__(self, total: int, model: str, pricing: Pricing | None):
        self.total = total
        self.pricing = pricing
        self.errors = 0
        self.estimated_usd = 0.0
        self.calls = 0
        self.priced_calls = 0
        cost_status = "estimated cost US$0.00000" if pricing else "estimated cost unavailable (no pricing)"
        print(f"Starting {model}: 0/{total} done, {total} remaining | {cost_status}", file=sys.stderr, flush=True)

    def record(self, done: int, prediction: dict) -> None:
        self.errors += prediction["error"] is not None
        calls = prediction.get("rounds", [prediction])
        self.calls += len(calls)
        for call in calls:
            usage = call.get("usage")
            if self.pricing is None or not isinstance(usage, dict):
                continue
            input_tokens = usage.get("prompt_tokens")
            output_tokens = usage.get("completion_tokens")
            if not all(type(tokens) is int and tokens >= 0 for tokens in (input_tokens, output_tokens)):
                continue
            self.estimated_usd += self.pricing.estimate(input_tokens, output_tokens)
            self.priced_calls += 1

        cost_status = "estimated cost unavailable"
        if self.priced_calls:
            cost_status = f"estimated cost US${self.estimated_usd:.5f}"
        if self.pricing is not None and self.priced_calls != self.calls:
            cost_status += f" ({self.priced_calls}/{self.calls} calls with token counts)"
        print(
            f"[{done}/{self.total}] {self.total - done} remaining | "
            f"{prediction['id']} | {prediction['latency_ms'] / 1000:.2f}s | "
            f"{self.errors} errors | {cost_status}",
            file=sys.stderr,
            flush=True,
        )
