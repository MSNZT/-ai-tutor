"""Authored B2 dialogue scenarios; reference answers are examples, not scripts."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
S=[]
def scenario(id,title,req,steps):
    S.append({'id':'b2_'+id,'title':title,'required':['en.b2.'+req], 'steps':[{'cue':cue,'line':line,'goal':cue,'answers':[answer], 'hint':hint,'targets':[word]} for cue,line,answer,hint,word in steps]})
scenario('career','Выбор предложения работы','t01',[
('Сравни зарплату и гибкость: A платит больше, B позволяет работать удалённо.','Which of the two offers appeals to you more?','A pays more, whereas B offers greater flexibility.','whereas…','trade-off'),
('Объясни, что предпочитаешь B, потому что хочешь продолжать учиться.','Which factor matters most to you at the moment?','I would prioritise flexibility because I want to continue studying.','I would prioritise…','trade-off'),
('Скажи, что перед решением хотел бы уточнить стабильность работы.','Is there anything else you would check before accepting?','I would want to find out more about job security before accepting.','I would want to find out…','job security')])
scenario('negotiation','Переговоры о сроках','t02',[
('Объясни, что финальный анализ не будет готов до понедельника.','Can you deliver the final report this Friday?','Unfortunately, the analysis won’t be complete until Monday.','won’t be complete until…','meet a deadline'),
('Предложи черновик в пятницу и финал в понедельник.','We need something for Friday’s meeting. Is there any flexibility?','We could deliver a draft on Friday and the final version on Monday.','We could deliver…','room for manoeuvre'),
('Подтверди договорённость и пообещай сообщить, если сроки изменятся.','That sounds workable. Can we agree on those dates?','Yes, let’s agree on those dates. I’ll let you know if anything changes.','I’ll let you know if…','meet a deadline')])
scenario('feedback','Обратная связь коллеге','t03',[
('Назови плюс презентации: ясная структура.','What did you think of my presentation?','I thought the presentation was clearly structured.','I thought…','constructive feedback'),
('Объясни, что мелкие подписи затрудняли чтение графиков.','Was there anything I could improve?','Some of the charts were difficult to read because the labels were too small.','…because…','room for improvement'),
('Предложи увеличить шрифт и выделить основные цифры.','What would you suggest I do differently next time?','I would use a larger font and highlight the key figures.','I would…','constructive feedback')])
scenario('evidence','Обсуждение исследования','t04',[
('Передай наблюдение: в опросе 40 человек больше сна связано с лучшим настроением.','What did the survey find?','In the survey of 40 people, more sleep was associated with better mood.','was associated with…','sample size'),
('Уточни, что причинная связь не установлена.','So does that prove that more sleep improved their mood?','No, the survey does not establish a causal relationship.','does not establish…','draw a conclusion'),
('Назови малый размер выборки и предложи более крупное исследование.','What would make the evidence stronger?','The sample size was small, so a larger study would be useful.','The sample size…','sample size')])
scenario('automation','Обсуждение автоматизации','t13',[
('Назови пользу: автоматизация может сократить время ожидания.','Should we automate customer support?','Automation could reduce waiting times.','could reduce…','unintended consequence'),
('Назови риск: необычные запросы могут обрабатываться неверно.','What could go wrong?','The system might mishandle unusual requests.','might…','unintended consequence'),
('Предложи оставить возможность связаться с человеком.','How could we reduce that risk?','We should allow customers to contact a human agent when necessary.','We should allow…','human oversight')])
scenario('debate','Дискуссия о гибкой работе','t17',[
('Признай, что удалённая работа может усложнить совместную работу.','I think working remotely makes collaboration harder.','That’s a valid point; remote work can make collaboration harder.','That’s a valid point…','valid point'),
('Возрази: работа дома может помочь сосредоточиться.','Then why not require everyone to work in the office?','However, working from home can help people concentrate on individual tasks.','However…','counterargument'),
('Предложи гибридный подход: встречи в офисе, самостоятельные задачи дома.','What arrangement would you suggest instead?','I would suggest a hybrid approach, with meetings in the office and individual tasks at home.','I would suggest…','counterargument')])
scenario('complaint','Претензия по заказу','t24',[
('Сообщи номер заказа 123 и что он пришёл повреждённым.','Thank you for contacting customer service. What seems to be the problem?','Order 123 arrived damaged.','Order… arrived…','resolve an issue'),
('Скажи, что предпочитаешь замену, но согласен на возврат, если её нет.','Would you prefer a replacement or a refund?','I would prefer a replacement, but if that is unavailable, I would like to request a refund.','I would prefer…','request a refund'),
('Попроси письменное подтверждение в течение недели.','We will look into this for you.','Could you please confirm the outcome in writing within seven days?','Could you please confirm…','resolve an issue')])
if __name__=='__main__':
    (ROOT/'resources/pedagogy/en_b2_dialogues_v1.json').write_text(json.dumps({'version':1,'language':'en','scenarios':S},ensure_ascii=False,indent=2)+'\n')
