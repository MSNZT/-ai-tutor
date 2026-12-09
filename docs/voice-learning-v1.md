# Voice Learning Engine V1

## Run (macOS, existing project environment)

Close the previous desktop app before replacing source files. Launch `bash scripts/desktop.sh`.
On the profile picker enable **Начать голосовой урок (A0)**, then open a new or existing English A0 profile. Alternatively start **Голосовой урок** from the sidebar after opening a profile. No dependencies or database migrations are added by this patch. The existing offline cache of Gemma, VoxCPM2 and Whisper, the VAD file at the configured path, and the selected voice reference (normally `resources/voices/daniel.wav`) are required. If macOS requests microphone permission, allow it for the terminal/IDE responsible for starting the app. No microphone is opened by the default text-only path.

The pilot is restricted to the authored A0 text lessons. In the first two lessons, each goal starts with an authored spoken imitation sample, which carries no grade or pronunciation evidence. Other A0 text lessons reuse the same voice question/answer loop, not yet individually rewritten listening/speaking lessons. The teacher prepares one goal at a time and shows material on the existing board. The teaching block is followed by practice or independent checking using the existing persisted exercise engine. The transcript is evaluated for content only; editing it is recorded as text in conversation history, not voice evidence. Voice exercise exchanges are not used to extract personal facts.

- Confirmation (default): automatic recording after playback, then edit/send, ask a question, or re-record.
- Without confirmation: exact recognized answer alternatives and unambiguous numbered choices can be sent automatically. Other transcriptions still require confirmation. Ask-a-question is a separate action; on a formal task this flags the attempt as assisted rather than treating the question as an answer.
- A silence timeout leaves the existing exercise open; choose **Продолжить слушать**. No recording during playback. Stop takes effect after the current in-flight operation; interruption during speech is not implemented. Closing the desktop terminates the worker.
- The pilot ends after one course block. Restart to continue the next block. Incomplete exercises and course progress survive restarting the app. Pending review/roleplay or other unsupported exercises must be resolved in text mode before starting voice lessons.
- Daily plan, spontaneous roleplay and the 15 audio-specific blocks are not yet integrated into voice mode. No pronunciation score or CEFR listening certification is produced. The models are retained in the worker after a voice lesson, and actual peak memory with all three models is not measured by the Linux tests.

## Technical validation

The voice coordinator is on the existing serial Python worker; no concurrent LLM/STT/TTS inference or duplicate course engine. Board events and UI status are delivered before speech. Actual playback is drained before the next capture request. The desktop uses existing JSON-lines transport with additional voice actions. Silence has a bounded wait; the existing utterance limit still applies. `Voice metrics:` in the terminal prints elapsed synthesis/playback time, recording + STT wall time, STT time, and MLX/RSS diagnostics when available. MLX/RSS peaks are process peaks, not the extra allocation for just one model.

Run automated checks without physical audio devices or MLX:

```
PYTHONPATH=src:tests python -m unittest test_voice_learning -v
PYTHONPATH=src python -m unittest discover -s tests -q
```

The two initial course blocks are exercised with scripted transcripts and fake audio/model dependencies, including 6 imitation turns and 18 scored tasks. The tests verify persisted state, no score on imitation, question/answer separation, conservative automatic sending, stopping, and text-mode isolation. Real microphone permissions, sound quality, actual recognition, model latency/peak memory, and full native SwiftUI compilation require a Mac.

## Lesson flow V1.1

This update includes the entire V1 voice patch, plus a short authored opening
with the real current/next text lesson, explicit transitions from imitation to
recognition practice and from recognition to independent production, and a
closing preview. An explanation is spoken on entering a new practice goal;
subsequent attempts on that same goal show the reference again but use a short
spoken transition rather than repeating the entire explanation. These are
intentional, authored transitions, not a fully generative lesson script.

To interrupt the lesson with a question, speak it when the microphone is
listening, then choose **Задать вопрос** on the transcript. In automatic mode,
nonmatching transcripts still require confirmation. Clarification uses a
separate read-only LLM stream with the active goal, relevant local knowledge,
public task prompt and up to four previous clarification exchanges for the same
exercise. It cannot execute tool commands, change the lesson, or submit an
answer. No private answer key is included. During independent checking, the
prompt requests examples different from the current task. A clarification during
an ungraded imitation does not set the exercise hint flag; during an open
scored task it is conservatively considered assistance. The same task remains
open, and a subsequent independent response is required. Clarification history
is excluded from personal-fact extraction, like other voice exercise exchanges.
An inference failure leaves the transcript available for retry.

The full conversational warm-up, fully dynamic audio dialogue, natural automatic
question/answer routing, adaptive remediation, and voice daily-plan integration
remain future work. This patch changes neither the native UI nor the schema.
Actual microphone/TTS behavior and real LLM teaching quality require a Mac test.

Validation: 10 voice integration tests passed; the entire suite of 283 tests
passed on Linux with fake model/audio/FSRS implementations where appropriate.
Existing SQLite ResourceWarnings and intentional memory-sync failure tests remain.
