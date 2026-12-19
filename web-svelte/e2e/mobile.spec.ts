import {test,expect} from '@playwright/test';
test('pairing, home and navigation use the same local API',async({page})=>{
  await page.route('**/api/pair',r=>r.fulfill({json:{token:'fixture'}}));
  await page.route('**/api/session',r=>r.fulfill({json:{running:false,generation:0,seq:0}}));
  await page.route('**/api/dashboard',r=>r.fulfill({json:{profile:'p',level:'A0',profiles:[{id:'p',name:'Alex',study_level:'A0'}],available_levels:['A0'],current:{lesson:{id:'greet',title:'Приветствие',goal:'Поздороваться',completed_steps:0,steps:6,status:'current'},topics:[]},phases:[],totals:{completed_lessons:0,lessons:80,completed_steps:0,steps:467},vocabulary:[{expression:'hello',translation:'привет'}]}}));
  await page.goto('/ui/');await page.getByLabel('Код подключения').fill('123456');await page.getByRole('button',{name:'Подключиться'}).click();await expect(page.getByText('Привет, Alex!')).toBeVisible();await page.getByRole('navigation').getByRole('button',{name:'Словарь'}).click();await expect(page.getByText('hello',{exact:true})).toBeVisible();await page.getByLabel('Поиск по словарю').fill('missing');await expect(page.getByText('Ничего не найдено.')).toBeVisible()
});
