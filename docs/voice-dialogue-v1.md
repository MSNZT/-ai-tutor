# Voice Dialogue Controller V1

Install over `ai-tutor-llm-provider-v1.zip`. No migration or dependency changes.
The English A0 voice lesson is still a half-duplex pilot. In the profile or
voice lesson controls, uncheck **Подтверждать расшифровку** to enable automatic
routing. Keep it enabled to review every transcript manually.

## Routing and state ownership

`voice_intent.route_voice` is advisory and does not mutate course state.
`VoiceLearning` owns the current exercise/sample and validates the active
pending exercise before executing a route. The route is computed once per
transcript and keyed to the exercise, stage and exact draft. Repeated state
snapshots do not run inference. Editing or discarding a draft invalidates its
automatic authorization. Manual submission and manual question controls remain.

- Recognized sample/reference answers and unambiguous numbered/text choices
  use the existing exact-answer path. Reference answers take precedence over
  metatalk, including questions that the learner is practicing.
- Small, anchored local patterns cover explicit Russian metatalk, repetition,
  hint requests, resuming, skipping imitation (never a scored exercise), and
  stopping. English open-production requests that may be target answers are
  treated conservatively. Repeating the task does not by itself mark a hint.
- An obvious explanation request goes directly to the clarification engine.
  During imitation, it does not mark the exercise assisted. During a scored
  task, clarification conservatively marks assistance, with no attempt saved.
  The current exercise and the most recent clarification exchanges remain in
  context. The learner can say they are ready to resume the same task.
- Other inputs get at most one structured classification request, using the
  configured LLM provider. The bounded payload contains the current transcript,
  task, available choices, optional imitation sample and last tutor utterance.
  It excludes the private answer key, full history, vocabulary and profile.
  The model is allowed only `answer`, `question`, or `uncertain`. Commands and
  grades are never taken from classifier output. An answer to open production
  is subsequently evaluated by the existing grader. Unmatched choices or
  imitation remain editable, even when classified as an attempted answer.
- Malformed output, duplicate keys, provider unavailability and ambiguous
  intent preserve the draft without retry or grade. The interface offers the
  existing answer/question/re-record actions. No automatic provider fallback.

The local patterns are deliberately limited, not a universal language parser.
An incorrect transcript or intent prediction is still possible. The opt-in
confirmation mode is safer if automatic grading is not desired. A question
classified as an answer by the model can still reach the existing grader;
real-world evaluation of intent accuracy remains necessary. The current stage
is restricted to authored A0 text-capable exercises; the dialogue controller
is not an implementation of the voice daily plan, free voice chat, or acoustic
pronunciation assessment. Long silence still requires manually resuming.

## Performance diagnostics

Voice state and terminal metrics now include `route_s`, cumulative
`route_local_calls`, cumulative `route_model_calls` (for the active voice
lesson), and `route_diagnostic`. Obvious controls and exact answers require no
routing model calls. Obvious questions still require a teaching generation;
ambiguous questions or novel production answers may require two separate LLM
calls. The same provider boundary is used for MLX and DeepSeek. No new model
is loaded. No classifier performance or accuracy claims on real audio are made.

## Verification

316 automated tests passed in 38 separately executed test modules using the
reconstructed repository, including 21 voice tests (11 new). Tests use fake
STT/TTS, LLM and FSRS implementations. The monolithic test run exceeded the
execution environment's time limit; all module-level runs succeeded. Swift
syntax was parsed with `swiftc -frontend -parse`; full SwiftUI build, microphone,
model inference, real API requests and latency measurements need macOS testing.
