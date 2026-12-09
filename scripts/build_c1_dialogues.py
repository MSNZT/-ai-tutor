"""Authored C1 dialogue scenarios; reference answers are examples, not scripts."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
S=[]
def scenario(id,title,req,steps):
    S.append({'id':'c1_'+id,'title':title,'required':['en.c1.'+req], 'steps':[{'cue':cue,'line':line,'goal':cue,'answers':[answer], 'hint':hint,'targets':[word]} for cue,line,answer,hint,word in steps]})
scenario('negotiation','Условный компромисс на переговорах','t01',[
('Уточни, какой интерес стоит за требованием подписать контракт сегодня.','We need a signed annual contract today.','What makes signing a full annual contract today essential for your team?','What makes… essential?','underlying interest'),
('Предложи трёхмесячный пробный контракт с условием продления после проверки качества.','We need predictable revenue. What could you offer?','We could offer a three-month contract with an extension subject to a satisfactory quality review.','subject to…','subject to'),
('Уточни, что решение о продлении ещё не принято, и предложи согласовать критерии.','So can I announce a year-long agreement?','Not yet. Let us agree on the criteria for an extension before making that commitment.','Not yet…','subject to')])
scenario('presentation','Вопросы после презентации','t02',[
('Сообщи главный вывод: пилот сократил ожидание с 12 до 9 минут, но точность не измерялась.','What is the key takeaway from the pilot?','Average waiting time fell from twelve to nine minutes, but accuracy was not measured.','Average waiting time…','key takeaway'),
('Объясни, почему четырёх недель недостаточно для оценки годового эффекта.','Can we expect the same result a year from now?','Four weeks of data cannot establish whether the effect will last a year.','cannot establish…','on the basis of'),
('Предложи ограниченное продление с проверкой скорости и точности.','What decision would you recommend today?','I recommend a limited extension with monitoring of both waiting times and accuracy.','I recommend…','on the basis of')])
scenario('methodology','Критика исследования','t04',[
('Обозначь самоотбор: участники сами выбирали приложение.','Our users performed better than non-users. Is that enough to prove the app works?','Not necessarily. Self-selection may have introduced selection bias.','Not necessarily…','selection bias'),
('Назови мотивацию возможным смешивающим фактором.','What else could explain the difference?','Motivation could be a confounding variable because it may influence both app use and performance.','could be…','confounding variable'),
('Предложи сравнение сопоставимых групп или случайное распределение, если возможно.','How would you improve the study?','I would compare groups with similar baseline characteristics or use random assignment if feasible.','I would…','confounding variable')])
scenario('ethics','Этическая дискуссия','t06',[
('Признай возможную пользу мониторинга для безопасности, не утверждая доказанную эффективность.','Should we track students throughout the school day?','Tracking might help staff respond to emergencies, but its effectiveness would need evidence.','might help…','collective welfare'),
('Объясни конфликт с приватностью и автономией.','What is your main objection?','Continuous tracking could interfere with students’ privacy and individual autonomy.','could interfere…','individual autonomy'),
('Предложи временную передачу местоположения только на отдельных мероприятиях.','Is there a less intrusive alternative?','We could limit location sharing to specific supervised activities and turn it off afterwards.','We could limit…','individual autonomy')])
scenario('disagreement','Дипломатичное несогласие','t15',[
('Признай важность жалоб, но оспорь вывод о большинстве клиентов.','Two customers complained. Clearly most customers dislike the product.','The complaints deserve attention, but I am not convinced that two cases justify that conclusion.','I am not convinced…','follow from'),
('Предложи проверить более широкую обратную связь.','What evidence would you need?','I would compare these complaints with broader customer feedback before drawing a conclusion.','I would compare…','challenge an assumption'),
('Предложи исправить конкретную проблему сейчас, сохранив неопределённость общей оценки.','Should we wait before addressing any issues?','No. We can address the specific complaints now while investigating how widespread the issue is.','while investigating…','challenge an assumption')])
scenario('facilitation','Ведение сложного совещания','t18',[
('Признай важность дизайна и верни обсуждение к безопасности.','We have spent twenty minutes debating the design. What should we do next?','The design matters, but before we move on, could we return to the safety requirements?','Before we move on…','return to a point'),
('Предоставь слово участнику, который ещё не выступал.','Sam has been quiet throughout the discussion.','Sam, would you like to share your view before we decide?','Would you like…','give someone the floor'),
('Резюмируй: безопасность приоритетна, конкретные критерии ещё нужно согласовать.','Can we say the decision is final?','We have agreed to prioritise safety, but the specific criteria remain to be agreed.','remain to be agreed…','return to a point')])
scenario('synthesis','Синтез данных для решения','t25',[
('Передай: опрос сотрудников показывает интерес к гибкости, интервью менеджеров — сложности координации.','What do the two sources tell us about flexible hours?','Employees value flexibility, whereas managers report coordination difficulties.','whereas…','common ground'),
('Укажи, что аудит не обнаружил надёжных данных производительности.','Does the evidence settle the productivity question?','No. The audit identifies a lack of reliable productivity data, so the evidence remains inconclusive.','remains inconclusive…','inconclusive evidence'),
('Предложи пилот с измерением результатов и согласованными часами связи.','What would be a sensible next step?','A trial with agreed core hours and clear outcome measures could test whether flexibility works in practice.','A trial with…','common ground')])
if __name__=='__main__':
    (ROOT/'resources/pedagogy/en_c1_dialogues_v1.json').write_text(json.dumps({'version':1,'language':'en','scenarios':S},ensure_ascii=False,indent=2)+'\n')
