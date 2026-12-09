# Expanded English model comparison

Use the existing environment; do not upgrade MLX/MLX-LM between model runs.
Install the patch over the current project. Run from the project root:

```sh
uv run --no-sync python scripts/compare_models.py --download --output reports/model-comparison-expanded.json
```

Six defaults: Qwen3.5 9B Q4/Q6, Gemma 4 12B Q4 (non-QAT), Ministral 3 8B/14B Instruct Q4, MiMo V2.6 Distill Qwen 9B OptiQ Q4. Gemma OptiQ from the previous test remains available via `--models`. All use compact-v2, 34 English cases, identical settings and per-case seeds. Override the profile explicitly with `--prompt-profile v1` if needed. The test corpus is unchanged. The resulting fingerprint differs from old reports because the evaluator and configuration changed.

`--download` permits the separate downloader to contact Hugging Face for missing weights/tokenizer files. Complete snapshots in the normal cache are reused; the preflight is a file-presence check, not a checksum audit. Inference remains offline. Without the flag the whole run is offline. No files are deleted. Allow roughly 40–45 GB of free storage if all five extra checkpoints are missing, with additional headroom for downloads/cache. A failed model does not stop subsequent runs. The combined report is written after each model, and the per-model report after each case. Existing report paths are never overwritten. Use `--models` and a different output filename to retry selected models. Per-model download/stderr logs are in the sibling `-runs` folder. Model timing excludes download time.

The 10 GB cutoff is decimal (10,000,000,000 bytes), a comparison criterion for measured MLX active allocations, including load and the cases, not a hard memory cap. RSS is recorded separately using `ru_maxrss` (macOS bytes, Linux KiB converted to bytes); it is neither additive with MLX nor a complete measurement of system unified memory or voice pipeline requirements. Model compatibility and actual RAM must be verified on Apple Silicon. No STT or TTS runs during the benchmark. No live student data is used. Automatic checks do not measure pedagogical quality; review actual replies before selecting a model. No dependency, UI, database, or default application model changes.
