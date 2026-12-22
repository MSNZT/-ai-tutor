export type Page='home'|'course'|'talk'|'words'|'review'|'context-review'|'progress'|'profiles'|'settings'|'more'|'pronunciation';
export type DiagnosticModality="text"|"hear"|"hear_action"|"say"|"hear_say"|"dialogue";
export type StartOptions={diagnostic_modality?:DiagnosticModality;diagnostic_resume_token?:string;replay_phase?:string;replay_lesson?:string;pronunciation_unit?:string};
export interface PronunciationUnit {id:string;level:string;title:string;tip:string;practice_count:number;review_due:boolean}
export interface PronunciationCatalog {units:PronunciationUnit[];recommended_unit:string|null;practice_count:number;pending:{unit:string}|null;acoustic_scoring:false;affects_main_course:false}
export type ReplyMode='voice'|'text';
export interface StudyTable {type:'table';columns:{label:string;lang:'en'|'ru'}[];rows:string[][]}
export interface Assembly {type:'assemble';prompt:string;tiles:{id:number;text:string}[]}
export interface Request {event?:'request'; id:number;kind:string;actions:string[];text?:string;audio?:string;max_seconds?:number;auto_send?:boolean;silence_ms?:number;assembly?:Assembly}
export interface SessionStatus {running:boolean;generation:number;seq:number;requires_transcript_consent?:boolean}
export interface TutorEvent {event:string;seq:number;id?:number|string;kind?:string;actions?:string[];phase?:string;title?:string;lines?:string[];prompt?:string;stimulus?:string;board?:StudyTable;options?:string[];oral?:boolean;has_audio?:boolean;text?:string;input_mode?:string;reason?:string;code?:number;next_phase_title?:string;next_lesson_title?:string;lesson_completed?:number;lesson_total?:number;lesson_title?:string;completed?:number;total?:number}
export interface Lesson {id:string;title:string;goal:string;completed_steps:number;steps:number;status:string}
export interface Profile {id:string;name:string;study_level:string;preferred_name?:string|null}
export interface VocabularyItem {expression:string;translation:string}
export interface MemoryFact {id:string;text:string;share_cloud:boolean}
export interface A0EvidenceCounts {outcomes:number;practice_only_outcomes?:number;initial_candidates:number;paired_candidates:number;language_gaps:number;fresh_checks_required:number;runtime_blocked:number;recovery_exhausted?:number}
export interface A0Remediation {status:'no_gaps'|'blocked'|'ready'|'after_instruction'|'unmapped';gap_count:number;awaiting_instruction:number;unmapped:number;lessons:{phase_id:string;lesson_id:string;title:string;areas:string[]}[]}
export interface A0Assessment {remediation?:A0Remediation;mobile_executor?:{status:'ready'|'resume'|'unavailable'|'blocked';stage?:'initial'|'delayed';area_title?:string;modality?:DiagnosticModality;retry?:boolean};recovery?:{cooldown_days:number;ready:number;next_due_at:string|null;exhausted_outcomes:number};exit_gate?:{ready_for_final_review:boolean;required_pairs:number;confirmed_candidate_pairs:number;minimum_delay_days:number;qualified_review_required:boolean;practice_only_production_goals?:number;pronunciation_assessed?:boolean};route_complete:boolean;totals:A0EvidenceCounts;areas:({id:string;title:string}&A0EvidenceCounts)[];next_check:{area_title:string;stage:'initial'|'delayed'}|null;blocked_by_active_attempt:boolean;ready_checks:number}
export interface A0LexicalCoreProgress {packs:number;pack_senses:number;pack_introduced:number;pack_pending_introduction:number;pack_contextual_recall_confirmed:number|null;pack_pending_contextual_recall:number|null;guided_model_senses:number;guided_model_introduced:number;recall_history_available:boolean;independent_mastery_established:false}
export interface Dashboard {pending_a0_check?:boolean;pending_a0_check_token?:string|null;lexical_coverage?:Record<string,{core_program?:A0LexicalCoreProgress|null}>;a0_assessment?:A0Assessment|null;memory?:MemoryFact[];profile:string|null;level:string;profiles:Profile[];available_levels:string[];current?:{lesson?:Lesson;topics?:{title:string}[]};phases:{id:string;title:string;lessons:Lesson[]}[];totals:{completed_lessons:number;lessons:number;completed_steps:number;steps:number};vocabulary:VocabularyItem[];learning?:{introduced_skills:number;modes:{title:string;verified:number;unverified:number;needs_review:number;recovery_due:number}[]}}
export interface Review {due?:number;message:string;next_due_at?:string|null;last_review?:{expression:string;translation:string}|null;card?:{id:string;prompt:string;answer?:string|null;revealed:boolean;direction:"recognition"|"production"}|null}
export interface Preferences {share_transcript:boolean;manual_send:boolean;confirm:boolean;silence_ms:number;show_text:boolean;tts_voice:string;speech_speed:number;switch_pause:number}
export interface Progress {done:number;total:number;label:string;title:string}
export interface Outcome {title:string;detail:string;profile:string|null;level:string;remediation?:boolean}
export const defaultPreferences:Preferences={share_transcript:false,manual_send:true,confirm:false,silence_ms:2500,show_text:true,tts_voice:'M1',speech_speed:.95,switch_pause:50};

export interface ContextReview {due:number;total:number;message:string;next_due_at:string|null;card:{id:string;prompt:string;level:string}|null;feedback:{status:'recalled'|'not_confirmed'|'skipped'|'invalid_input';reference?:string}|null}
