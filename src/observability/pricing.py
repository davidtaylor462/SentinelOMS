"""List prices in US dollars per million tokens (input, output)."""

_PRICES = {
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-5-6": (4.00, 20.00),
    "claude-sonnet-5": (2.00, 10.00),  # fallback targets
    "claude-opus-4-8": (5.00, 25.00),
    "offline": (0.0, 0.0),
}


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """None when the price is not known, so it is never mistaken for free."""
    price = _PRICES.get(model)
    if price is None:
        return None
    if model == "claude-haiku-5-5" and input_tokens > 100_000:
        price = (0.50, 2.50)
    return (input_tokens * price[0] + output_tokens * price[1]) / 1_000_000


def total_usd(usage: list[dict]) -> float | None:
    costs = [cost_usd(u["model"], u["input_tokens"], u["output_tokens"]) for u in usage]
    return None if None in costs else sum(costs)
