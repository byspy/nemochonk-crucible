#!/usr/bin/env python3
"""Benchmark reale per Mistral 5 Nano su Crucible: TTFT, Prefill (Cold/Warm) e Decode."""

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


def stream_chat(base_url: str, model: str, messages: list[dict], max_tokens: int = 256, temperature: float = 0.7) -> dict:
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


def print_row(label: str, res: dict) -> None:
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
    print(f"  • Decode Speed  : {decode_tps:,.2f} tok/s ({n_gen} token in {predicted_ms / 1000:.2f} s)")
    if res["chunks"] > 0 and n_gen > res["chunks"]:
        print(f"  • Speculazione  : {n_gen / res['chunks']:.2f} tok/passo ({res['chunks']} pacchetti MTP)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark reale Mistral 5 Nano (Crucible)")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--prompt-tokens", type=int, default=16384)
    parser.add_argument("--gen-tokens", type=int, default=256)
    args = parser.parse_args()

    print("=" * 72)
    print(f"🚀 CRUCIBLE NEMOCHONK BENCHMARK — {args.model} @ {args.url}")
    print("=" * 72)

    unique_id = str(uuid.uuid4())
    repeats = max(1, args.prompt_tokens // 79)
    base_context = f"[Session ID: {unique_id}]\n" + (FILLER * repeats)

    messages_cold = [
        {"role": "user", "content": base_context + "\nRiassumi in 3 righe i concetti chiave e scrivi una funzione Python di esempio."}
    ]

    print("\n[1/3] Esecuzione Test 1: PREFILL A FREDDO (0% Cache) + DECODE (Sampled T=0.7)...")
    res_cold = stream_chat(args.url, args.model, messages_cold, max_tokens=args.gen_tokens, temperature=0.7)
    print_row("TEST 1 — COLD PREFILL + SAMPLED DECODE (Temp 0.7)", res_cold)

    print("\n[2/3] Esecuzione Test 2: PROMPT IN CACHE (WARM ~99% Hit) + SAMPLED DECODE (Temp 0.7)...")
    messages_warm = messages_cold + [
        {"role": "assistant", "content": "Ecco il riassunto e la funzione Python richiesta."},
        {"role": "user", "content": "Ottimo! Ora scrivi una classe Python completa per gestire una cache LRU con commenti e test unitari."},
    ]
    res_warm = stream_chat(args.url, args.model, messages_warm, max_tokens=args.gen_tokens, temperature=0.7)
    print_row("TEST 2 — WARM CACHE HIT + SAMPLED DECODE (Temp 0.7)", res_warm)

    print("\n[3/3] Esecuzione Test 3: PROMPT IN CACHE (WARM ~99% Hit) + GREEDY DECODE (Temp 0.0)...")
    messages_greedy = messages_warm + [
        {"role": "assistant", "content": "Ecco la classe LRUCache richiesta."},
        {"role": "user", "content": "Progetta una pagina HTML5 con CSS moderno e JavaScript che mostri una dashboard interattiva con grafici SVG."},
    ]
    res_greedy = stream_chat(args.url, args.model, messages_greedy, max_tokens=args.gen_tokens, temperature=0.0)
    print_row("TEST 3 — WARM CACHE HIT + GREEDY DECODE (Temp 0.0)", res_greedy)

    print("\n" + "=" * 72)
    print("✅ Benchmark completato!")
    print("=" * 72)


if __name__ == "__main__":
    main()
