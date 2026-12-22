import {ApiClient} from './shared/api';import {defaultPreferences} from './shared/protocol';import type {Dashboard,Page,Preferences,Review,ContextReview,SessionStatus,Outcome,StartOptions} from './shared/protocol';import {SessionController,message} from './features/session/controller.svelte.js';
export class AppModel{
  token=$state('');dashboard=$state.raw<Dashboard|null>(null);server=$state.raw<SessionStatus|null>(null);page=$state<Page>('home');
  prefs=$state<Preferences>({...defaultPreferences});review=$state.raw<Review|null>(null);contextReview=$state.raw<ContextReview|null>(null);lastSession=$state.raw<Outcome|null>(null);lastRemediation=$state.raw<Outcome|null>(null);
  profileChosen=$state(false);toast=$state('');recovering=$state(false);busy=$state(false);private toastTimer:ReturnType<typeof setTimeout>|undefined;private revision=0;
  api=new ApiClient(()=>this.token,()=>{++this.revision;this.token='';sessionStorage.removeItem('tutorToken');this.dashboard=null;this.review=null;this.contextReview=null;this.lastRemediation=null;this.server=null;this.profileChosen=false;localStorage.removeItem('tutorProfileChosen')});
  session=new SessionController({api:this.api,preferences:()=>({...this.prefs}),error:m=>this.error(m),ended:o=>{if(o.remediation){this.lastRemediation=o;this.lastSession=null;this.page='progress'}else{this.lastSession=o;this.page='home'}this.server=null;void this.refresh()}});
  constructor(){
    const initial=location.hash.slice(1);if(initial){sessionStorage.setItem('tutorToken',initial);history.replaceState(null,'',location.pathname)}
    this.token=sessionStorage.getItem('tutorToken')||'';this.profileChosen=localStorage.getItem('tutorProfileChosen')==='yes';try{const saved=JSON.parse(localStorage.getItem('tutorPreferences')||'{}');for(const key of Object.keys(defaultPreferences) as (keyof Preferences)[]){if(typeof saved[key]===typeof defaultPreferences[key])Object.assign(this.prefs,{[key]:saved[key]})}}catch{}
  }
  error(m:string){this.toast=m;clearTimeout(this.toastTimer);this.toastTimer=setTimeout(()=>this.toast='',5500)}
  save(){localStorage.setItem('tutorPreferences',JSON.stringify(this.prefs))}
  navigate(p:Page){if(this.session.running||this.session.starting||this.recovering)return;this.page=p;window.scrollTo(0,0)}
  async pair(code:string){if(!/^\d{6}$/.test(code.trim())){this.error('Введи шесть цифр.');return}if(this.busy)return;this.busy=true;try{const r=await this.api.json<{token:string}>('/api/pair',{method:'POST',body:{code:code.trim()}});this.token=r.token;sessionStorage.setItem('tutorToken',this.token);this.page='home';await this.refresh()}catch(e){this.error(message(e))}finally{this.busy=false}}
  async refresh(){if(!this.token)return;const rev=++this.revision;try{const status=await this.api.json<SessionStatus>('/api/session');if(rev!==this.revision)return;this.server=status;const dashboard=await this.api.json<Dashboard>('/api/dashboard');if(rev===this.revision)this.dashboard=dashboard}catch(e){this.error(message(e))}}
  async recover(){if(this.session.running||this.session.starting||this.recovering||!this.server?.running)return;const old=this.server;if(!confirm('Завершить занятие, которое уже запущено на Mac? Сохранённые ответы останутся в учебной базе.'))return;this.recovering=true;try{await this.api.send('/api/command',{method:'POST',body:{action:'finish',generation:old.generation}});await this.api.send('/api/events?generation='+old.generation+'&after='+old.seq)}catch(e){this.error(message(e))}finally{this.recovering=false;await this.refresh()}}
  private returnToPendingCheck(){if(!this.dashboard?.pending_a0_check)return false;this.navigate(this.dashboard.level==='A0'?'progress':'profiles');this.error('Сначала вернись к независимой проверке A0 и заверши или пропусти её.');return true}
  async skipPendingA0Check(){
    const profile=this.dashboard?.profile,token=this.dashboard?.pending_a0_check_token;
    if(!profile||!token||this.busy||this.session.running||this.session.starting||this.recovering||!this.server||this.server.running)return;
    if(!confirm('Пропустить открытую независимую проверку? Предъявленный вариант будет закрыт без оценки, повторная самостоятельная проверка потребует нового задания.'))return;
    this.busy=true;++this.revision;
    try{await this.api.json<{ok:boolean}>('/api/a0/skip-pending',{method:'POST',body:{profile_id:profile,token}});this.lastSession=null;this.lastRemediation=null;await this.refresh();this.page=this.dashboard?.level==='A0'?'progress':'home'}
    catch(e){this.error(message(e));await this.refresh()}finally{this.busy=false}
  }
  async start(mode='lesson',options?:StartOptions){if(this.busy||this.session.running||this.session.starting||this.recovering||!this.server||this.server.running)return;
    if(!this.dashboard?.profile){this.navigate('profiles');return}if(mode!=='diagnostic'&&this.returnToPendingCheck())return;if(mode!=='pronunciation'&&this.server.requires_transcript_consent&&!this.prefs.share_transcript){this.navigate('settings');this.error('Разреши передачу текста урока для настроенного на Mac облачного репетитора.');return}
    if(mode==='diagnostic'){
      const mobile=this.dashboard.a0_assessment?.mobile_executor;
      const resumeToken=mobile?.status==='resume'?this.dashboard.pending_a0_check_token:undefined;
      if(!mobile?.modality||(mobile.status==='resume'&&!resumeToken)){this.error('Обнови экран прогресса.');await this.refresh();return}
      options={...options,diagnostic_modality:mobile.modality,diagnostic_resume_token:resumeToken||undefined};
    }
    this.lastRemediation=null;
    try{await this.session.start(mode,this.dashboard.profile,this.dashboard.level,options);this.lastSession=null}catch(e){this.error(message(e));await this.refresh()}}
  async memoryAction(action:'memory_delete',profile_id:string,fields:{fact_id:string}){if(this.busy)return false;this.busy=true;try{this.dashboard=await this.api.json<Dashboard>('/api/profile',{method:'POST',body:{action,profile_id,...fields}});return true}catch(e){this.error(message(e));return false}finally{this.busy=false}}
  async profileAction(action:string,profile_id?:string,name?:string,level?:string){if(this.busy)return;this.busy=true;try{this.dashboard=await this.api.json<Dashboard>('/api/profile',{method:'POST',body:{action,profile_id,name,level}});this.review=null;this.contextReview=null;this.lastRemediation=null;if(action==='create'||action==='select'){this.profileChosen=true;localStorage.setItem('tutorProfileChosen','yes');this.page='home'}else if(action==='logout'||!this.dashboard.profile){this.profileChosen=false;localStorage.removeItem('tutorProfileChosen')}}catch(e){this.error(message(e))}finally{this.busy=false}}
  async contextAction(action:'next'|'answer'|'skip',card_id?:string,answer?:string){
    const profile=this.dashboard?.profile,token=this.token,page=this.page;
    if(this.busy||!profile||this.session.running||this.session.starting||this.returnToPendingCheck())return false;
    this.busy=true;
    try{
      const data=await this.api.json<ContextReview>('/api/vocabulary/context',{method:'POST',body:{action,profile_id:profile,card_id,answer}});
      if(this.dashboard?.profile!==profile||this.token!==token||this.page!==page)return false;
      this.contextReview=data;this.page='context-review';window.scrollTo(0,0);
      return data.feedback?.status!=='invalid_input';
    }catch(e){this.error(message(e));return false}finally{this.busy=false}
  }
  async reviewAction(action:string,card_id?:string,rating?:string){if(this.busy||!this.dashboard?.profile||this.returnToPendingCheck())return;this.busy=true;try{this.review=await this.api.json<Review>('/api/vocabulary',{method:'POST',body:{action,profile_id:this.dashboard.profile,card_id,rating}});this.page='review'}catch(e){this.error(message(e))}finally{this.busy=false}}
  async exportWords(){if(!this.dashboard?.profile)return;try{const data=await this.api.json<{tsv:string}>('/api/vocabulary',{method:'POST',body:{action:'export',profile_id:this.dashboard.profile}});const url=URL.createObjectURL(new Blob([data.tsv],{type:'text/tab-separated-values;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download='ai-tutor-anki.tsv';a.click();setTimeout(()=>URL.revokeObjectURL(url),2000)}catch(e){this.error(message(e))}}
}
