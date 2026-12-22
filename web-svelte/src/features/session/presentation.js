"use strict";
export function createLessonDraft(){
  let key=null,value="",scope=null,taskScope=null,taskValue="";
  const requestKey=(generation,request)=>`${generation}:${request.id}`;
  return {
    /** @param {number} generation @param {{id:number,kind:string,text?:string}} request @param {string|null} task */
    read(generation,request,task=null){
      const next=requestKey(generation,request);
      const nextScope=task&&["answer","guided_answer"].includes(request.kind)?JSON.stringify([generation,task]):null;
      if(key!==next){
        if(nextScope){
          if(taskScope!==nextScope){taskScope=nextScope;taskValue=""}
          value=taskValue
        }else value=request.kind==="confirm"?(request.text||""):"";
        key=next
      }
      scope=nextScope;
      return value
    },
    write(generation,request,text){
      if(key!==requestKey(generation,request))return;
      value=text;if(scope&&scope===taskScope)taskValue=text
    },
    clear(){key=null;value="";scope=null;taskScope=null;taskValue=""}
  }
}
export function lessonStartLabel(current,hasProfile){
  if(!hasProfile)return "Выбрать профиль";
  if(!current)return "Повторить материал";
  return current.completed_steps>0?"Продолжить урок":"Начать урок"
}
export function lessonProgress(event){
  const valid=(done,total)=>Number.isInteger(done)&&Number.isInteger(total)&&total>0&&done>=0&&done<=total;
  if(valid(event.lesson_completed,event.lesson_total)){
    return {done:event.lesson_completed,total:event.lesson_total,
      label:"Шаги урока: "+event.lesson_completed+" из "+event.lesson_total,
      title:typeof event.lesson_title==="string"?event.lesson_title:""}
  }
  if(valid(event.completed,event.total))return {done:event.completed,total:event.total,label:"Шаги этапа: "+event.completed+" из "+event.total,title:""};
  return null
}
export function lessonSummary(reason,code=0,nextTitle=""){
  if(reason==="connection_lost")return {title:"Связь с Mac потеряна",detail:"Подключись снова и проверь состояние занятия. Подтверждённые ранее результаты остаются в учебной базе."};
  if(reason==="pronunciation_pending")return {title:"Тренировка не завершена",detail:"Можно открыть её снова. Основной прогресс не изменился."};
  if(code!==0)return {title:"Занятие прервано",detail:"Проверь сообщение об ошибке. При следующем запуске урок продолжится с сохранённого шага."};
  switch(reason){
    case "pronunciation_complete":return {title:"Тренировка завершена",detail:"Повторение отмечено. Речь не оценивалась; основной прогресс не изменился."};
    case "a0_check_unavailable":return {title:"Проверка пока недоступна",detail:"Обнови экран прогресса."};
    case "a0_check_pending":return {title:"Проверка не завершена",detail:"Ответ не оценён. К открытому заданию можно вернуться, но оно уже не будет свежей попыткой."};
    case "a0_check_ungraded":return {title:"Проверка без подтверждения",detail:"Умение пока не подтверждено. Понадобится новый вариант независимой проверки."};
    case "a0_check_assisted":return {title:"Проверка завершена с повтором",detail:"Наблюдение сохранено, но не считается самостоятельным подтверждением."};
    case "a0_check_positive":return {title:"Положительное наблюдение",detail:"Результат сохранён. Это предварительная независимая оценка, а не присвоение уровня."};
    case "a0_check_review":return {title:"Навык требует закрепления",detail:"Результат сохранён. Повтори материал; для подтверждения нужен новый независимый вариант."};
    case "guided_replay_complete":return {title:"Урок повторён",detail:"Основной учебный прогресс не изменился."};
    case "guided_lesson_complete":return {title:"Урок завершён",detail:nextTitle?"Результаты сохранены. Следующий урок: "+nextTitle+".":"Результаты сохранены. Можно перейти к следующему уроку."};
    case "guided_route_complete":return nextTitle?{title:"Этап завершён",detail:"Следующий этап: "+nextTitle+"."}:{title:"Учебный маршрут завершён",detail:"Пройден подготовленный материал. Это не подтверждение уровня владения языком."};
    case "guided_step_pending":return {title:"Задание ещё не завершено",detail:"В следующий раз продолжишь с незавершённого шага."};
    case "provider_failed":return {title:"Не удалось получить ответ модели",detail:"Следующее занятие начнётся с незавершённого шага."};
    case "free_talk_complete":return {title:"Разговор завершён",detail:"Свободная практика не изменяет прохождение учебного маршрута."};
    case "free_talk_unavailable":return {title:"Разговорная тема пока недоступна",detail:"Сначала пройди первые уроки выбранного уровня."};
    default:return {title:"Занятие завершено",detail:"Можно вернуться к сохранённому учебному маршруту."}
  }
}
/** @param {{kind:string,actions?:string[]}|null|undefined} request @param {string} preferred */
export function replyOptions(request,preferred="voice"){
  const voice=request?.kind==="remote_capture",actions=voice&&Array.isArray(request.actions)?request.actions:[];
  const choice=actions.includes("answer_text");
  return {voice,choice,question:actions.includes("question_text"),mode:choice&&preferred==="text"?"text":"voice"};
}


// Only the worker commits a learner turn. Request text (including edited
// confirmation drafts) belongs to the reply panel, never to the history.
/** @param {{event:string,text?:string,final?:boolean,input_mode?:string,automatic?:boolean}} event */
export function conversationTurn(event){
  if(typeof event.text!=="string"||!event.text.trim())return null;
  if(event.event==="tutor")return {role:"Репетитор",text:event.text};
  if(event.event!=="transcript"||event.final!==true)return null;
  return {role:event.input_mode==="question"?"Твой вопрос":event.input_mode==="written"?"Ты · текст":event.automatic?"Ты · распознано":"Ты",text:event.text};
}


// Guided sessions always begin with authored speech. Diagnostic and topic
// chooser interfaces may legitimately start with silent written interaction.
/** @param {string} mode */
export function openingAudioRequired(mode){
  return ["lesson","replay","remediation"].includes(mode)
}
/** @param {string} kind */
export function openingRequestPolicy(kind){
  if(kind==="start"||kind==="remote_playback")return "prepare";
  if(kind==="provider_error")return "recover";
  return "stop"; // An answer/capture before opening audio is a protocol failure.
}

// Keep consecutive pieces of one explanation together, bounded by the
// current task/committed learner turn. History retains the original events.
/** @param {string[]} messages @param {string} text */
export function appendTutorMessage(messages,text){
  if(!text.trim()||messages.at(-1)===text)return messages;
  return [...messages.slice(-7),text]
}
const normalizePublic=value=>value.replace(/\s+/g,' ').trim();
/** @param {string} container @param {string} text */
export function containsPublicText(container,text){
  return !!normalizePublic(text)&&normalizePublic(container)===normalizePublic(text)
}
/** @param {{prompt:string,cue:string,messages:string[],notice:string,feedback:string,showText:boolean}} view */
export function visibleTutorMessages({prompt,cue,messages,notice,feedback,showText}){
  // Exact (whitespace-insensitive) duplicates only: punctuation, spelling and
  // case can be the very contrast being taught. Never inspect a hidden cue.
  const seen=new Set([prompt,cue].filter(Boolean).map(normalizePublic));
  const candidates=showText?[...messages,feedback,notice]:[notice||(!prompt?(messages.at(-1)||feedback):'')];
  return candidates.filter(text=>{
    const key=normalizePublic(text);
    if(!key||seen.has(key))return false;
    seen.add(key);return true
  })
}
