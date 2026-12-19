"""Coherent practice conversations using only already practised goals.

A plan is a small authored conversation, not a curriculum engine. The session
controller owns when to offer it, task identities, grading and resumption.
A separate practice context prevents it being mislabelled as a transfer slot.
"""
PREFIX='en.pilot.goal.'
# (goal, English utterance, rubric, English follow-up).
# No question depends on a lexical topic outside the required goal set.
CONVERSATIONS=(
    ('first-meeting', 'Давай ненадолго представим, что мы встретились. Я начну разговор, а ты отвечай по-английски.',
     (
        ('greet','Hi!','Suitable English greeting.',''),
        ('name-answer','What’s your name?','Intelligible name or natural English introduction.',''),
        ('farewell','Bye!','Suitable English farewell.',''),
     )),
    ('personal-conversation','Теперь представим, что знакомимся в новой группе. Отвечай как тебе удобно, данные могут быть вымышленными.',
     (
        ('greet','Hello!','Suitable English greeting.',''),
        ('name-ask','','Ask the interlocutor’s name in English.','My name is Sam.'),
        ('name-answer','What’s your name?','Intelligible name or natural English introduction.',''),
        ('how-are-you','How are you?','Suitable English answer about wellbeing.',''),
        ('origin','Where are you from?','Communicates origin in English.',''),
        ('residence','Where do you live?','Communicates residence in English.',''),
        ('farewell','Bye!','Suitable English farewell.',''),
     )),
)

CONVERSATIONS += (
    ('family-meeting','Представь, что знакомишь меня с семьёй. Можно придумать персонажей.',(
        ('greet','Hi!','Suitable greeting.',''),
        ('family-intro','','Introduces a family member or friend in English.',''),
        ('family-have','Do you have a brother?','Answers about having a brother in English.',''),
        ('people-be','','Describes another person in English with a familiar expression.',''),
        ('farewell','Bye!','Suitable farewell.',''),
    )),
    ('guest','Ты в гостях. Поговорим о напитках, затем попроси то, что нужно.',(
        ('greet','Hello!','Suitable greeting.',''),
        ('likes','Do you like tea?','Answers about liking tea.',''),
        ('drink-offer','Would you like coffee?','Accepts or declines.',''),
        ('request-drink','','Politely requests familiar drink or food.','Here you are.'),
        ('thanks','','Expresses thanks.',''),
        ('farewell','Bye!','Suitable farewell.',''),
    )),
    ('meet-later','Договоримся о времени следующей встречи.',(
        ('greet','Hi!','Suitable greeting.',''),
        ('appointment','See you on Monday at three.','Confirms Monday at three.',''),
        ('clock','What time is it?','Names a plausible time.',''),
        ('farewell','Bye!','Suitable farewell.',''),
    )),
)

CONVERSATIONS += (
    ('a1-morning','Поговорим о твоём обычном утре. Можно придумать распорядок.',(
        ('greet','Hi!','Suitable greeting.',''),
        ('routine-questions','What time do you get up?','Communicates time of getting up.',''),
        ('routine-frequency','Do you have breakfast every day?','Answers about breakfast frequency.',''),
        ('farewell','Bye!','Suitable farewell.',''),
    )),
    ('a1-cafe','Ты в кафе. Узнай, есть ли суп, закажи еду и напиток, попроси счёт.',(
        ('food-menu','','Asks whether soup is available.','Yes, we do.'),
        ('food-order','','Orders familiar food or drink politely.',''),
        ('food-without','','Asks for a familiar drink without milk or asks about ingredients.',''),
        ('food-bill','','Requests the bill.','That’s twelve euros.'),
        ('thanks','','Expresses thanks.',''),
    )),
    ('a1-directions','Ты ищешь станцию. Спроси дорогу и уточни маршрут.',(
        ('city-places','','Asks where the station is.','Go straight, then turn left.'),
        ('city-confirm','','Confirms direction or asks to repeat.','Turn left.'),
        ('thanks','','Expresses thanks.',''),
    )),
    ('a1-ticket','Ты на станции. Купи билет, уточни время и платформу.',(
        ('transport-ticket','','Requests a familiar ticket.',''),
        ('transport-time','','Asks the departure time.','The train leaves at nine.'),
        ('transport-platform','','Asks which platform.','Platform three.'),
        ('thanks','','Expresses thanks.',''),
    )),
)

CONVERSATIONS += (
    ('a1-work','Обсудим вымышленную работу и график.',(
        ('work-jobs','What do you do?','Describes job or study.',''),
        ('work-schedule','What time do you start work?','Communicates work start time.',''),
        ('routine-negative','','Describes a day without work.',''),
    )),
    ('a1-leisure','Поговорим об увлечениях.',(
        ('leisure-questions','What do you do in your free time?','Describes familiar leisure activity.',''),
        ('leisure-can','Can you swim?','Answers ability question.',''),
        ('leisure-activities','','Asks or shares familiar interest.',''),
    )),
    ('a1-yesterday','Расскажи о вчерашнем дне.',(
        ('past-questions','What did you do yesterday?','Communicates a past action.',''),
        ('past-story','','Narrates two or more events in order.',''),
    )),
    ('a1-weekend','Договоримся о встрече.',(
        ('plans-going-to','What are you going to do tomorrow?','Communicates a future plan.',''),
        ('plans-invite','','Suggests meeting.','Sorry, I’m busy on Friday.'),
        ('plans-change','','Proposes a different day.','Sounds good.'),
    )),
    ('a1-appointment','Учебная ситуация: вымышленная запись к врачу.',(
        ('health-questions','How do you feel?','Communicates a fictional symptom.',''),
        ('health-appointment','','Requests doctor appointment.',''),
        ('health-appointment','Is Monday at ten okay?','Confirms or proposes alternative.',''),
    )),
)

CONVERSATIONS += (
    ('a2-story','Расскажи историю о вчерашнем дне: что происходило и что случилось неожиданно.',(
        ('past-questions','What did you do yesterday?','Communicates a past event.',''),
        ('story-background','What were you doing at six?','Communicates ongoing past activity at six.',''),
        ('story-interruption','','Describes an event that interrupted an ongoing activity.',''),
        ('story-sequence','','Narrates connected past events.',''),
    )),
    ('a2-hotel','Ты в гостинице. Сообщи о брони, заселись и уточни детали.',(
        ('travel-booking','','Communicates booking and number of nights.','Your room is ready.'),
        ('travel-checkin','','Politely asks to check in.','Could I see your passport, please?'),
        ('travel-booking','','Asks whether breakfast is included.','Breakfast is included.'),
        ('thanks','','Expresses thanks.',''),
    )),
)

CONVERSATIONS += (
    ('a2-travel-problem','Представь, что в поездке потерял вещь и нужно решить проблему.',(
        ('travel-lost','','Reports a missing familiar item.',''),
        ('travel-lost','Where did you last see it?','Communicates familiar last location.',''),
        ('travel-solution','','Requests an appropriate familiar solution.','We can give you another room.'),
        ('thanks','','Expresses thanks.',''),
    )),
    ('a2-experience','Talk about a place you have visited. You can invent the details.',(
        ('experience-ever','Have you ever been to Spain?','Communicates a relevant experience.',''),
        ('experience-detail','','Provides definite past detail or asks when.',''),
        ('experience-result','Have you bought a ticket yet?','Communicates current result.',''),
    )),
    ('a2-choose','Compare a train and a flight, then choose one.',(
        ('compare-options','','Compares two familiar options.',''),
        ('compare-best','','Chooses best option.',''),
        ('compare-enough','','Explains suitability or excessive cost.',''),
    )),
    ('a2-social','Imagine we are making plans for the weekend.',(
        ('social-invite','Would you like to join us on Friday?','Accepts or declines invitation.',''),
        ('social-decline','','Politely suggests another day.',''),
        ('social-uncertainty','Are we still meeting at six?','Confirms or communicates uncertainty.',''),
    )),
)

CONVERSATIONS += (
    ('a2-work-update','Discuss a fictional task and its progress.',(
        ('work-task','','Explains a familiar task and deadline.',''),
        ('work-clarify','','Asks which task to do first.','First finish the report.'),
        ('work-update','','Communicates task status.',''),
    )),
    ('a2-advice','Compare familiar travel options and make a decision.',(
        ('advice-options','','Asks for a recommendation.','You could take the bus. It’s cheaper.'),
        ('opinion-prefer','','Explains preference and reason.',''),
        ('opinion-disagree','','Responds politely to a different option.',''),
    )),
    ('a2-change','The plan has changed. Find another way.',(
        ('travel-delay','','Asks for a solution to a cancellation.','There is another train at six.'),
        ('decision-alternative','','Proposes an alternative.',''),
        ('independent-change','','Confirms the new plan or checks the details.',''),
    )),
)

CONVERSATIONS += (
    ('b1-story','Tell a fictional story about a plan that changed unexpectedly.',(
        ('narrative-detail','What happened?','Gives background, turning point and outcome.',''),
        ('narrative-before','What had happened before that?','Clarifies the order of past events.',''),
        ('relationships-feelings','How did you or the other person feel?','Explains fictional feelings and causes.',''),
    )),
    ('b1-interview','Imagine this is a job interview. Use fictional experience if you prefer.',(
        ('interview-experience','Could you tell me about your experience?','Explains relevant experience and responsibilities.',''),
        ('interview-achievement','Can you give me an example of a problem you solved?','Describes situation, action and result.',''),
        ('work-progress','What have you been working on recently?','Describes ongoing activity and current result.',''),
    )),
    ('b1-tech','Explain a familiar technology to a new colleague.',(
        ('technology-explain','What is a backup, and how do you make one?','Explains purpose and ordered steps.',''),
        ('technology-troubleshoot','My app won’t open. What should I check first?','Asks for detail and suggests safe checks.',''),
        ('work-deadline','Could you tell me when you can send an update?','Agrees to a reasonable next step.',''),
    )),
)

CONVERSATIONS += (
    ('b1-culture','Let’s talk about a film or book.',(
        ('culture-review','What did you like about it?','Reviews a familiar or fictional work.',''),
        ('culture-recommend','Who would you recommend it to?','Tailors recommendation to audience.',''),
        ('culture-review','Was there anything you didn’t like?','Explains a drawback.',''),
    )),
    ('b1-learning','Discuss a way to learn a skill.',(
        ('education-method','How do you prefer to learn a new skill?','Explains method and purpose.',''),
        ('education-teach','Can you explain a backup to someone who is new to computers?','Explains with a concrete example.',''),
        ('education-method','How would you check if the method is helping?','Explains how to assess learning.',''),
    )),
    ('b1-compromise','The client needs key figures tomorrow, but the detailed report takes until Friday.',(
        ('problems-constraints','What are our options?','Compares feasible options.',''),
        ('problems-compromise','How could we meet both needs?','Proposes a concrete compromise.',''),
        ('argument-response','But what if the client needs more detail?','Addresses objection and qualifies solution.',''),
    )),
    ('b1-extended','Discuss a familiar experience and connect it to a different familiar topic.',(
        ('narrative-detail','Tell me about a plan that changed unexpectedly.','Narrates background and outcome.',''),
        ('unscripted-link','','Connects story to a related work or study experience.',''),
        ('hypothetical-choice','If you could change one part of your routine, what would it be?','Explains imagined choice.',''),
        ('argument-response','What might be a disadvantage of that choice?','Acknowledges drawback and responds.',''),
    )),
)

CONVERSATIONS += (
    ('b2-project','Discuss a fictional project with a fixed deadline and an uncertain dependency.',(
        ('professional-scope','','Clarifies essential scope and dependency.',''),
        ('professional-risk','What happens if the data arrives late?','Explains conditional forecast and fallback.',''),
        ('negotiation-conditional','Could we bring the deadline forward?','Proposes a feasible conditional concession.',''),
        ('negotiation-confirm','','Summarizes proposed terms and outstanding items.',''),
    )),
    ('b2-discussion','Discuss a fictional proposal for extended library hours.',(
        ('society-perspectives','','Compares relevant perspectives.',''),
        ('discussion-qualify','Would longer hours help everyone equally?','Qualifies claim and gives relevant exception.',''),
        ('discussion-counterargument','But what about staff workload?','Addresses objection and revises or qualifies position.',''),
        ('society-solutions','','Proposes a limited trial and evaluation.',''),
    )),
    ('b2-explain','Explain a familiar technical process and respond to questions.',(
        ('science-mechanism','','Explains mechanism and constraints.',''),
        ('presentation-qa','Does that work equally well in every situation?','Answers with relevant limitation.',''),
        ('science-evidence','','Distinguishes correlation from causation.',''),
    )),
)

CONVERSATIONS += (
    ('b2-sources','Compare two fictional reports about a train delay.',(
        ('analysis-sources','Both reports cite the same announcement. Are they independent?','Explains source dependence.',''),
        ('analysis-inference','A passenger says the delay was longer. What might explain the difference?','Gives qualified alternatives.',''),
        ('ambiguity-repair','Which journey time should we report?','Clarifies what was measured and preserves uncertainty.',''),
    )),
    ('b2-conflict','A fictional project deadline has changed without notice.',(
        ('conflict-concern','What is your main concern?','States observable impact and a request.',''),
        ('conflict-deescalate','I understand, but the original plan is no longer realistic.','Acknowledges objection and proposes next step.',''),
        ('negotiation-confirm','What exactly are we agreeing to?','Confirms terms and outstanding items.',''),
    )),
    ('b2-extended','Discuss a fictional project with a Friday deadline and a late dependency.',(
        ('extended-integrate','How should we balance scope and testing time?','Compares perspectives and proposes next step.',''),
        ('extended-repair','The sample data will arrive on Thursday evening. How does that change your proposal?','Revises proposal in response to constraint.',''),
        ('extended-integrate','Could you recap what we have agreed and what still needs confirmation?','Summarizes agreement and open items.',''),
    )),
)

CONVERSATIONS += (
    ('c1-precision','Discuss a fictional change in a study or workplace routine.',(
        ('precision-stance','What does the available evidence actually establish?','Separates established facts from interpretation.',''),
        ('precision-focus','What distinction matters most here?','Clarifies meaning or criterion.',''),
        ('argument-refute','Does the improvement prove the change was the cause?','Challenges the inference and qualifies the conclusion.',''),
    )),
    ('c1-presentation','Present a fictional learning method and respond to audience questions.',(
        ('speaking-frame','','Frames a coherent talk with a qualified takeaway.',''),
        ('argument-premises','What assumptions does your argument depend on?','Identifies premises and limitations.',''),
        ('speaking-challenge','Why did your method cause better results?','Clarifies unsupported premise and addresses narrower question.',''),
    )),
    ('c1-negotiation','The client needs preliminary findings before verification is complete.',(
        ('negotiation-nuance','We could consider an earlier date, subject to approval. Is that a commitment?','Distinguishes conditional proposal and accepted terms.',''),
        ('negotiation-safeguard','','Proposes a compromise with explicit safeguard and condition.',''),
        ('register-reframe','Could you summarize that for a new colleague in plain English?','Rephrases the agreement without changing its terms.',''),
    )),
)

CONVERSATIONS += (
    ('c1-humour','Discuss ambiguous humorous expressions and cultural references.',(
        ('humour-irony','A friend says "Perfect timing!" after a long delay. What might that mean?','Explains possible irony and uncertainty.',''),
        ('humour-wordplay','A colleague says they have attachment issues while trying to send an email. What is the joke?','Explains double meaning.',''),
        ('cultural-allusion','A commentator calls an unexpected victory a Cinderella story. Could you explain that reference?','Paraphrases the allusion.',''),
        ('cultural-connotation','Would persistent and stubborn mean the same thing here?','Distinguishes connotation.',''),
    )),
    ('c1-variation','Discuss unfamiliar expressions and clarify intended meaning.',(
        ('regional-vocabulary','The office is on the first floor.','Clarifies physical location if convention is uncertain.',''),
        ('regional-repair',"Let's meet at half seven.",'Confirms intended time.',''),
        ('improvise-repair','So you mean every speaker should use the same expression?','Corrects overbroad interpretation and respects variation.',''),
    )),
    ('c1-capstone','Discuss a fictional voice-practice trial with uncertain equipment availability.',(
        ('capstone-integrate','Attendance improved in one report, but oral performance has not been measured. What would you recommend?','Synthesizes evidence and proposes trial.',''),
        ('argument-refute',"Doesn't higher attendance prove the method works?",'Challenges unsupported inference.',''),
        ('capstone-dialogue','The equipment will not be available until the second week. How should the plan change?','Adapts proposal and addresses constraint.',''),
        ('negotiation-safeguard','What conditions and safeguards would we need?','States terms and safeguards.',''),
        ('capstone-dialogue','Could you recap the decision and what remains unresolved?','Summarizes proposed terms and open issues.',''),
    )),
)

def goals_for(plan):
    return tuple(dict.fromkeys(PREFIX+row[0] for row in plan[2]))
