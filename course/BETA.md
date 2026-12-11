# Personal beta 0 — first thematic phase

Course draft.45, existing voice-first checkout, DeepSeek Flash primary with explicit
cloud opt-in; Gemma backup. This is a private formative pilot, not a released
course or validated A0 level. Freeze the learner's beta package version; later
content expansions need explicit migration. No need to wait for all C1 content.

## Step 1 — scoped preflight (no device/model/network calls)

From main, with the existing voice checkout available at the path shown:

    python3 scripts/run_course_pilot.py --db data/course-beta-45.sqlite --provider deepseek --voice-app-root ../ai-tutor-voice --phase a0.phase.01 --preflight

Check the phase's routable targets and practice_audio list. No persistent DB is
created by preflight. Existing voice checkout path must be adjusted locally.

## Step 2 — start restricted formative voice/text beta immediately

    ../ai-tutor-voice/.venv/bin/python scripts/run_course_pilot.py --db data/course-beta-45.sqlite --provider deepseek --voice-app-root ../ai-tutor-voice --phase a0.phase.01 --report data/beta-session-01.jsonl

Use a new report filename per session. The opt-in report records only bounded
metadata: course identity, task IDs, repeated/resumed presentations, provisional
ratings, provider identity and timing of actual provider, TTS, microphone, STT,
confirmation, phoneme-hint and playback operations. No response text, prompts,
keys, raw audio, profile name or exception message. It is local and can be
inspected before sharing; task IDs and timestamps still reveal study activity.
Use the existing secure local API key setup. This CLI is not the SwiftUI
application, and written questions still use typed answers. Without reviewed
recordings listening targets remain blocked; never count a missing modality as
passed. Do not review your own independent test recording or scorer.

## Step 3 — prepare only the necessary first-phase practice audio

The existing VoxCPM2 offline candidate renderer requires its already-cached
model and reference voices; it does not use SuperTonic for prepared recordings.
First list (no models loaded):

    python3 scripts/render_course_audio.py --output data/course-beta-audio45 --practice-phase a0.phase.01 --list

Then, if the cached Vox renderer and reference voices are available:

    uv run python scripts/render_course_audio.py --output data/course-beta-audio45 --practice-phase a0.phase.01 --all

Review as a separate reviewer, not a learner taking an independent assessment:

    python3 course/audio_review.py --asset-root data/course-beta-audio45 --index data/course-beta-audio45/index.json review-phase a0.phase.01 --reviewer Reviewer
    python3 course/audio_review.py --asset-root data/course-beta-audio45 --index data/course-beta-audio45/index.json export --practice-phase a0.phase.01 --output data/course-beta-audio45/reviewed.json

All seven checks still require actual listening and explicit decisions. Failed
clips are not exported. The export path must not exist. Practice-only scope
excludes assessment, checkpoint and delayed diagnostic recordings.

Repeat Step 2 with:

    --asset-root data/course-beta-audio45 --reviewed-index data/course-beta-audio45/reviewed.json

## Acceptance for a wider personal beta

- Start and resume actual voice/text session without damaging the existing V1 DB.
- Hear real tutor speech and capture real responses; check silence, low-volume
  input, recognition, no repeated correct phrases, correction and pacing.
- Confirm API and backup local model behavior, real latency and offline mode.
- Review practice recordings and run at least one actual listening task.
- Keep a separate account of unassessed acoustics, failures and assisted attempts.
- Repeat on another day and check retention; independent diagnostic/exam runs
  are separate, not implied by this formative CLI.

Record actual results before promoting any acceptance status. No requirement
to finish B2–C1 content before the first private beta. Wider deployment and
validated proficiency remain separate gates.
