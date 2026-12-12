"""Cost estimate shown before a run. It is a forecast and never appears in results."""
from .config import load_cases, load_config, load_documents
from .trials import plan, user_message

EXPECTED_OUTPUT_TOKENS = 200


def estimate(config: dict, pairs: list, documents: dict, count=None) -> dict:
    """`count(user_message) -> input tokens`; without it, a characters/3 approximation."""
    cache: dict[str, int] = {}
    total_in = 0
    for trial, _ in pairs:
        msg = user_message(trial, documents)
        if msg not in cache:
            cache[msg] = count(msg) if count else (len(msg) + len(config["system_prompt"])) // 3 + 700
        total_in += cache[msg]
    calls = len(pairs)

    def usd(out_tokens):
        return (total_in * config["price_input_per_mtok"]
                + calls * out_tokens * config["price_output_per_mtok"]) / 1e6

    return {"model_id": config["model_id"], "max_calls": calls, "input_tokens": total_in,
            "input_method": "count_tokens endpoint" if count else "character approximation",
            "expected_usd": usd(EXPECTED_OUTPUT_TOKENS), "worst_case_usd": usd(config["max_tokens"]),
            "price_source": config["price_source"]}


def describe(e: dict) -> str:
    return (f"COST ESTIMATE ({e['model_id']})\n"
            f"  model calls (at most): {e['max_calls']}\n"
            f"  input tokens:          {e['input_tokens']:,} ({e['input_method']})\n"
            f"  expected cost:         ${e['expected_usd']:.2f} "
            f"(assumes {EXPECTED_OUTPUT_TOKENS} output tokens per call)\n"
            f"  worst case:            ${e['worst_case_usd']:.2f} (every call hits max_tokens)\n"
            f"  prices:                {e['price_source']}")


if __name__ == "__main__":
    cfg, docs = load_config(), load_documents()
    print(describe(estimate(cfg, plan(cfg, load_cases(), docs), docs)))
