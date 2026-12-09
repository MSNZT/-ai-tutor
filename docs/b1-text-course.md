# English B1 authored text course V1

Install over A2 V1 with the desktop closed. No dependencies, database migration, model or SwiftUI changes. Existing authored banks and IDs are unchanged. The new bank covers 44 text-capable blocks of the existing 46-block B1 curriculum (24 grammar and 20 communication/reading/writing/mediation/review blocks). There are 64 objectives and 256 variants, with one independent recognition and two independent production successes per objective. A reference-answer route therefore requires 192 correct exercise responses. Open tasks cover contextual grammar, explanations of experience, proposals, polite complaints, short reviews, letters and retellings. They include explicit content requirements and alternate reference answers where appropriate; other answers use existing semantic grading. The 40 targeted lexical entries and 80 evidence mappings are a starter glossary, not a comprehensive B1 vocabulary inventory. Six bounded dialogue scenarios are eligible through the existing study and daily flow. They do not prove lasting vocabulary mastery or speaking proficiency.

The B1 pronunciation and listening units `en.b1.t16` and `en.b1.t17` remain deferred, not completed. Earlier placement-skipped units remain distinct from mastered ones. B2 remains the existing topic map and generated practice, not an authored bank. There are now 139 authored text blocks, 255 objectives and 1020 exercise variants across A0–B1, with nine audio blocks deferred for a fresh A0 profile.

## Daily opening

When the daily review queue is empty, the engine persists the announcement state without saving or emitting a redundant assistant turn. The lesson initiative itself introduces the lesson. When reviews are due, the engine still announces the actual number and current lesson. No new profile or deletion of old chat history is required; previously stored messages are intentionally unchanged.

## Maintenance

Run `python scripts/build_b1_bank.py` and `python scripts/build_b1_dialogues.py` to reproduce the three JSON resources. No network or LLM is required. Tests exercise full B1 progression through the desktop bridge and SQLite, persistence, placement, vocabulary evidence, daily dialogue, non-reference semantic grading and assisted answers. The daily tests additionally verify first-open history contains exactly the lesson and reopening does not duplicate it; due reviews still announce normally.

Run `PYTHONPATH=src python -m unittest discover -s tests -q`. These are software tests with reference answers and Gemma/FSRS doubles; real Mac inference, independent teacher review, long-term learning outcomes, audio, extended authentic reading and writing are not validated. Existing SQLite warnings may occur. The lesson bank is an authored first version, not a certification of CEFR B1.
