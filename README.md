# NemoChonk Crucible (`Mistral-5-Nano`) — AMD Strix Halo (`gfx1151`)

Ready-to-run Podman Compose stack for **Mistral 5 Nano (`NemoChonk-95B-A7B`)** powered by [`ghcr.io/jaedync/crucible-strix-halo:v0.58.2`](https://github.com/jaedync/crucible-strix-halo) on **AMD Strix Halo (`gfx1151`, 128 GB UMA)**, with an Nginx-served WebUI.

- **API endpoint:** `http://<host>:8732/v1` (OpenAI-compatible)
- **WebUI:** `http://<host>:3006`

---

## Quick Start

```bash
make init            # Creates .env from .env.example and local directories
# Edit .env to set CRUCIBLE_MODELS_DIR and HF_TOKEN_FILE for your host
make download-check  # Dry-run Hugging Face file list (~59 GB)
make download        # Download weights + SHA-256 verification
make up              # Start Crucible + WebUI
make health          # Check /health endpoint
make bench           # Run cold/warm prefill + decode benchmark
```

Optional runtime abliteration sidecar (~1.03 MB):

```bash
make download-ablate
```

---

## Configuration Profiles

### 1. Coexistence with Qwen4 (Dual-Model Profile — current `.env.example` default)

If you run **Mistral 5 Nano** concurrently alongside **Qwen4-35B-A3B** (e.g., for vision/fast tasks) and TTS on a **128 GB UMA** machine (~101 GiB / 122 GiB used, ~20 GiB free, 0 swap), the default `.env.example` lowers/disables a few memory-heavy features on Mistral:

- **`CRUCIBLE_VISION=0`**: Vision is disabled on Mistral because Qwen4 handles vision workloads, saving the vision encoder and vision workspace RAM.
- **`CRUCIBLE_CONVERSATION_CACHE_MIB=1024`**: Lowered from `4096` MiB, relying on the `64 GiB` disk spill in `./cache` (`CRUCIBLE_STATE_DISK_GIB=64`).
- **`--kv-cold-max-idle-seconds 600`** (in `CRUCIBLE_EXTRA_ARGS`): Evicts cold KV cache entries after 10 minutes of inactivity.
- **`native_prefill` (`v0.58.2`)**: Enabled by default (`+4.48 GiB` RAM for lossless `MXFP8`/`BF16` native prefill up to `3,471 tok/s`). If you need extra RAM headroom, opt out by adding `CRUCIBLE_NEMO_TRUNK=native_prefill=off` to `.env`.

### 2. Standalone / Maximum Capabilities Profile

If you dedicate the 128 GB Strix Halo host exclusively to **Mistral 5 Nano**, set the following in `.env` to unlock full capabilities:

- **`CRUCIBLE_VISION=1`**: Enables multimodal vision support.
- **`CRUCIBLE_CONVERSATION_CACHE_MIB=4096`**: Larger in-RAM conversation/prefix cache (4 GiB) before spilling to disk.
- **`CRUCIBLE_CTX=262144`**, **`CRUCIBLE_SLOTS=2`**, **`CRUCIBLE_LOOKUP=7`**: Full 256K context across 2 concurrent slots with n-gram lookup.
- **Calibrated MTP Drafter (`c4-mtp-d5-s125.safetensors`)**: Depth-5 speculative decoding overlay enabled by default.
- **Official Mistral 5 Nano Sampling**: `CRUCIBLE_DEFAULT_THINKING=on`, `CRUCIBLE_TEMPERATURE=1.0`, `CRUCIBLE_TOP_P=1.0`, `CRUCIBLE_TOP_K=0`, `CRUCIBLE_MIN_P=0.005`, plus `--tool-call-retry`.
- **Optional Runtime Abliteration**:
  - `CRUCIBLE_ABLATE_MODE=request`: Exposes both `Mistral-5-Nano` (stock) and `Mistral-5-Nano-ablit` (abliterated on demand, zero extra RAM).
  - `CRUCIBLE_ABLATE_MODE=all`: Applies abliteration to all requests by default.
