# Pronunciation Engine V1 — experimental acoustic feedback

The existing Whisper transcript is still the evidence for the content of an
answer. Pronunciation feedback uses a separate, optional local phoneme CTC
model. It does not modify course grades, FSRS, personal vocabulary, or CEFR
progress. The LLM is not used to estimate pronunciation from text.

## Installation and selection

From the project directory, after applying this patch:

```sh
.venv/bin/python scripts/download_pronunciation.py
bash scripts/desktop.sh
```

The explicit download requires Internet access once. The existing
`huggingface_hub`, `numpy` and `onnxruntime` dependencies are reused. The script
checks the downloaded artifact against the documented SHA-256 and copies it to
`data/models/hubert_phoneme_int8.onnx`. Do not replace it with a different
checkpoint: the output vocabulary and acoustic behavior may differ. The HF
cache may retain a second copy of the weights. If offline mode is set while
installing, temporarily unset it only for the download. Starting the tutor does
not fetch a phoneme model. Without the weights, ordinary voice lessons continue
with transcript-only feedback. Use `AI_TUTOR_PRONUNCIATION=0` to disable acoustic
feedback explicitly.

Model: [ron-jo/hubert-base-phoneme-en-onnx](https://huggingface.co/ron-jo/hubert-base-phoneme-en-onnx),
`hubert_phoneme_int8.onnx` (reported size about 116 MB), Apache-2.0. Token IDs
follow [Peacockery/hubert-base-phoneme-en](https://huggingface.co/Peacockery/hubert-base-phoneme-en/blob/main/vocab.json).
No model weights are distributed in this patch.

## Behavior

Five of the six prepared imitation prompts from the first two A0 lessons have
explicit, stress-less ARPAbet references: Hello, Bye, Thank you, I'm Alex,
and What's your name. The longer request to repeat is not scored. Multiple
common phoneme sequences are accepted, but this is not an exhaustive dialect
inventory. The original, unedited speech recording is analyzed only after an
imitation answer has been accepted by the voice controller. It is not retained
for normal exercises, questions, discarded drafts, or text corrections. No
recording is written to disk by this component or sent to an LLM provider.

CTC decoding collapses repeated labels, preserves a repeated phoneme separated
by a blank, and removes blanks. The engine can indicate a close match to one
prepared sequence or a narrowly defined possible sound substitution. The four
initial cues cover TH -> T/S/F in thank and B -> P in bye. Unclear audio,
unrecognized or ambiguous phones, and other discrepancies are inconclusive.
The posterior thresholds are engineering heuristics, not calibrated measures of
pronunciation correctness. There is no percentage score. If a cue is produced,
the tutor provides articulation advice and invites one extra imitation attempt,
then returns to the existing learning task. The result is not an independent
exercise grade. The extra attempt is bounded per conversation and objective.

## Resource bounds and failure behavior

The model is lazily loaded through ONNX Runtime CPU with two intra-op threads,
sequential execution, and disabled CPU memory arena and memory pattern. At most
one 16 kHz mono recording of up to eight seconds is retained for analysis
(about 512 KB of raw float32 samples). The ONNX session can be reused during
one imitation/retry and is released on transition to the course exercise or
on stop. File size is not a measurement of runtime memory. Real latency and
RSS/allocator retention must be measured on the Mac. Ordinary course answers
and conversations do not trigger inference. The component adds no LLM calls;
Gemma and the optional DeepSeek provider remain unchanged. ONNX load or inference
failure yields an unavailable result and disables further model use in the same
controller instance without blocking the lesson.

## Verification and limits

Eight new tests cover synthetic logits/CTC, reference variants, cue/uncertain
handling, signal validation, lazy backend/failure handling, single-use audio,
and integration with a real desktop controller using fake audio. The voice/audio
suite (48 tests, including the eight new tests) and core regression suite (97
other tests) passed. The full suite did not finish within the execution limit.
Real ONNX weights, real microphone recordings and actual speech accuracy have
not been tested in this environment (ONNX Runtime is absent here). Do not use
model matches as proof of correct pronunciation. Evaluation against varied
human recordings, forced alignment/phoneme confidence calibration, connected
speech, lexical stress and intonation remain future work.
