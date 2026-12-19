import {test,expect} from '@playwright/test';
test('pairing, home and navigation use the same local API',async({page})=>{
  await page.route('**/api/pair',r=>r.fulfill({json:{token:'fixture'}}));
  await page.route('**/api/session',r=>r.fulfill({json:{running:false,generation:0,seq:0}}));
  await page.route('**/api/dashboard',r=>r.fulfill({json:{profile:'p',level:'A0',profiles:[{id:'p',name:'Alex',study_level:'A0'}],available_levels:['A0'],current:{lesson:{id:'greet',title:'Приветствие',goal:'Поздороваться',completed_steps:0,steps:6,status:'current'},topics:[]},phases:[],totals:{completed_lessons:0,lessons:80,completed_steps:0,steps:467},vocabulary:[{expression:'hello',translation:'привет'}]}}));
  await page.goto('/ui/');await page.getByLabel('Код подключения').fill('123456');await page.getByRole('button',{name:'Подключиться'}).click();await expect(page.getByText('Привет, Alex!')).toBeVisible();await page.getByRole('navigation').getByRole('button',{name:'Словарь'}).click();await expect(page.getByText('hello',{exact:true})).toBeVisible();await page.getByLabel('Поиск по словарю').fill('missing');await expect(page.getByText('Ничего не найдено.')).toBeVisible();expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
});

test('recording dock stays centered and tappable on compact and desktop screens',async({page})=>{
  await page.addInitScript(()=>{
    sessionStorage.setItem('tutorToken','fixture');
    localStorage.setItem('tutorPreferences',JSON.stringify({provider:'local'}));
    // A real MediaStream object with no microphone permission or audio data.
    Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:async()=>{
      const ctx=new AudioContext();
      return ctx.createMediaStreamDestination().stream;
    }});
  });
  await page.route('**/api/session',r=>r.fulfill({json:{running:false,generation:0,seq:0,requires_transcript_consent:false}}));
  await page.route('**/api/dashboard',r=>r.fulfill({json:{profile:'p',level:'A0',profiles:[{id:'p',name:'Alex',study_level:'A0',preferred_name:'Аркадий'}],memory:[{id:'m',text:'Люблю музыку',share_cloud:false}],available_levels:['A0'],current:{lesson:{id:'greet',title:'Приветствие',goal:'Поздороваться',completed_steps:0,steps:6,status:'current'},topics:[]},phases:[],totals:{completed_lessons:0,lessons:80,completed_steps:0,steps:467},vocabulary:[]}}));
  await page.route('**/api/start',async r=>{
    expect(r.request().postDataJSON()).not.toHaveProperty('provider');
    await r.fulfill({json:{generation:1}});
  });
  await page.route('**/api/events?**',async r=>{
    await new Promise(resolve=>setTimeout(resolve,150));
    await r.fulfill({json:{running:true,events:[{event:'request',seq:1,id:1,kind:'remote_capture',actions:['upload','discard'],max_seconds:15}]}});
  });
  await page.goto('/ui/');
  await page.getByRole('button',{name:'Настройки'}).click();
  await expect(page.getByText('Поставщик',{exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Профили'}).click();
  await page.getByText('Что обо мне помнит репетитор',{exact:false}).click();
  await expect(page.getByRole('button',{name:'Забыть: Люблю музыку'})).toBeVisible();
  await expect(page.getByText('Добавить факт',{exact:true})).toHaveCount(0);
  await page.getByRole('navigation').getByRole('button',{name:'Главная'}).click();
  await page.getByRole('button',{name:'Начать урок'}).click();
  const mic=page.getByRole('button',{name:'Удерживай, чтобы говорить'});
  await expect(mic).toBeEnabled();
  for(const width of [320,390,1280]){
    await page.setViewportSize({width,height:844});
    const box=await mic.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x+box!.width).toBeLessThanOrEqual(width);
    expect(box!.y+box!.height).toBeLessThanOrEqual(844);
    expect(Math.abs(box!.x+box!.width/2-width/2)).toBeLessThan(95);
    await expect(page.getByRole('button',{name:'Пауза'})).toBeVisible();
    await expect(page.getByRole('button',{name:'Завершить занятие'})).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy();
  }
});
