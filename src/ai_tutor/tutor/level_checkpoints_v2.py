"""Internal oral checkpoints, version 1. Not CEFR certification."""
from .a0_checkpoint_v2 import PLAN as A0_PLAN, ANCHORS as A0_ANCHORS

PREFIX='en.pilot.goal.'
# Representative new combinations of familiar material. Both modalities
# must be sampled separately; checkpoint scores are not transfer slots.
A1_ROWS=(
    ('routine-questions','I usually get up at six. I have breakfast at seven.',
     'Identifies usual rising time 6 and breakfast time 7.',
     'Узнай, во сколько собеседник завтракает.','','Asks breakfast time.'),
    ('home-position','There are two books on the table and a bag under the chair.',
     'Identifies two books on table and bag under chair.',
     'Объясни, что телефон под стулом, а книга на столе.','','Communicates both locations.'),
    ('food-without','I’d like some soup and a cup of tea without milk.',
     'Identifies soup and tea without milk.',
     'Закажи кофе без молока и салат.','','Orders both items, coffee without milk.'),
    ('shop-choice','The black shoes are forty euros. The blue shoes are thirty euros.',
     'Identifies black shoes 40 euros and blue shoes 30 euros.',
     'Выбери синие туфли и объясни, что они дешевле.','','Chooses blue shoes and says they are cheaper.'),
    ('city-directions','Go straight, then turn right at the station.',
     'Identifies straight then right at station.',
     'Объясни путь: прямо, затем налево у кафе.','','Gives both directions in order.'),
    ('transport-platform','The train to Madrid leaves at half past six, from platform seven.',
     'Identifies Madrid, 6:30 and platform 7.',
     'Уточни платформу и время отправления поезда.','','Asks both questions.'),
    ('work-third-person','She works in an office. She doesn’t work on Sunday.',
     'Identifies office job and no work Sunday.',
     'Расскажи, что он учится и работает в офисе.','','Communicates both facts about him.'),
    ('leisure-questions','I often read books, but I never play football.',
     'Identifies frequent reading and never playing football.',
     'Спроси, как часто собеседник играет в футбол.','','Asks frequency of football.'),
    ('past-story','First I went to a café. Then I saw a friend. After that I went home.',
     'Identifies café, friend, home in that order.',
     'Расскажи: вчера купил билет, пошёл в кафе, затем домой.','','Narrates all three past actions in order.'),
    ('plans-change','I’m busy on Monday. Can we meet on Tuesday at six instead?',
     'Identifies Monday unavailable and Tuesday at six proposed.',
     'Откажись от встречи во вторник и предложи среду в семь.','','Declines Tuesday and proposes Wednesday at seven.'),
    ('health-appointment','Your appointment is on Thursday at eight.',
     'Identifies fictional appointment Thursday at 8.',
     'Попроси записать тебя к врачу в пятницу в девять.','','Requests fictional doctor appointment Friday at 9.'),
    ('daily-repair','No coffee today. We have tea.',
     'Identifies coffee unavailable, tea available.',
     'Кофе нет. Попроси вместо него чай.','','Requests tea instead of coffee.'),
)
A1_PLAN=tuple((PREFIX+name,kind,scene,audio,rubric)
              for name,heard,lr,scene,spoken,sr in A1_ROWS
              for kind,scene,audio,rubric in (
                  ('listening','Послушай и передай смысл. Можно по-русски.',heard,lr),
                  ('speaking',scene,spoken,sr)))
A1_ANCHORS=tuple(PREFIX+n for n in ('routine-questions','food-without','transport-platform','past-story','plans-change'))
A2_ROWS=(
    ('story-sequence','I was waiting for the bus when I saw a friend. In the end we went to a café.','Identifies waiting, seeing friend, and café.','Расскажи небольшую историю: что происходило и что случилось.','','Narrates ongoing activity and past event coherently.'),
    ('travel-checkin','Your room is on the first floor. Breakfast is included.','Identifies first floor and breakfast included.','Сообщи о брони и попроси заселиться.','','Communicates booking and polite check-in request.'),
    ('travel-delay','Your flight has been cancelled. There is another flight at ten.','Identifies cancellation and alternative at ten.','Рейс отменён. Уточни другой рейс или возврат.','','Requests appropriate solution.'),
    ('experience-detail','I’ve been to Spain. I went there last year.','Identifies Spain and specific past time.','Расскажи о вымышленном опыте и когда это было.','','Communicates experience and a definite past detail.'),
    ('compare-enough','The train is cheaper, but the flight is faster. The train is comfortable enough.','Identifies cost, speed and sufficient comfort.','Сравни поезд и самолёт и выбери один, объясни почему.','','Compares and justifies a choice.'),
    ('social-decline','I’d love to join you, but I’m busy on Sunday. Could we meet on Monday?','Identifies wish to join, Sunday unavailable and Monday alternative.','Вежливо откажись от встречи и предложи другой день.','','Declines politely and proposes alternative.'),
    ('health-duration','I’ve had a sore throat since Tuesday. I feel tired.','Identifies symptom, onset and tiredness.','Опиши вымышленный симптом и его длительность.','','Communicates a fictional symptom and duration.'),
    ('work-update','I’ve finished the report, but I haven’t sent it yet. The deadline is Friday.','Identifies completed report, not sent and Friday deadline.','Дай краткий вымышленный отчёт о ходе работы.','','Communicates completed and outstanding work.'),
    ('decision-if','If the bus is late, we’ll take a train instead.','Identifies condition and alternative.','Предложи запасной план на случай дождя.','','Communicates condition and alternative.'),
    ('advice-reason','I suggest taking the bus because it’s cheaper.','Identifies advice and reason.','Дай совет о поездке и объясни причину.','','Gives practical travel advice with reason.'),
    ('opinion-disagree','Although the flight is faster, I prefer the train.','Identifies contrast and preference.','Вежливо не согласись с предложением и объясни предпочтение.','','Expresses polite disagreement and reason.'),
    ('independent-change','I wanna go home, but the train has been cancelled. There’s a bus at nine.','Identifies desire to go home, cancelled train and bus at nine.','Предложи решение при отмене поезда и уточни время.','','Proposes solution and asks time; standard speech fully accepted.'),
)
A2_PLAN=tuple((PREFIX+name,kind,scene,audio,rubric)
              for name,heard,lr,scene,spoken,sr in A2_ROWS
              for kind,scene,audio,rubric in (
                  ('listening','Listen and tell me what you understood. Можно по-русски.',heard,lr),
                  ('speaking',scene,spoken,sr)))
A2_ANCHORS=tuple(PREFIX+n for n in ('story-sequence','travel-delay','experience-detail','work-update','independent-change'))
B1_ROWS=(
    ('narrative-detail','I was travelling to a meeting when I realized I had left my report at home. I called my colleague, who sent me a copy. I arrived late, but we were able to finish the discussion.','Identifies prior forgotten report, colleague help and outcome.','Tell a story about a plan that changed unexpectedly. Explain what happened before the main event and the result.','','Narrates background, sequence and outcome coherently.'),
    ('work-deadline','We have been working on the report for three days. The figures will be ready on Thursday, so we can send a draft tomorrow but not the final version until Friday.','Identifies work duration, figures Thursday, draft tomorrow and final Friday.','You need more time to finish a report. Explain why and negotiate a new deadline.','','Communicates constraint and concrete proposal politely.'),
    ('interview-achievement','I helped a new colleague who was having trouble with a task. I showed her an example and asked her to explain the process back to me. After that, she could finish it on her own.','Identifies problem, actions and outcome.','Describe a fictional achievement or a problem you solved. Explain your action and the result.','','Gives a concrete situation, action and result.'),
    ('relationships-report','My friend said she had been waiting outside another café. I told her I had misunderstood the message. We agreed to check the address next time.','Identifies misunderstanding, reported statements and agreement.','Describe a fictional misunderstanding from both perspectives and suggest a way to resolve it.','','Explains both perspectives and proposes constructive resolution.'),
    ('news-source','A fictional town opened a new library on Monday. According to the organizer, the building will be open every day. A visitor said the rooms were too small, but the report did not include other opinions.','Distinguishes event, organizer statement, visitor opinion and limitation.','Give a short fictional report: a concert was cancelled, the organizer has not explained why, and a visitor thinks it was the weather. Preserve uncertainty.','','Separates known event from unconfirmed explanation.'),
    ('technology-troubleshoot','The computer cannot find the network, although the phone can connect. First check the computer settings, then restart it. If the problem continues, ask for help; the cause is not yet clear.','Identifies issue, contrast, ordered checks and uncertainty.','Explain a safe way to investigate a fictional app that will not open. Ask a clarifying question.','','Asks relevant question, proposes simple checks and avoids unsupported diagnosis.'),
    ('culture-recommend','The film has a moving story about two friends, but the plot develops slowly. I would recommend it to someone who enjoys realistic characters rather than fast-paced action.','Identifies strength, pace drawback and intended audience.','Recommend a fictional or familiar film to someone who likes realistic stories. Mention one possible drawback.','','Tailors recommendation and explains caveat.'),
    ('education-teach','A backup is a copy you can use when the original file is lost. Think of a spare key. First choose important files, then copy them to another device and check that the copy opens.','Explains purpose, analogy and verification.','Explain a familiar skill to a beginner with a concrete example and ask a question to check understanding.','','Explains with example and meaningful understanding check.'),
    ('problems-compromise','The team needs a report today, but the figures will not be ready until tomorrow. They agree to send a draft today and the checked report tomorrow afternoon. One colleague will send each version.','Identifies conflict, agreed compromise, timing and responsibility.','Your colleague needs a result sooner than you can finish it. Suggest a compromise and confirm the agreement.','','Acknowledges both needs, proposes workable solution and seeks confirmation.'),
    ('hypothetical-choice','If I could choose where to study, I would pick a quiet town. It would be easier to concentrate, although I might miss the activities in a larger city.','Identifies hypothetical choice, benefit and drawback.','If you could change one part of your work or study routine, what would you change and why?','','Explains hypothetical choice and reason.'),
    ('argument-response','A colleague thinks the cheapest ticket is always the best option. I see the point, but I think the departure time and comfort matter too. It depends on how much time the traveller has.','Identifies original claim, objection and qualification.','Respond to the claim that learning alone is always better than learning with a partner. Acknowledge a reasonable point and explain your position.','','Addresses objection directly, provides reason and qualifies claim.'),
    ('unscripted-link','I have been practising English with short conversations. That reminds me of a film I watched last week without subtitles. I understood the main story, but missed some details. I plan to try shorter scenes next time.','Tracks practice, related film experience, difficulty and adjusted plan.','Connect a recent or fictional experience to a related learning or work topic. Explain the connection and ask a relevant question.','','Links familiar topics coherently and asks a relevant question.'),
)
B1_PLAN=tuple((PREFIX+name,kind,scene,audio,rubric)
              for name,heard,lr,scene,spoken,sr in B1_ROWS
              for kind,scene,audio,rubric in (
                  ('listening','Listen and summarize the main idea and important details in your own words.',heard,lr),
                  ('speaking',scene,spoken,sr)))
B1_ANCHORS=tuple(PREFIX+n for n in ('narrative-detail','work-deadline','interview-achievement','argument-response','unscripted-link'))
B2_ROWS=(
    ("discussion-counterargument", "A team prefers online meetings to save travel time, but new colleagues ask for some face-to-face support. The lead proposes online routine updates and occasional workshops instead of insisting on a single format.", "Identifies original goal, objection and qualified revision.", "Defend a view about meeting formats, respond to a reasonable objection and revise your position.", "", "Gives reason, responds to objection and qualifies position."),
    ("professional-risk", "A prototype is due Friday. Testing depends on receiving data Wednesday. If the data is late, the team can demonstrate the main workflow with fictional data, but full testing will remain pending.", "Identifies dependency, forecast, fallback and testing limitation.", "Give a project status update with a conditional forecast, risk and fallback.", "", "Communicates facts, assumptions, risk and mitigation."),
    ("negotiation-confirm", "The client agrees to a draft on Wednesday, with the full report on Friday subject to approval of the figures. An optional appendix has not been agreed. If approval is late, both sides will discuss a new deadline.", "Identifies terms, condition, outstanding item and contingency.", "Confirm a fictional conditional agreement and distinguish an unresolved item from a commitment.", "", "Confirms concrete terms, condition and open issue."),
    ("presentation-qa", "A speaker describes a fictional study method used by a small group. When asked whether everyone would benefit, she explains that the results are limited and suggests comparing groups with similar starting abilities.", "Identifies question, limited evidence and proposed comparison.", "Answer an audience question about whether a fictional method works for everyone, without inventing evidence.", "", "Answers directly, qualifies and identifies further evidence."),
    ("society-solutions", "A town proposes later library hours for a month at one branch. It will record attendance and ask staff about workload. Expansion depends on actual demand and staffing, not only positive comments.", "Identifies trial, measures and expansion condition.", "Propose a limited fictional community service trial and explain how you would evaluate it.", "", "Gives benefit, constraint and evaluation criteria."),
    ("science-evidence", "Two fictional groups used different apps. The first group scored higher but also had more prior experience and practice time. The comparison cannot establish that the app itself caused the difference.", "Identifies association, confounds and limit on causal inference.", "Explain why an observed difference in learning results may not establish causation; suggest a fairer comparison.", "", "Distinguishes association and causation and proposes controls."),
    ("analysis-sources", "Two websites report an estimated delay of fifty minutes. Both cite one railway announcement. A passenger describes a longer total journey, but neither account provides independent records of the actual delay.", "Identifies shared source, estimate and difference in measurements.", "Explain how to compare two fictional accounts that cite the same source and differ in what they measure.", "", "Distinguishes corroboration, measurement and uncertainty."),
    ("culture-register", "A teammate asks a close colleague to send a draft over before lunch. In a message to a new client, she uses a more explicit, polite request with the same deadline. The intended action is unchanged.", "Identifies register variation and unchanged purpose.", "Request a deadline change from a familiar teammate and an unfamiliar external contact. Explain the difference.", "", "Adapts register appropriately and preserves intent."),
    ("conflict-deescalate", "Two colleagues argue about an unrealistic deadline. One acknowledges the other's concern, asks which dependency is blocking the work, and proposes reducing scope. The team agrees to check the change with the client.", "Identifies acknowledgement, clarification, proposed change and pending check.", "Respond constructively to a colleague who rejects your proposal and agree a next step.", "", "Acknowledges concern and proposes actionable clarification or compromise."),
    ("ambiguity-repair", "A colleague says 'Friday, then?' after discussing delivery and review dates. Another checks which event is meant. The review is confirmed for Friday, while the delivery date remains open.", "Identifies ambiguity, confirmed review and unresolved delivery.", "Clarify an ambiguous reference to a date or document, then confirm what has been agreed.", "", "Asks precise clarification and separates open from agreed items."),
    ("fast-speech-idioms", "I dunno if the data will arrive today. Let's make sure we're on the same page before we call it a day. I'll send the draft tomorrow, but give me a heads-up if the figures are late.", "Identifies uncertainty, shared understanding, end of work, draft date and warning request.", "Restate the agreement in neutral English and say what should happen if the figures are late.", "", "Communicates agreement and conditional notification; idioms optional."),
    ("extended-integrate", "Three colleagues discuss a library trial. One wants longer opening hours, another raises staffing concerns, and the third asks how demand will be measured. They agree to a limited trial but leave staffing unresolved.", "Attributes positions, trial and open staffing issue.", "Integrate several familiar viewpoints, propose a solution and recap the remaining condition.", "", "Synthesizes relevant viewpoints, solution and unresolved issue."),
)
B2_PLAN=tuple((PREFIX+name,kind,scene,audio,rubric)
              for name,heard,lr,scene,spoken,sr in B2_ROWS
              for kind,scene,audio,rubric in (
                  ('listening','Listen and explain the main point, relevant details and qualifications.',heard,lr),
                  ('speaking',scene,spoken,sr)))
B2_ANCHORS=tuple(PREFIX+n for n in ('discussion-counterargument','professional-risk','negotiation-confirm','ambiguity-repair','extended-integrate'))
C1_ROWS=(
    ("precision-stance", "A fictional trial recorded fewer support requests after a simpler interface was introduced, but the customer base also changed. The evidence is consistent with a beneficial effect; it does not establish the size or cause of that effect.", "Separates observation, interpretation and causal uncertainty.", "Reformulate an overconfident claim about the interface and explain what the evidence actually supports.", "", "Expresses precise confidence and missing evidence."),
    ("register-audience", "A project lead asks a close teammate to send figures over by noon, then sends a more explicit request to an external contact. Both messages preserve the deadline; the second assumes less shared context.", "Identifies register variation and unchanged request.", "Ask for the same document by noon from a friend, a colleague and an external contact. Explain your choices.", "", "Adapts tone and preserves intent."),
    ("argument-refute", "A manager argues that one unsuccessful online meeting proves all important meetings should be in person. The objection accepts the failure but challenges the inference, since preparation may have contributed. A narrower conclusion would specify the types of meetings and conditions involved.", "Identifies accepted premise, flawed inference and alternative.", "Respond to the claim that one failed learning activity proves the entire method is useless. State a narrower defensible conclusion.", "", "Addresses inference, alternative and scope."),
    ("speaking-challenge", "After a presentation about a small fictional study, a listener asks why the method caused improvement. The speaker clarifies that the comparison did not isolate causation and distinguishes the observed difference from a causal explanation.", "Identifies false premise and corrected claim.", "Answer an audience question that assumes your fictional trial proves a causal effect. Clarify the premise and state what would support a stronger conclusion.", "", "Addresses unsupported assumption and answers precisely."),
    ("negotiation-safeguard", "A client needs preliminary findings Tuesday, while verification takes until Friday. They propose an early summary labeled preliminary, subject to review before external circulation. The verified report depends on data arriving Thursday. The appendix is still undecided.", "Identifies interests, staged terms, safeguard, condition and open item.", "Negotiate a preliminary summary and verified report, specifying dates, a safeguard, a condition and an unresolved item.", "", "Reconciles interests and distinguishes provisional and accepted terms."),
    ("academic-synthesis", "One fictional report records higher attendance among daily learners; another records strong performance on a longer listening task among weekly learners. These are distinct outcomes. Neither report alone resolves which schedule better develops the intended skill.", "Synthesizes differences and limits conclusion.", "Synthesize two hypothetical findings about attendance and complex listening. Propose a comparison that aligns the measure with the learning goal.", "", "Integrates sources and qualifies inference."),
    ("humour-irony", "After a third travel delay, a friend says 'Well, that went exactly to plan.' The events contradict the literal statement. The listener laughs and suggests finding a café, but the remark could be playful or frustrated depending on delivery and relationship.", "Explains ironic contrast and limits attitude inference.", "Someone says 'That was effortless' after a difficult task. Explain possible irony and respond in a contextually sensitive way.", "", "Recognizes contrast and avoids unwarranted certainty about attitude."),
    ("cultural-connotation", "A reviewer calls a fictional team a Cinderella story because it unexpectedly succeeded after low expectations. Another describes its members as persistent rather than stubborn, emphasizing a favorable evaluation rather than merely continuing despite resistance.", "Identifies cultural reference and evaluative connotation.", "Explain the Cinderella reference and distinguish persistent from stubborn to a listener unfamiliar with both.", "", "Explains reference and connotation without cultural stereotyping."),
    ("regional-repair", "A colleague says the office is on the first floor. A visitor asks whether this is at entrance level or one level above it, because conventions differ. The colleague confirms that the office is one level above the entrance.", "Identifies variation, ambiguity and clarified location.", "Someone says a meeting is at half seven and an office is on the first floor. Confirm the time and physical location without criticizing their English.", "", "Clarifies both referents respectfully."),
    ("complex-listening-synthesis", "A project lead says the full report is due Wednesday—or rather, only the preliminary summary is due Wednesday. Another colleague raises verification concerns. They agree to label the summary clearly, and Friday remains conditional on approval. The optional appendix is still unresolved.", "Tracks self-repair, concerns, terms, condition and open item.", "Summarize a discussion where an earlier deadline was corrected, distinguishing current terms from the superseded plan and open items.", "", "Preserves corrections and accurately synthesizes status."),
    ("improvise-reframe", "A presenter proposes online lessons to make scheduling flexible. A listener asks about people without a quiet study space. The presenter recognizes a different access barrier and suggests an in-person option without claiming that every learner needs it.", "Identifies changed concern and revised qualified proposal.", "Your proposal is a smaller release to save time. Respond when someone asks whether the remaining feature is useful on its own. Reframe and revise the proposal.", "", "Responds to new constraint and qualifies decision."),
    ("capstone-dialogue", "A fictional learning trial is planned for four weeks, but equipment will be unavailable in the first week. The team proposes postponing the start while preserving equal practice time. Attendance and oral performance will be measured separately; equipment and room approval remain outstanding.", "Synthesizes changed constraint, revised plan, measures and unresolved approval.", "Recommend a fictional trial, respond to an objection about unavailable equipment and recap the revised proposal, safeguards and open conditions.", "", "Integrates evidence, revises plan and summarizes conditional terms."),
)
C1_PLAN=tuple((PREFIX+name,kind,scene,audio,rubric)
              for name,heard,lr,scene,spoken,sr in C1_ROWS
              for kind,scene,audio,rubric in (
                  ('listening','Listen and synthesize the meaning, relevant details and qualifications.',heard,lr),
                  ('speaking',scene,spoken,sr)))
C1_ANCHORS=tuple(PREFIX+n for n in ('precision-stance','argument-refute','academic-synthesis','complex-listening-synthesis','capstone-dialogue'))
PLANS={'A0':A0_PLAN,'A1':A1_PLAN,'A2':A2_PLAN,'B1':B1_PLAN,'B2':B2_PLAN,'C1':C1_PLAN}
ANCHORS={'A0':A0_ANCHORS,'A1':A1_ANCHORS,'A2':A2_ANCHORS,'B1':B1_ANCHORS,'B2':B2_ANCHORS,'C1':C1_ANCHORS}

def context(level,goal,kind):
    return f'{goal}:checkpoint:{level.lower()}:{kind}'
