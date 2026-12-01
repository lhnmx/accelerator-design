"""Local text-chat token estimates, with explicit headroom and a safe fallback.

Chat framing is an estimate, not an API-certified bound. See OpenAI's cookbook:
https://developers.openai.com/cookbook/examples/how_to_count_tokens_with_tiktoken
Unknown model families retain the conservative UTF-8 allowance. No paid API
requests are made here. tiktoken may fetch its public encoding table on first use.
"""
from __future__ import annotations

import math
from functools import lru_cache


@lru_cache(maxsize=16)
def model_encoding(model):
    # Use the documented text-only chat framing for this supported family.
    # Unknown/reasoning model families must not silently inherit this estimate.
    if not (model == "gpt-4" or model.startswith(("gpt-4o", "gpt-4-", "gpt-4.1"))):
        return None
    try:
        import tiktoken
        return tiktoken.encoding_for_model(model)
    except (ImportError, KeyError, OSError):
        return None


def estimate_prompt(messages, model):
    encoding = model_encoding(model)
    if encoding is None:
        count = 256 + sum(len(m['content'].encode('utf-8')) + 256 for m in messages)
        return {"method": "utf8_fallback", "prompt_tokens_estimate": None,
                "prompt_tokens_reserved": count, "encoding": None}
    count = 3 + sum(3 + sum(len(encoding.encode(value, disallowed_special=()))
                              for value in message.values()) for message in messages)
    reserved = math.ceil(count * 1.15) + 128
    return {"method": "tiktoken_with_headroom", "prompt_tokens_estimate": count,
            "prompt_tokens_reserved": reserved, "encoding": encoding.name,
            "headroom_tokens": reserved-count}
