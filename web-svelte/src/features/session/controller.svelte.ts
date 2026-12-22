import type {Request, TutorEvent, SessionStatus, Progress, Outcome, ReplyMode, Preferences, StudyTable, StartOptions} from '../../shared/protocol';
import {createAudio,pcm16} from '../../audio/transport.js';
import {lessonProgress,lessonSummary,replyOptions,createLessonDraft,conversationTurn,openingAudioRequired,openingRequestPolicy,appendTutorMessage} from './presentation.js';
import type {ApiClient} from '../../shared/api';
import {eventRetryDelay} from './poll-retry.js';
type Hooks={api:ApiClient;preferences:()=>Preferences;error:(message:string)=>void;ended:(outcome:Outcome)=>void};
export class SessionController {
  running=$state(false);replaying=$state(false);remediating=$state(false);diagnostic=$state(false);pronunciation=$state(false);diagnosticSpeech=$state(false);starting=$state(false);controlPending=$state(false);
  recording=$state(false);sending=$state(false);phase=$state('off');openingAudio=$state(false);
  request=$state.raw<Request|null>(null);generation=$state(0);
  lessonTitle=$state('');prompt=$state('');stimulus=$state('');stimulusFormat=$state<'study'|'literal'>('literal');options=$state.raw<string[]>([]);lessonLines=$state.raw<string[]>([]);board=$state.raw<StudyTable|null>(null);assemblySelection=$state.raw<number[]>([]);assemblyOpen=$state(false);
  feedback=$state('');notice=$state('');currentTutor=$state('');tutorMessages=$state.raw<string[]>([]);currentLearner=$state('');turns=$state.raw<{role:string;text:string}[]>([]);
  progress=$state.raw<Progress|null>(null);replyMode=$state<ReplyMode>('voice');
  oralTask=$state(false);transferWriting=$state(false);writingTask=$state<string|null>(null);
  level=$state('A0');profile=$state<string|null>(null);
  readonly draft=createLessonDraft();readonly questions=createLessonDraft();
  private after=0;private epoch=0;private pollId=0;private summaryReason='';private nextTitle='';
  private audio;private abort:AbortController|null=null;
  constructor(private hooks:Hooks){this.audio=createAudio((active:boolean,sending:boolean)=>{this.recording=active;this.sending=sending},hooks.error)}
  async start(mode:string,profile:string,level:string,options?:StartOptions){
    if(this.running||this.starting)return;this.starting=true;
    try{
      const speech=mode==='diagnostic'&&['say','hear_say','dialogue'].includes(options?.diagnostic_modality||'');
      await this.audio.prepare(mode!=='pronunciation'&&(mode!=='diagnostic'||speech));
      const result=await this.hooks.api.json<{generation:number}>('/api/start',{method:'POST',body:{...this.hooks.preferences(),mode,profile_id:profile,level,...options}});
      this.remediating=mode==='remediation';this.replaying=mode==='replay'||this.remediating;this.diagnostic=mode==='diagnostic';this.pronunciation=mode==='pronunciation';this.diagnosticSpeech=speech;this.generation=result.generation;this.after=0;++this.epoch;this.running=true;this.openingAudio=openingAudioRequired(mode);this.phase='loading';this.request=null;
      this.draft.clear();this.questions.clear();this.profile=profile;this.level=level;this.turns=[];this.lessonTitle='';this.prompt='';this.stimulus='';this.stimulusFormat='literal';this.tutorMessages=[];this.options=[];this.lessonLines=[];this.board=null;this.assemblySelection=[];this.assemblyOpen=false;this.feedback='';this.notice='';this.currentTutor=this.currentLearner='';this.progress=null;this.replyMode='voice';this.oralTask=false;this.transferWriting=false;this.writingTask=null;this.summaryReason='';this.nextTitle='';
      void this.poll(++this.pollId)
    }catch(e){this.audio.release();throw e}finally{this.starting=false}
  }
  capture(){
    const r=this.request;if(!this.running||this.openingAudio||this.controlPending||this.phase==='paused'||!r||r.kind!=='remote_capture'||replyOptions(r,this.replyMode).mode==='text'||this.recording)return false;
    return this.audio.start(r,this.generation,this.hooks.preferences().manual_send,()=>void this.sendRecording())
  }
  cancelCapture(){this.audio.stopCapture()}
  async sendRecording(){
    const rec=await this.audio.take();
    // Capture the active request after the asynchronous audio flush.
    // Both the id and generation must still match; a paused/expired request
    // must not be sent or restored from a stale recording.
    const r=this.request,epoch=this.epoch;
    if(!rec||!r||rec.generation!==this.generation||r.id!==rec.id)return;
    this.request=null;
    try{const data=pcm16(rec);if(data.byteLength<3200){this.restore(r,epoch);this.hooks.error('Запись слишком короткая. Удерживай микрофон и попробуй снова.');return}
      await this.hooks.api.send('/api/voice?id='+rec.id+'&generation='+rec.generation,{method:'POST',body:data,headers:{'Content-Type':'application/octet-stream'}})
    }catch(e){this.hooks.error(message(e));this.restore(r,epoch)}
  }
  private restore(r:Request,epoch:number){if(this.running&&!this.request&&this.epoch===epoch)this.request=r}
  async respond(action:string,text=''){
    const r=this.request,g=this.generation,epoch=this.epoch;if(!r||!this.running||!r.actions.includes(action))return;
    if(['answer','confirm','question_text','answer_text','board_try'].includes(action)&&!text.trim())return;
    if(['question_text','answer_text'].includes(action)&&(text.length>1000||this.recording||this.controlPending))return;
    this.request=null;try{await this.hooks.api.send('/api/command',{method:'POST',body:{action,id:r.id,text,generation:g}})}
    catch(e){if(g===this.generation&&epoch===this.epoch&&this.running){this.hooks.error(message(e));this.restore(r,epoch)}}
  }
  async control(action:string){
    if(!this.running||this.controlPending)return;
    const g=this.generation,r=this.request,epoch=++this.epoch;this.controlPending=true;this.audio.stopCapture();this.audio.stopPlayback();this.request=null;
    try{await this.hooks.api.send('/api/command',{method:'POST',body:{action,generation:g}})}
    catch(e){if(g===this.generation&&this.running){this.hooks.error(message(e));if(r&&epoch===this.epoch&&!this.request){this.request=r;if(r.kind==='remote_playback')void this.play(r)}}}
    finally{if(g===this.generation&&this.running)this.controlPending=false}
  }
  private async play(r:Request){
    const epoch=++this.epoch,g=this.generation;this.audio.stopCapture();this.audio.stopPlayback();
    const current=()=>g===this.generation&&epoch===this.epoch&&this.request?.id===r.id;
    try{
      const wav=await (await this.hooks.api.send('/api/audio/'+encodeURIComponent(r.audio||'')+'?generation='+g)).arrayBuffer();
      if(current()){
        const started=await this.audio.play(wav,current,()=>void this.respond('played'));
        // play() completes only after client decode/resume/source.start.
        if(started&&current())this.openingAudio=false
      }
    }catch(e){if(current()){this.hooks.error(this.openingAudio?'Не удалось подготовить первое аудио. Начни занятие снова.':'Не удалось проиграть аудио.');void this.respond('playback_failed')}}
  }
  handle(e:TutorEvent){
    switch(e.event){
      case 'phase':this.phase=e.phase||'off';if(this.phase==='paused'){++this.epoch;this.audio.stopCapture();this.audio.stopPlayback();this.request=null}break;
      case 'guided_progress':this.progress=lessonProgress(e);break;
      case 'lesson':this.draft.clear();this.questions.clear();this.lessonTitle=e.title||'';this.lessonLines=e.lines||[];this.prompt=this.stimulus=this.feedback=this.notice=this.currentTutor=this.currentLearner='';this.stimulusFormat='literal';this.tutorMessages=[];this.options=[];this.board=null;this.assemblySelection=[];this.assemblyOpen=false;this.oralTask=false;this.writingTask=null;this.transferWriting=false;break;
      case 'task':this.draft.clear();this.questions.clear();this.prompt=e.prompt||'';this.stimulus=e.stimulus||'';this.stimulusFormat=e.stimulus_format==='study'?'study':'literal';this.tutorMessages=[];this.options=e.options||[];this.board=e.board?.type==='table'?e.board:null;this.assemblySelection=[];this.assemblyOpen=false;this.feedback=this.notice=this.currentTutor=this.currentLearner='';this.oralTask=!!e.oral;this.writingTask=!e.oral&&!this.options.length&&e.id?String(e.id):null;this.transferWriting=String(e.id||'').startsWith('task.transfer.')&&!this.options.length&&!e.oral&&!e.has_audio;break;
      case 'tutor':case 'transcript':{const turn=conversationTurn(e);if(!turn)break;if(e.event==='tutor'){this.currentTutor=turn.text;this.tutorMessages=appendTutorMessage(this.tutorMessages,turn.text);this.notice=''}else{this.currentLearner=turn.text;this.currentTutor=this.feedback=this.notice='';this.tutorMessages=[]}this.turns=[...this.turns.slice(-99),turn];break}
      case 'feedback':this.feedback=e.text||'';if(this.writingTask)this.draft.clear();break;
      case 'notice':case 'phoneme':this.notice=e.text||'';break;
      case 'error':this.hooks.error(e.text||'Ошибка');break;
      case 'summary':this.summaryReason=e.reason||'';this.nextTitle=e.next_phase_title||e.next_lesson_title||'';this.notice=lessonSummary(this.summaryReason,0,this.nextTitle).detail;break;
      case 'request':{++this.epoch;const r=e as unknown as Request;this.request=r;
        if(this.openingAudio&&openingRequestPolicy(r.kind)==='stop'){
          this.hooks.error('Первое аудио не подготовлено. Начни занятие снова.');void this.control('finish');break
        }
        if(r.kind==='start')void this.respond('start');else if(r.kind==='remote_capture'){this.currentLearner='';this.audio.stopCapture();this.audio.stopPlayback()}else if(r.kind==='remote_playback')void this.play(r);break}
      case 'request_expired':if(this.request?.id===e.id){++this.epoch;this.audio.stopCapture();this.audio.stopPlayback();this.request=null}break;
      case 'worker_end':this.finish(this.summaryReason,e.code??0);break;
    }
  }
  private finish(reason:string,code=0){
    if(!this.running)return;this.running=false;this.openingAudio=false;this.controlPending=false;++this.epoch;this.request=null;this.draft.clear();this.questions.clear();this.audio.release();this.abort?.abort();
    const summary=lessonSummary(this.pronunciation&&!reason?'pronunciation_pending':this.diagnostic&&!reason?'a0_check_pending':reason,code,this.nextTitle);
    this.hooks.ended({...summary,...(this.replaying&&reason!=='guided_replay_complete'?{detail:'Повторение не завершено. Основной прогресс не изменился; урок можно начать заново.'}:{}),profile:this.profile,level:this.level,remediation:this.remediating});this.replaying=false;this.remediating=false;this.diagnostic=false;this.pronunciation=false;this.diagnosticSpeech=false
  }
  private async poll(id:number){
    this.abort?.abort();const abort=new AbortController();this.abort=abort;
    let failures=0;
    while(id===this.pollId&&this.running&&!abort.signal.aborted){
      let data:{reset?:boolean;running:boolean;events:TutorEvent[]};
      try{
        data=await this.hooks.api.json<typeof data>('/api/events?generation='+this.generation+'&after='+this.after,{signal:abort.signal});
      }catch(e){
        if(id!==this.pollId||abort.signal.aborted||!this.running)return;
        const delay=eventRetryDelay(e,failures);
        if(delay!==null){failures++;await new Promise<void>(resolve=>setTimeout(resolve,delay));continue}
        this.finish('connection_lost');return
      }
      failures=0;
      if(id!==this.pollId||abort.signal.aborted||!this.running)return;
      try{
        if(data.reset){this.finish('connection_lost');return}
        for(const e of data.events){if(e.seq<=this.after)continue;this.after=e.seq;this.handle(e);if(!this.running)return}
        if(!data.running){this.finish(this.summaryReason);return}
      }catch(e){if(id===this.pollId&&!abort.signal.aborted&&this.running)this.finish('connection_lost');return}
    }
  }
  dispose(){++this.pollId;++this.epoch;this.abort?.abort();this.audio.release()}
}
export const message=(e:unknown)=>e instanceof Error?e.message:String(e);
