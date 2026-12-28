#!/usr/bin/env python3
"""Benchmark per Mistral 5 Nano su Crucible allineato al metodo ufficiale (16K Prefill + C=1 512-tok Decode)."""

import argparse
import json
import os
import time
import urllib.request
import uuid

DEFAULT_URL = f"http://127.0.0.1:{os.environ.get('CRUCIBLE_API_PORT', '8732')}"
DEFAULT_MODEL = os.environ.get("CRUCIBLE_MODEL_ID", "Mistral-5-Nano")
HEADERS = {"Content-Type": "application/json"}

FILLER = (
    "In un'architettura a memoria unificata come AMD Strix Halo (gfx1151), "
    "la CPU Zen 5 e la GPU RDNA 3.5 condividono lo stesso bus LPDDR5X a 256 bit. "
    "Questo permette di caricare modelli Mixture-of-Experts di grandi dimensioni "
    "mantenendo i pesi attivi residenti in RAM e ottimizzando banda e KV cache. "
)


def stream_chat(base_url: str, model: str, messages: list[dict], max_tokens: int = 512, temperature: float = 0.7) -> dict:
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers=HEADERS,
        method="POST",
    )
    t_start = time.perf_counter()
    t_first = None
    chunks = 0
    timings = {}
    usage = {}

    with urllib.request.urlopen(req, timeout=600) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("data: "):
                continue
            payload = line[6:].strip()
            if payload == "[DONE]":
                break
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                continue

            for ch in data.get("choices") or []:
                delta = ch.get("delta") or {}
                if delta.get("content") or delta.get("reasoning_content"):
                    if t_first is None:
                        t_first = time.perf_counter()
                    chunks += 1
            if data.get("timings"):
                timings = data["timings"]
            if data.get("usage"):
                usage = data["usage"]

    t_end = time.perf_counter()
    if t_first is None:
        t_first = t_end

    return {
        "ttft_s": t_first - t_start,
        "total_s": t_end - t_start,
        "decode_wall_s": max(0.001, t_end - t_first),
        "chunks": chunks,
        "timings": timings,
        "usage": usage,
    }


def print_row(label: str, res: dict, show_decode: bool = True) -> None:
    tm = res["timings"]
    us = res["usage"]
    n_cached = tm.get("cache_n") or ((us.get("prompt_tokens_details") or {}).get("cached_tokens", 0))
    n_prompt = us.get("prompt_tokens") or (tm.get("prompt_n", 0) + n_cached)
    n_prefill = tm.get("prompt_n") if tm else max(0, n_prompt - n_cached)
    n_gen = tm.get("predicted_n") or us.get("completion_tokens") or res["chunks"]

    prefill_tps = tm.get("prompt_per_second") or (n_prefill / max(0.001, res["ttft_s"]) if n_prefill > 0 else 0.0)
    decode_tps = tm.get("predicted_per_second") or (n_gen / max(0.001, res["decode_wall_s"]))
    prompt_ms = tm.get("prompt_ms") or (res["ttft_s"] * 1000.0)
    predicted_ms = tm.get("predicted_ms") or (res["decode_wall_s"] * 1000.0)

    print(f"\n▶ {label}")
    print(f"  • Prompt totale : {n_prompt:,} token (Nuovi calcolati: {n_prefill:,} | In cache: {n_cached:,})")
    print(f"  • TTFT (1° tok) : {res['ttft_s'] * 1000.0:,.0f} ms ({res['ttft_s']:.2f} s)")
    if n_prefill > 0:
        print(f"  • Prefill Speed : {prefill_tps:,.1f} tok/s ({prompt_ms:.0f} ms)")
    if show_decode:
        print(f"  • Decode Speed  : {decode_tps:,.2f} tok/s ({n_gen} token in {predicted_ms / 1000:.2f} s)")
        if res["chunks"] > 0 and n_gen > res["chunks"]:
            print(f"  • Speculazione  : {n_gen / res['chunks']:.2f} tok/passo ({res['chunks']} pacchetti MTP)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Mistral 5 Nano (Crucible, metodo ufficiale)")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--prompt-tokens", type=int, default=16384)
    parser.add_argument("--gen-tokens", type=int, default=512)
    args = parser.parse_args()

    print("=" * 72)
    print(f"🚀 CRUCIBLE NEMOCHONK BENCHMARK — {args.model} @ {args.url}")
    print("=" * 72)

    unique_id = str(uuid.uuid4())
    repeats = max(1, args.prompt_tokens // 79)
    base_context = f"[Session ID: {unique_id}]\n" + (FILLER * repeats)

    messages_cold = [
        {"role": "user", "content": base_context + "\nRiassumi in una frase."}
    ]

    print("\n[1/4] Test 1: COLD 16K PREFILL (0% Cache)...")
    res_cold = stream_chat(args.url, args.model, messages_cold, max_tokens=16, temperature=0.0)
    print_row("TEST 1 — COLD 16K PREFILL (Rif. ufficiale: ~3.472 tok/s su performance)", res_cold, show_decode=False)

    print("\n[2/4] Test 2: WARM 16K CACHE HIT (~99% Hit)...")
    messages_warm = messages_cold + [
        {"role": "assistant", "content": "Architettura UMA Strix Halo con CPU e GPU su bus LPDDR5X condiviso."},
        {"role": "user", "content": "Elenca 3 vantaggi chiave in una riga."},
    ]
    res_warm = stream_chat(args.url, args.model, messages_warm, max_tokens=32, temperature=0.0)
    print_row("TEST 2 — WARM 16K CACHE HIT", res_warm, show_decode=False)

    print(f"\n[3/4] Test 3: DECODE C=1 SAMPLED ({args.gen_tokens} token Python coding, T=0.7)...")
    res_dec_sampled = stream_chat(
        args.url,
        args.model,
        [{
            "role": "user",
            "content": (
                f"[Run {unique_id}] Write a complete, well-commented Python thread-safe LRU cache class "
                "using OrderedDict with TTL expiration, stats tracking (hits/misses), and unit tests."
            ),
        }],
        max_tokens=args.gen_tokens,
        temperature=0.7,
    )
    print_row(f"TEST 3 — DECODE C=1 SAMPLED T=0.7 ({args.gen_tokens} tok, rif.: ~85-93 tok/s)", res_dec_sampled)

    print(f"\n[4/4] Test 4: DECODE C=1 GREEDY ({args.gen_tokens} token Python algorithm, T=0.0)...")
    res_dec_greedy = stream_chat(
        args.url,
        args.model,
        [{
            "role": "user",
            "content": (
                f"[Run {unique_id}] Implement an async Python rate limiter using token bucket algorithm "
                "with per-key buckets, cleanup task, and pytest async tests."
            ),
        }],
        max_tokens=args.gen_tokens,
        temperature=0.0,
    )
    print_row(f"TEST 4 — DECODE C=1 GREEDY T=0.0 ({args.gen_tokens} tok, rif.: ~92-97 tok/s)", res_dec_greedy)

    print("\n" + "=" * 72)
    print("✅ Benchmark completato!")
    print("=" * 72)


if __name__ == "__main__":
    main()
