# Product backlog — voice control and local web client

Status: planned, not implemented. User decision recorded 2026-12-11.
Course content remains independently versioned; do not make a UI change require
a course version bump or reset learner progress.

## P0 — manual voice submission as default

- [ ] Default to manual submit in the native beta and future browser client.
  Clarify the distinction: VAD detects speech activity; it must not decide when
  to send a manual-mode utterance. Keep recording (including thinking pauses)
  until explicit submit. Do not send partial audio at a hard safety limit.
- [ ] Add a visible Send voice action and configurable keyboard shortcut.
  Proposed default Space while the lesson has focus and is recording;
  Enter as optional confirmation of an editable recognized transcript.
  Allow remapping, persist preferences, avoid triggering while editing text,
  ignore key repeat, and do not install global keyboard hooks by default.
- [ ] One press stops the current capture and submits it exactly once.
  No obligatory second confirmation in manual-send mode. Provide optional
  transcript review as a separate setting, with edit/discard/re-record.
- [ ] On silence, remain ready to capture, not advance a lesson or grade.
  After a tutor reply, automatically rearm microphone, no push-to-talk start.
  Keep context when asking a question in Russian or English, including during
  exercises. Retain half-duplex operation; barge-in is not part of this task.
- [ ] Keep automatic VAD submission as an optional mode with adjustable
  silence duration. Preserve currently configured provider and course progress.
- [ ] Cover long pauses, explicit send, empty input, repeated shortcuts,
  pause/finish cancellation, discard, mixed-language questions, and
  reconnect/resume in tests. Real microphone acceptance on Mac required.

## P1 — responsive local browser client (phone and desktop)

- [ ] Add optional LAN server on the running Mac; start/stop explicitly.
  Keep LLM, SuperTonic, STT, pronunciation, course, SQLite and API keys
  on the Mac; phone is a thin browser client. No second model runtime,
  no cloud relay, no public port forwarding. Optional DeepSeek remains the
  existing explicit provider choice; Gemma remains local fallback.
- [ ] Reuse a transport-independent lesson controller and versioned event
  protocol for SwiftUI and web; one authoritative session state, one active
  microphone/client owner per session, explicit handoff between devices,
  no duplicate grading or writes. Reconnect restores board, progress,
  transcript display state and outstanding request without resubmitting audio.
- [ ] Capture actual microphone on the phone and play tutor audio on the
  phone. Do not use the Mac microphone or speakers for remote lessons.
  Negotiate supported audio formats and normalize on Mac to existing PCM
  contract. Stream or bounded chunk transfer; preserve pauses until manual
  send, handle mobile Safari/Chrome permissions, autoplay and disconnects.
- [ ] HTTPS secure context for browser microphone on LAN (trusted local
  certificate or another explicitly approved secure mechanism). Plain HTTP
  on a private IP is not sufficient for reliable getUserMedia. Do not bypass
  browser security. Pair using short-lived code/QR, scoped session token,
  origin checks, authenticated WebSocket, bounded audio/messages, and explicit
  local-network bind. No API key, rubric, diagnostic script or raw learner
  audio exposed to other clients. Do not publish server on Internet.
- [ ] Same interaction and visual design across native/web, not pixel-exact
  desktop layout on a small screen: call state, microphone status, prominent
  send, optional transcript, interactive teaching board and exercise cards,
  provider selector, pause/finish, resume and error states. Mobile touch-first
  responsive layout; accessible typography, contrast, keyboard focus.
- [ ] Fast initial render and responsive input. Use small bundle, incremental
  state updates, bounded transcript and audio buffers, lazy load nonessential
  assets, no polling loop or duplicated model initialization. Measure UI
  responsiveness, reconnect behavior, audio transfer, STT/LLM/TTS timings,
  memory on Mac and phone. Set numeric performance budgets after baseline
  measurements; do not promise unmeasured latency.
- [ ] Test actual iOS Safari and Android Chrome on same Wi-Fi, including
  background/foreground, sleep/disconnect, rejected microphone permission,
  certificate trust, unauthorized client, concurrent clients, and explicit
  handoff. Mac must remain awake and server running. No claim of identical
  device support until tested.

Order: manual submit + keyboard and regression tests first; stabilize real
A0 beta; then extract common transport and implement LAN/web client. Do not
block ongoing independent course content work on mobile UI. Browser
framework, certificate provisioning and exact key binding are proposed design
choices, not yet final implementation.

## Implementation update
Native manual recording: explicit send is default; microphone starts automatically after tutor, capture ID binds submission, no silence-triggered send. 60-second hard limit discards unsent audio. Manual recording does not use VAD onset/minimum duration as gate; soft edge trimming preserves internal pauses and short words. Persisted Space/Enter/Cmd+Enter choices, local key monitor ignores text focus/repeats, send button and optional auto-VAD mode. Short-word transcript review remains separate; Enter confirms actual text. New guided route progress displayed independently of formal course evidence. Model-free tests added; actual microphone, latency and Swift build still need validation. Arbitrary custom shortcut, LAN browser and full course route work remain pending.
