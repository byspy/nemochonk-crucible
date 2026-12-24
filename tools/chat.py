#!/usr/bin/env python3
"""Chat CLI interattiva per Crucible (Mistral 5 Nano) con Prefill & Decode live."""
import argparse
import json
import os
import readline  # noqa: F401
import shutil
import signal
import sys
import threading
import time
import urllib.error
import urllib.request

API = os.environ.get("CRUCIBLE_API", f"http://127.0.0.1:{os.environ.get('CRUCIBLE_API_PORT', '8732')}")
DEFAULT_MODEL = os.environ.get("CRUCIBLE_MODEL_ID", "Mistral-5-Nano")
HEADERS = {"Content-Type": "application/json"}

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
MAGENTA = "\033[35m"
RED = "\033[31m"
BAR_BG = "\033[48;5;236m\033[38;5;252m"


class StatusBar:
    """Gestisce la barra di stato fissa sull'ultima riga del terminale TTY."""

    def __init__(self, enabled: bool):
        self.enabled = enabled
        self.lock = threading.Lock()
        self.rows = 24
        self.cols = 80
        self.last_text = ""
        self._active = False

    def setup(self):
        if not self.enabled:
            return
        size = shutil.get_terminal_size((80, 24))
        self.cols = max(20, size.columns)
        self.rows = max(5, size.lines)
        with self.lock:
            sys.stdout.write(f"\n\033[1;{self.rows - 1}r\033[{self.rows - 1};1H")
            sys.stdout.flush()
            self._active = True
        self.draw(self.last_text)

    def handle_resize(self, _signum=None, _frame=None):
        if not self.enabled or not self._active:
            return
        size = shutil.get_terminal_size((80, 24))
        self.cols = max(20, size.columns)
        self.rows = max(5, size.lines)
        with self.lock:
            sys.stdout.write(f"\0337\033[1;{self.rows - 1}r\0338")
            sys.stdout.flush()
        self.draw(self.last_text)

    def draw(self, text: str):
        self.last_text = text
        if not self.enabled or not self._active:
            return
        with self.lock:
            clipped = text[: self.cols - 1] if len(text) >= self.cols else text
            padded = clipped.ljust(self.cols)
            sys.stdout.write(f"\0337\033[{self.rows};1H\033[2K{BAR_BG}{padded}{RESET}\0338")
            sys.stdout.flush()

    def cleanup(self):
        if not self.enabled or not self._active:
            return
        with self.lock:
            self._active = False
            sys.stdout.write(f"\033[{self.rows};1H\033[2K\033[r\033[{self.rows};1H\n")
            sys.stdout.flush()


def detect_model() -> str:
    req = urllib.request.Request(f"{API}/v1/models", method="GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        models = data.get("data") or []
        if models and models[0].get("id"):
            return models[0]["id"]
        return DEFAULT_MODEL
    except urllib.error.URLError as exc:
        print(
            f"{RED}Errore: impossibile contattare Halogen su {API} ({exc.reason}).{RESET}\n"
            f"Verifica che i container siano avviati con {BOLD}make status{RESET} oppure avvia con {BOLD}make up{RESET}.",
            file=sys.stderr,
        )
        sys.exit(1)
    except Exception as exc:
        print(
            f"{RED}Errore nella verifica del modello su {API}: {exc}{RESET}\n"
            f"Controlla lo stato con {BOLD}make status{RESET}.",
            file=sys.stderr,
        )
        sys.exit(1)


def format_ms(ms: float) -> str:
    if ms >= 1000.0:
        return f"{ms / 1000.0:.2f}s"
    return f"{ms:.0f}ms"


def format_summary(timings: dict, usage: dict, ttft_s: float, decode_wall_s: float, chunks: int) -> tuple[str, str]:
    if timings:
        prompt_n = timings.get("prompt_n", 0)
        prompt_ms = timings.get("prompt_ms", 0.0)
        prompt_tps = timings.get("prompt_per_second", 0.0)
        pred_n = timings.get("predicted_n", 0)
        pred_ms = timings.get("predicted_ms", 0.0)
        pred_tps = timings.get("predicted_per_second", 0.0)
        cache_n = timings.get("cache_n", 0)
        prefix_n = timings.get("prefix_n", 0)
        draft_n = timings.get("draft_n", 0)
        draft_acc = timings.get("draft_n_accepted", 0)

        cache_info = f", cache {cache_n}" if cache_n else (f", prefix {prefix_n}" if prefix_n else "")
        mtp_info = ""
        if draft_n:
            pct = (draft_acc / draft_n) * 100.0
            mtp_info = f" | MTP: {draft_acc}/{draft_n} ({pct:.0f}%)"

        reason_tok = ((usage.get("completion_tokens_details") or {}).get("reasoning_tokens")) or 0
        think_info = f" | Think: {reason_tok} tok" if reason_tok else ""

        summary = (
            f"📊 Prefill: {prompt_tps:.1f} tok/s ({prompt_n} tok, {format_ms(prompt_ms)}{cache_info}) "
            f"| Decode: {pred_tps:.1f} tok/s ({pred_n} tok, {format_ms(pred_ms)}){mtp_info}{think_info}"
        )
        bar_stats = f"Prefill: {prompt_tps:.1f} tok/s ({format_ms(prompt_ms)}) | Decode: {pred_tps:.1f} tok/s ({pred_n} tok)"
        return summary, bar_stats

    if usage and usage.get("completion_tokens"):
        prompt_n = usage.get("prompt_tokens", 0)
        cached_n = ((usage.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0
        prefill_n = max(0, prompt_n - cached_n)
        pred_n = usage.get("completion_tokens", 0)
        prompt_tps = prefill_n / max(0.001, ttft_s) if prefill_n > 0 else 0.0
        pred_tps = pred_n / max(0.001, decode_wall_s)
        tok_per_step = (pred_n / chunks) if chunks > 0 else 1.0
        cache_info = f", cache {cached_n}" if cached_n else ""
        step_info = f" | {tok_per_step:.2f} tok/passo ({chunks} passi)" if chunks > 0 and pred_n > chunks else ""
        reason_tok = ((usage.get("completion_tokens_details") or {}).get("reasoning_tokens")) or 0
        think_info = f" | Think: {reason_tok} tok" if reason_tok else ""

        summary = (
            f"📊 Prefill: {prompt_tps:.1f} tok/s ({prefill_n} tok, {format_ms(ttft_s * 1000.0)}{cache_info}) "
            f"| Decode: {pred_tps:.1f} tok/s ({pred_n} tok, {decode_wall_s:.2f}s){step_info}{think_info}"
        )
        bar_stats = f"Prefill: {prompt_tps:.1f} tok/s ({format_ms(ttft_s * 1000.0)}) | Decode: {pred_tps:.1f} tok/s ({pred_n} tok)"
        return summary, bar_stats

    live_tps = chunks / max(0.001, decode_wall_s)
    summary = (
        f"📊 Prefill (TTFT): {format_ms(ttft_s * 1000.0)} "
        f"| Decode (client): {live_tps:.1f} passi/s ({chunks} passi, {decode_wall_s:.2f}s)"
    )
    bar_stats = f"TTFT: {format_ms(ttft_s * 1000.0)} | Decode: {live_tps:.1f} passi/s"
    return summary, bar_stats


def stream_turn(
    model: str,
    messages: list,
    enable_thinking: bool,
    show_think: bool,
    temp: float | None,
    max_tokens: int | None,
    bar: StatusBar,
) -> tuple[str, dict, dict, float, float, int, bool]:
    body: dict = {
        "model": model,
        "messages": messages,
        "enable_thinking": enable_thinking,
        "reasoning_effort": "high" if enable_thinking else "low",
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if temp is not None:
        body["temperature"] = temp
    if max_tokens is not None:
        body["max_tokens"] = max_tokens

    req = urllib.request.Request(
        f"{API}/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers=HEADERS,
    )

    think_label = "ON" if enable_thinking else "OFF"
    t_start = time.perf_counter()
    t_first: float | None = None
    last_bar_update = 0.0
    chunks = 0
    stream_chars = 0
    timings: dict = {}
    usage: dict = {}
    content_parts: list[str] = []
    in_thinking = False
    started_content = False
    interrupted = False

    stop_prefill = threading.Event()

    def prefill_ticker():
        while not stop_prefill.wait(0.1):
            elapsed = time.perf_counter() - t_start
            bar.draw(f" [{model}] ⏳ PREFILL... {elapsed:.1f}s | Decode: -- | Think: {think_label}")

    bar.draw(f" [{model}] ⏳ PREFILL... 0.0s | Decode: -- | Think: {think_label}")
    ticker = threading.Thread(target=prefill_ticker, daemon=True)
    ticker.start()

    try:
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

                if "timings" in data and data["timings"]:
                    timings = data["timings"]
                if "usage" in data and data["usage"]:
                    usage = data["usage"]

                choices = data.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                r_piece = delta.get("reasoning_content")
                c_piece = delta.get("content")

                if r_piece or c_piece:
                    now = time.perf_counter()
                    if t_first is None:
                        t_first = now
                        stop_prefill.set()
                    chunks += 1

                    if r_piece:
                        stream_chars += len(r_piece)
                        if show_think:
                            if not in_thinking:
                                in_thinking = True
                                sys.stdout.write(f"{DIM}💭 Thinking:\n")
                            sys.stdout.write(r_piece)
                            sys.stdout.flush()

                    if c_piece:
                        stream_chars += len(c_piece)
                        if in_thinking:
                            in_thinking = False
                            sys.stdout.write(f"{RESET}\n\n")
                        if not started_content:
                            started_content = True
                        content_parts.append(c_piece)
                        sys.stdout.write(c_piece)
                        sys.stdout.flush()

                    if now - last_bar_update >= 0.1:
                        last_bar_update = now
                        ttft_ms = (t_first - t_start) * 1000.0
                        dec_s = max(0.001, now - t_first)
                        est_tok = max(chunks, int(stream_chars / 3.8))
                        dec_tps = est_tok / dec_s
                        phase_icon = "💭 Thinking" if (r_piece and not started_content) else "⚡ Decode"
                        bar.draw(
                            f" [{model}] ⚡ Prefill: {format_ms(ttft_ms)} | "
                            f"{phase_icon}: ~{dec_tps:.1f} tok/s (~{est_tok} tok, {dec_s:.1f}s) | Think: {think_label}"
                        )
    except KeyboardInterrupt:
        interrupted = True
    finally:
        stop_prefill.set()
        if in_thinking:
            sys.stdout.write(RESET)
        sys.stdout.flush()

    t_end = time.perf_counter()
    if t_first is None:
        t_first = t_end

    ttft_s = t_first - t_start
    decode_wall_s = max(0.001, t_end - t_first)
    return "".join(content_parts), timings, usage, ttft_s, decode_wall_s, chunks, interrupted


def print_help():
    print(
        f"\n{CYAN}Comandi disponibili:{RESET}\n"
        f"  {BOLD}/clear{RESET}       - Azzera la cronologia della chat (mantiene eventuale system prompt)\n"
        f"  {BOLD}/think{RESET}       - Attiva/disattiva il ragionamento (enable_thinking)\n"
        f"  {BOLD}/show-think{RESET}  - Mostra/nasconde il testo del ragionamento a schermo\n"
        f"  {BOLD}/system [txt]{RESET}- Mostra o imposta il system prompt\n"
        f"  {BOLD}/stats{RESET}       - Mostra statistiche dell'ultimo turno e della sessione\n"
        f"  {BOLD}/help{RESET}        - Mostra questo elenco\n"
        f"  {BOLD}/exit{RESET}        - Esci (anche /quit o Ctrl+D)\n"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Chat CLI interattiva per Halogen Flash Server (NemoChonk)")
    parser.add_argument("-p", "--prompt", help="Modalità one-shot: invia un singolo prompt ed esce")
    parser.add_argument("--no-think", action="store_true", help="Disattiva il thinking all'avvio")
    parser.add_argument("--hide-think", action="store_true", help="Nasconde il testo di thinking mantenendo il conteggio")
    parser.add_argument("--system", help="System prompt iniziale")
    parser.add_argument("--temp", type=float, default=None, help="Override temperatura")
    parser.add_argument("--max-tokens", type=int, default=None, help="Override max_tokens")
    return parser


def main():
    args = build_parser().parse_args()
    model = detect_model()

    enable_thinking = not args.no_think
    show_think = not args.hide_think
    system_prompt = args.system
    messages: list[dict] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    is_tty = sys.stdout.isatty() and not args.prompt
    bar = StatusBar(enabled=is_tty)

    session_prompt_tokens = 0
    session_completion_tokens = 0
    last_summary = "Nessun turno completato ancora."

    def update_idle_bar(extra: str = ""):
        think_lbl = "ON" if enable_thinking else "OFF"
        base = f" [{model}] Pronto | Think: {think_lbl}"
        if extra:
            base += f" | {extra}"
        bar.draw(base)

    if args.prompt:
        messages.append({"role": "user", "content": args.prompt})
        try:
            reply, timings, usage, ttft_s, dec_s, chunks, interrupted = stream_turn(
                model, messages, enable_thinking, show_think, args.temp, args.max_tokens, bar
            )
            print()
            if interrupted:
                print(f"{YELLOW}[Interrotto]{RESET}")
            summary, _ = format_summary(timings, usage, ttft_s, dec_s, chunks)
            print(f"{DIM}{summary}{RESET}")
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            print(f"\n{RED}Errore HTTP {exc.code}: {err_body}{RESET}", file=sys.stderr)
            sys.exit(1)
        except urllib.error.URLError as exc:
            print(f"\n{RED}Errore di connessione: {exc.reason}{RESET}", file=sys.stderr)
            sys.exit(1)
        return

    if is_tty:
        signal.signal(signal.SIGWINCH, bar.handle_resize)
        bar.setup()

    try:
        print(f"{BOLD}{CYAN}Crucible CLI Chat{RESET} — modello: {GREEN}{model}{RESET} ({API})")
        print(f"{DIM}Think: {'ON' if enable_thinking else 'OFF'} | Digita /help per i comandi, /exit o Ctrl+D per uscire.{RESET}\n")
        update_idle_bar()

        while True:
            try:
                user_text = input(f"{BOLD}{GREEN}Tu > {RESET}").strip()
            except EOFError:
                print()
                break
            except KeyboardInterrupt:
                print()
                continue

            if not user_text:
                continue

            if user_text.startswith("/"):
                parts = user_text.split(maxsplit=1)
                cmd = parts[0].lower()
                arg = parts[1].strip() if len(parts) > 1 else ""

                if cmd in ("/exit", "/quit"):
                    break
                elif cmd == "/help":
                    print_help()
                elif cmd == "/clear":
                    messages = [{"role": "system", "content": system_prompt}] if system_prompt else []
                    print(f"{DIM}Cronologia azzerata.{RESET}\n")
                elif cmd == "/think":
                    enable_thinking = not enable_thinking
                    print(f"{DIM}Think: {'ON' if enable_thinking else 'OFF'}{RESET}\n")
                    update_idle_bar()
                elif cmd == "/show-think":
                    show_think = not show_think
                    print(f"{DIM}Visualizzazione thinking: {'ON' if show_think else 'OFF'}{RESET}\n")
                elif cmd == "/system":
                    if not arg:
                        print(f"{DIM}System prompt attuale: {system_prompt or '(nessuno)'}{RESET}\n")
                    else:
                        system_prompt = arg
                        if messages and messages[0]["role"] == "system":
                            messages[0]["content"] = system_prompt
                        else:
                            messages.insert(0, {"role": "system", "content": system_prompt})
                        print(f"{DIM}System prompt aggiornato.{RESET}\n")
                elif cmd == "/stats":
                    print(
                        f"{DIM}Ultimo turno: {last_summary}\n"
                        f"Sessione totale: {session_prompt_tokens} prompt tok + "
                        f"{session_completion_tokens} completion tok{RESET}\n"
                    )
                else:
                    print(f"{YELLOW}Comando sconosciuto: {cmd}. Usa /help.{RESET}\n")
                continue

            messages.append({"role": "user", "content": user_text})
            print(f"{BOLD}{MAGENTA}Mistral-5 > {RESET}", end="", flush=True)

            try:
                reply, timings, usage, ttft_s, dec_s, chunks, interrupted = stream_turn(
                    model, messages, enable_thinking, show_think, args.temp, args.max_tokens, bar
                )
                print()
                if interrupted:
                    print(f"{YELLOW}[Interrotto]{RESET}\n")
                    if reply:
                        messages.append({"role": "assistant", "content": reply})
                    else:
                        messages.pop()
                    update_idle_bar("Interrotto")
                    continue

                if reply:
                    messages.append({"role": "assistant", "content": reply})

                summary, bar_stats = format_summary(timings, usage, ttft_s, dec_s, chunks)
                last_summary = summary
                if usage:
                    session_prompt_tokens += usage.get("prompt_tokens", 0)
                    session_completion_tokens += usage.get("completion_tokens", 0)
                elif timings:
                    session_prompt_tokens += timings.get("prompt_n", 0)
                    session_completion_tokens += timings.get("predicted_n", 0)

                print(f"{DIM}{summary}{RESET}\n")
                update_idle_bar(bar_stats)

            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                print(f"\n{RED}Errore HTTP {exc.code}: {err_body}{RESET}\n")
                messages.pop()
                update_idle_bar("Errore HTTP")
            except urllib.error.URLError as exc:
                print(f"\n{RED}Errore di connessione: {exc.reason}{RESET}\n")
                messages.pop()
                update_idle_bar("Disconnesso")
    finally:
        bar.cleanup()


if __name__ == "__main__":
    main()
