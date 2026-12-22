"use strict";
import test from "node:test";
import assert from "node:assert/strict";
import {createLessonDraft,lessonStartLabel,lessonSummary,lessonProgress,replyOptions,conversationTurn,openingAudioRequired,openingRequestPolicy,appendTutorMessage,visibleTutorMessages,containsPublicText} from "../src/features/session/presentation.js";
test("draft survives redraw and empty edit on the same request",()=>{
  const draft=createLessonDraft(),r={id:1,kind:"answer"};
  assert.equal(draft.read(1,r),"");draft.write(1,r,"I am Sam.\nI live here.");
  assert.equal(draft.read(1,r),"I am Sam.\nI live here.");
  draft.write(1,r,"");assert.equal(draft.read(1,r),"")
});
test("confirmation correction survives redraw",()=>{
  const draft=createLessonDraft(),r={id:2,kind:"confirm",text:"I am sand"};
  assert.equal(draft.read(1,r),"I am sand");draft.write(1,r,"I am Sam");
  assert.equal(draft.read(1,r),"I am Sam")
});
test("new request or worker does not inherit old response",()=>{
  const draft=createLessonDraft(),a={id:1,kind:"answer"},b={id:2,kind:"answer"};
  draft.read(1,a);draft.write(1,a,"old");assert.equal(draft.read(1,b),"");
  draft.write(1,b,"old again");assert.equal(draft.read(2,b),"");
  draft.write(1,b,"stale event");assert.equal(draft.read(2,b),"");
  draft.write(2,b,"new");draft.clear();assert.equal(draft.read(2,b),"")
});
test("start action reflects profile and lesson status",()=>{
  assert.equal(lessonStartLabel(null,false),"Выбрать профиль");
  assert.equal(lessonStartLabel(null,true),"Повторить материал");
  assert.equal(lessonStartLabel({completed_steps:0},true),"Начать урок");
  assert.equal(lessonStartLabel({completed_steps:2},true),"Продолжить урок")
});
test("session outcomes distinguish completion, unfinished work and failure",()=>{
  assert.equal(lessonSummary("guided_lesson_complete").title,"Урок завершён");
  assert.match(lessonSummary("guided_route_complete").detail,/не подтверждение уровня/);
  assert.match(lessonSummary("guided_step_pending").detail,/незавершённого шага/);
  assert.equal(lessonSummary("guided_lesson_complete",1).title,"Занятие прервано");
  assert.equal(lessonSummary("connection_lost").title,"Связь с Mac потеряна");
  assert.match(lessonSummary("free_talk_complete").detail,/не изменяет/)
});
test("written transfer retains text for a corrected resubmission only on the same task",()=>{
  const draft=createLessonDraft(),a={id:1,kind:"answer"},b={id:2,kind:"answer"},c={id:3,kind:"answer"};
  draft.read(1,a,"task.transfer.one");draft.write(1,a,"My draft.");
  assert.equal(draft.read(1,b,"task.transfer.one"),"My draft.");
  assert.equal(draft.read(1,c,"task.transfer.two"),"");
  draft.write(1,c,"Other draft.");
  assert.equal(draft.read(2,a,"task.transfer.two"),"");
  draft.write(2,a,"New draft.");draft.clear();
  assert.equal(draft.read(2,b,"task.transfer.two"),"")
});
test("guided answer survives a text question and voice confirmation on the same board task",()=>{
  const draft=createLessonDraft(),question=createLessonDraft();
  const a={id:10,kind:"guided_answer"},confirm={id:11,kind:"confirm",text:"Why?"},b={id:12,kind:"guided_answer"};
  draft.read(1,a,"task.guided.write");draft.write(1,a,"My name");
  question.read(1,a);question.write(1,a,"Что дальше?");
  assert.equal(draft.read(1,a,"task.guided.write"),"My name");
  assert.equal(draft.read(1,confirm),"Why?");
  draft.write(1,confirm,"Why is this?");
  assert.equal(draft.read(1,b,"task.guided.write"),"My name");
  assert.equal(question.read(1,b),"");
  draft.clear();assert.equal(draft.read(1,b,"task.guided.write"),"");
});
test("intermediate phase is not full route completion",()=>{
  assert.equal(lessonSummary("guided_route_complete",0,"Первые вопросы").title,"Этап завершён");
  assert.match(lessonSummary("guided_route_complete",0,"Первые вопросы").detail,/Первые вопросы/);
  assert.match(lessonSummary("guided_lesson_complete",0,"Имя").detail,/Имя/);
  assert.equal(lessonSummary("guided_route_complete",1,"Первые вопросы").title,"Занятие прервано")
});
test("progress prefers actual lesson counters and rejects invalid totals",()=>{
  assert.deepEqual(lessonProgress({lesson_completed:6,lesson_total:6,lesson_title:"Приветствие",completed:6,total:40}),
    {done:6,total:6,label:"Шаги урока: 6 из 6",title:"Приветствие"});
  assert.equal(lessonProgress({completed:7,total:40}).label,"Шаги этапа: 7 из 40");
  assert.equal(lessonProgress({completed:8,total:5}),null)
});

test("reply mode follows current server capability, not the saved preference",()=>{
  const strict={kind:"remote_capture",actions:["upload","discard","question_text"]};
  const flexible={kind:"remote_capture",actions:["upload","discard","answer_text","question_text"]};
  assert.deepEqual(replyOptions(strict,"text"),{voice:true,choice:false,question:true,mode:"voice"});
  assert.deepEqual(replyOptions(flexible,"text"),{voice:true,choice:true,question:true,mode:"text"});
  assert.equal(replyOptions(flexible).mode,"voice");
  assert.equal(replyOptions({kind:"confirm",actions:["answer_text"]},"text").choice,false);
});

test("replay does not modify the main route",()=>{assert.equal(lessonSummary("guided_replay_complete").title,"Урок повторён");assert.match(lessonSummary("guided_replay_complete").detail,/не изменился/)});


test("history only accepts committed turns; confirmation drafts are separate",()=>{
  const draft=createLessonDraft(),request={id:4,kind:"confirm",text:"I am sand"};
  assert.equal(draft.read(1,request),"I am sand");
  assert.equal(conversationTurn({event:"transcript",text:"I am sand",automatic:false}),null);
  assert.equal(conversationTurn({event:"beta_transcript_candidate",text:"I am sand"}),null);
  draft.write(1,request,"I am Sam");
  assert.equal(conversationTurn({event:"request",text:"I am sand"}),null);
  assert.deepEqual(conversationTurn({event:"transcript",final:true,text:draft.read(1,request)}),{role:"Ты",text:"I am Sam"});
  draft.clear();
  assert.equal(conversationTurn({event:"transcript",final:false,text:"discarded"}),null);
  assert.deepEqual(conversationTurn({event:"transcript",final:true,text:"Hi",input_mode:"written"}),{role:"Ты · текст",text:"Hi"});
  assert.deepEqual(conversationTurn({event:"transcript",final:true,text:"Что значит Hi?",input_mode:"question"}),{role:"Твой вопрос",text:"Что значит Hi?"});
  assert.deepEqual(conversationTurn({event:"transcript",final:true,text:"Hello",automatic:true}),{role:"Ты · распознано",text:"Hello"});
  assert.deepEqual(conversationTurn({event:"tutor",text:"Hi!"}),{role:"Репетитор",text:"Hi!"});
  assert.equal(conversationTurn({event:"transcript",final:true,text:" "}),null)
});

test("opening audio gate cannot expose a guided answer before playback",()=>{
  for(const mode of ["lesson","replay","remediation"])assert.equal(openingAudioRequired(mode),true);
  for(const mode of ["talk","diagnostic","pronunciation"])assert.equal(openingAudioRequired(mode),false);
  for(const kind of ["start","remote_playback"])assert.equal(openingRequestPolicy(kind),"prepare");
  assert.equal(openingRequestPolicy("provider_error"),"recover");
  for(const kind of ["remote_capture","answer","guided_answer","confirm"])assert.equal(openingRequestPolicy(kind),"stop")
});

test("tutor explanation grows without duplicate consecutive messages and is bounded",()=>{
  let messages=[];
  for(const text of ["First","Second","Second","Third"])messages=appendTutorMessage(messages,text);
  assert.deepEqual(messages,["First","Second","Third"]);
  for(let i=0;i<20;i++)messages=appendTutorMessage(messages,String(i));
  assert.deepEqual(messages,["12","13","14","15","16","17","18","19"]);
});
test("public explanation avoids duplicates, preserves contrasts and honors the text toggle",()=>{
  const view={prompt:"Повтори.",cue:"I am Sam.",messages:["Повтори.","I am Sam.","I am sam.","Правило to be","Ещё один пример"],notice:"Ещё один пример",feedback:"Верно!",showText:true};
  assert.deepEqual(visibleTutorMessages(view),["I am sam.","Правило to be","Ещё один пример","Верно!"]);
  assert.deepEqual(visibleTutorMessages({...view,showText:false}),["Ещё один пример"]);
  assert.deepEqual(visibleTutorMessages({...view,notice:"",showText:false}),[]);
  assert.deepEqual(visibleTutorMessages({...view,prompt:"",notice:"",showText:false}),["Ещё один пример"]);
  assert.equal(containsPublicText("I am Sam.","I am sam."),false);
  assert.equal(containsPublicText("I am Sam.", " I  am Sam. "),true);
});
