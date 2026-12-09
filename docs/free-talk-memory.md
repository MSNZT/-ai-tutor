# Free Talk: local long-term conversational recall

Free Talk already persists completed dialogue turns in SQLite. This stage retrieves previous free conversation excerpts for the same profile at inference time. Study turns and other profiles are excluded at the SQL boundary. Study extraction, personal vocabulary, exercise results and lesson progress are not updated by free conversation. Free Talk no longer injects the study memory snapshot into the system prompt.

Retrieval is read-only and uses case-insensitive Unicode word overlap against the student's original messages, ignoring common words. It scans at most 3,000 eligible recent turns and returns at most four excerpts, with a 1,800-character JSON cap. The eight latest turns of the active conversation are excluded because they are normally in the ordinary history. Up to two recent turns from previous free conversations can supplement matches, subject to the same limits. Only the original student text is retrieved; old assistant responses are omitted to avoid reinforcing incorrect advice. Historical excerpts are passed in transient Reference material, not the persistent system prompt or canonical KV checkpoint. No additional inference, model, external service, database migration or dependency is required. There is no separate extracted facts table; deleting a source turn removes it from future recall. The `free_memory_turns` metric counts selected excerpts, not proof the model used them.

## Test through desktop
1. Open a profile, switch to **Свободный разговор**.
2. Say `Моё хобби — фотография. Особенно люблю фотографировать архитектуру.`
3. Click **Новая беседа** (still in Free Talk), or reopen the app and switch to Free Talk then start a new conversation.
4. Ask `Помнишь, что я рассказывал про фотографию?`. Expect a relevant answer, not invented details.
5. Switch to Study; prior free conversation text must not be injected or alter its progress.

## Limits
Lexical retrieval cannot reliably match paraphrases, inflected forms or cross-language equivalents. It is not a semantic search or an automatically consolidated biography. Only bounded excerpts are supplied; the LLM can overlook or misinterpret them. Token-budget fitting still applies and the most recent eight active turns are assumed to fit ordinary history. Old turns beyond the scan limit may be missed. Real Qwen output and latency have not been tested on macOS for this change. Free Talk UI remains text-only.

## Conversation style
Free Talk uses its own system prompt rather than inheriting the structured lesson prompt. Both modes allow Russian, the target language, and code-switching. In ordinary chat, respond to the meaning first; optionally offer a natural target-language reformulation. Scored target-language tasks still have explicit grading criteria. Prior tutor replies may be wrong and are not policy. On a real model, test a new free conversation with `Хорошо, and you?` (English) or `Хорошо, ¿y tú?` (Spanish), followed by `А мне нравится смешивать языки`. Expect a friendly answer, not a ban on mixing languages. A new conversation avoids reusing earlier incorrect messages in active history; older student statements may still be retrieved, but old tutor replies are omitted. Prompt tests establish policy wiring, not a guarantee of generated behavior.

## Beginner dialogue language (A0–A2)
Free Talk has a Russian-language system prompt. Russian is the default for conversational narration and questions at A0–A2; short phrases in the target language can be included with their meaning. Code-switching does not itself request a change of response language. An explicit request to change language is respected. When a learner reports difficulty understanding, respond in Russian and simplify. Do not correct their Russian spelling. Study mode has a matching beginner language reminder. Start a new conversation after updating to avoid old bad responses in active chat history. Prior tutor messages remain stored, but are no longer retrieved across chats, so direct recall of earlier tutor explanations is limited. The change is prompt-based: no automatic output-language validator or real-model quality guarantee.
