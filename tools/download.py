#!/usr/bin/env python3
"""Download IPv4-forzato e verificato SHA-256 per Mistral 5 Nano su Crucible (v0.51.6 + s125)."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASE_REPO = "mistralai/NemoChonk-Nano-95B-A7B-Preview"
BASE_REV = "001e8a39c5a0559a4da5683056bcc5547f0a2a18"
BASE_FILES = (
    "consolidated-00001-of-00004.safetensors",
    "consolidated-00002-of-00004.safetensors",
    "consolidated-00003-of-00004.safetensors",
    "consolidated-00004-of-00004.safetensors",
    "consolidated.safetensors.index.json",
    "params.json",
    "tekken.json",
)

DRAFT_REPO = "abliter8-ai/Mistral-NanoChonk-95B-A7B-GSQ-RCO-cruc"
DRAFT_REV = "f123d7b5c3476edfff1f8f3884a1429377d0592c"
DRAFT_FILE = "drafters/c4-mtp-d5-s125.safetensors"
DRAFT_SHA256 = "bf401d55587c730d04a89aadeac1d36f96f7ec5501fdc7395885f8bb63069132"

ABLATE_REPO = "OpenUncensored/NemoChonk-Nano-95B-A7B-Uncensored"
ABLATE_REV = "ebe02149e9b716be26b00563031bbeed35c69ba2"
ABLATE_FILE = "abliteration_edit.safetensors"
ABLATE_SHA256 = "29b6c8b38d933396b2500a77ba1e0b3b6dd9c976b20017ec9aa3bc589165466b"

DEFAULT_DEST = "/home/byspy/bosgame-ai/models/crucible"


def read_hf_token() -> str | None:
    candidates = []
    env_file = os.environ.get("HF_TOKEN_FILE")
    if env_file:
        candidates.append(Path(env_file))
    candidates.extend([
        Path("/home/byspy/huggingface.txt"),
        Path.home() / ".cache" / "huggingface" / "token",
    ])
    for p in candidates:
        try:
            if p.is_file():
                tok = p.read_text(encoding="utf-8").strip()
                if tok:
                    return tok
        except OSError:
            pass
    tok = os.environ.get("HF_TOKEN", "").strip()
    return tok or None


def fetch_tree(repo: str, rev: str, token: str | None) -> dict[str, dict]:
    url = f"https://huggingface.co/api/models/{repo}/tree/{rev}?recursive=true"
    cmd = ["curl", "-4", "-fsSL", "--retry", "3", "--retry-delay", "3"]
    if token:
        cmd.extend(["-H", f"Authorization: Bearer {token}"])
    cmd.append(url)
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    items = json.loads(res.stdout)
    return {i["path"]: i for i in items if i.get("type") == "file"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(8 * 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def format_gib(nbytes: int) -> str:
    return f"{nbytes / (1024 ** 3):.2f} GiB"


def main() -> None:
    parser = argparse.ArgumentParser(description="Downloader IPv4 per Mistral 5 Nano Crucible")
    parser.add_argument("--dry-run", action="store_true", help="Mostra i file e le dimensioni senza scaricare")
    parser.add_argument("--verify-only", action="store_true", help="Verifica dimensioni e SHA-256 dei file locali")
    parser.add_argument("--ablate-only", action="store_true", help="Scarica solo il sidecar opzionale abliteration (~1 MB)")
    args = parser.parse_args()

    dest_dir = Path(os.environ.get("CRUCIBLE_MODELS_DIR", DEFAULT_DEST))
    token = read_hf_token()
    print(f"Destinazione : {dest_dir}")
    print(f"Token HF     : {'presente' if token else 'NON TROVATO (necessario per repo gated Mistral!)'}")

    if args.ablate_only:
        local = dest_dir / "abliteration" / ABLATE_FILE
        if local.is_file() and sha256_file(local) == ABLATE_SHA256:
            print(f"Sidecar già presente e verificato: {local}")
            return
        local.parent.mkdir(parents=True, exist_ok=True)
        part = local.with_name(local.name + ".part")
        url = f"https://huggingface.co/{ABLATE_REPO}/resolve/{ABLATE_REV}/{ABLATE_FILE}"
        print(f"Download {ABLATE_FILE} (~1 MB)...")
        cmd = ["curl", "-4", "-fL", "-C", "-", "--connect-timeout", "20", "--retry", "3", "--retry-delay", "3"]
        if token:
            cmd.extend(["-H", f"Authorization: Bearer {token}"])
        cmd.extend(["-o", str(part), url])
        subprocess.run(cmd, check=True)
        actual = sha256_file(part)
        if actual != ABLATE_SHA256:
            print(f"Errore SHA256 per {ABLATE_FILE}: atteso {ABLATE_SHA256}, trovato {actual}", file=sys.stderr)
            sys.exit(1)
        part.replace(local)
        print(f"Sidecar abliteration pronto: {local}")
        return

    try:
        base_tree = fetch_tree(BASE_REPO, BASE_REV, token)
        draft_tree = fetch_tree(DRAFT_REPO, DRAFT_REV, token)
    except subprocess.CalledProcessError as exc:
        print(f"Errore API Hugging Face: {exc.stderr.strip()}", file=sys.stderr)
        sys.exit(1)

    plan: list[tuple[str, str, str, Path, int | None, str | None]] = []
    for rel in BASE_FILES:
        meta = base_tree.get(rel)
        if meta is None:
            print(f"File mancante nel repo {BASE_REPO}: {rel}", file=sys.stderr)
            sys.exit(1)
        sz = meta.get("size")
        sha = (meta.get("lfs") or {}).get("oid")
        plan.append((BASE_REPO, BASE_REV, rel, dest_dir / "nemochonk-preview" / rel, sz, sha))

    dmeta = draft_tree.get(DRAFT_FILE)
    if dmeta is None:
        print(f"File mancante nel repo {DRAFT_REPO}: {DRAFT_FILE}", file=sys.stderr)
        sys.exit(1)
    plan.append((
        DRAFT_REPO,
        DRAFT_REV,
        DRAFT_FILE,
        dest_dir / "crucible-overlays" / DRAFT_FILE,
        dmeta.get("size"),
        DRAFT_SHA256,
    ))

    total_bytes = sum(item[4] or 0 for item in plan)
    print(f"File totali  : {len(plan)} ({format_gib(total_bytes)})")

    if args.dry_run:
        present = 0
        missing_bytes = 0
        for repo, _rev, rel, local, sz, _sha in plan:
            ok = local.is_file() and (sz is None or local.stat().st_size == sz)
            if ok:
                present += 1
            else:
                missing_bytes += (sz or 0)
            status = "OK" if ok else "DA SCARICARE"
            print(f"  [{status:12s}] {rel:46s} ({(sz or 0) / (1024**2):8.2f} MiB)")
        print(f"\nRiepilogo dry-run: {present}/{len(plan)} già presenti, da scaricare {format_gib(missing_bytes)}.")
        return

    if args.verify_only:
        failed = 0
        for idx, (_repo, _rev, rel, local, sz, sha) in enumerate(plan, 1):
            ok = local.is_file() and (sz is None or local.stat().st_size == sz)
            if ok and sha:
                ok = sha256_file(local) == sha
            if not ok:
                print(f"  [ERRORE] {rel}")
                failed += 1
            else:
                print(f"  [OK {idx}/{len(plan)}] {rel}")
        if failed:
            sys.exit(1)
        print(f"\nTutti i {len(plan)} file verificati con successo!")
        return

    dest_dir.mkdir(parents=True, exist_ok=True)
    for idx, (repo, rev, rel, local, sz, sha) in enumerate(plan, 1):
        if local.is_file() and (sz is None or local.stat().st_size == sz):
            print(f"[{idx}/{len(plan)}] Già presente: {rel}")
            continue

        local.parent.mkdir(parents=True, exist_ok=True)
        part = local.with_name(local.name + ".part")
        url = f"https://huggingface.co/{repo}/resolve/{rev}/{rel}"
        print(f"\n[{idx}/{len(plan)}] Download {rel} ({(sz or 0) / (1024**2):.2f} MiB)...")

        cmd = [
            "curl", "-4", "-fL", "-C", "-",
            "--connect-timeout", "20",
            "--speed-limit", "65536",
            "--speed-time", "30",
            "--retry", "3",
            "--retry-delay", "5",
        ]
        if token:
            cmd.extend(["-H", f"Authorization: Bearer {token}"])
        cmd.extend(["-o", str(part), url])

        max_attempts = 30
        for attempt in range(1, max_attempts + 1):
            rc = subprocess.run(cmd).returncode
            if rc == 0:
                break
            if attempt == max_attempts:
                print(f"Errore: download fallito dopo {max_attempts} tentativi per {rel}", file=sys.stderr)
                sys.exit(rc)
            print(f"\n[Stallo/reset curl rc={rc}] Riprendo {rel} tra 5s (tentativo {attempt + 1}/{max_attempts})...", flush=True)
            time.sleep(5)

        if sz is not None and part.stat().st_size != sz:
            print(f"Errore dimensione per {rel}: attesi {sz} byte, trovati {part.stat().st_size}", file=sys.stderr)
            sys.exit(1)

        if sha:
            actual = sha256_file(part)
            if actual != sha:
                print(f"Errore SHA256 per {rel}: atteso {sha}, trovato {actual}", file=sys.stderr)
                sys.exit(1)

        part.replace(local)

    print(f"\nDownload completato! Tutti i {len(plan)} file pronti in {dest_dir}")


if __name__ == "__main__":
    main()
