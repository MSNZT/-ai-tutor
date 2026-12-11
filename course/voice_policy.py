"""Draft voice runtime policies, independent of provider, device and scoring.

Capture requirements reflect explicit minimum speaking durations in authored
practice prompts. They are runtime constraints, not CEFR competence criteria.
"""
LEVEL_POLICIES={
    "A0":{"turn_budget":6,"speed":.95,
          "role":"Короткие понятные реплики, одна простая мысль или вопрос. Знакомые слова, никаких сложных объяснений в роли.",
          "feedback":"По-русски, простыми словами; не требуй полного предложения, если естественная короткая реплика решает задачу."},
    "A1":{"turn_budget":6,"speed":.95,
          "role":"Короткие повседневные реплики и естественные уточнения; используй простые времена и обычные сочетания. Не превращай разговор в опрос.",
          "feedback":"Объясняй простые грамматические ошибки и уместность ответа по-русски, не исправляй допустимые сокращения."},
    "A2":{"turn_budget":8,"speed":.98,
          "role":"Обычные бытовые ситуации, связные фразы и небольшие изменения условий. Дай возможность уточнить, договориться и решить проблему.",
          "feedback":"Выделяй наиболее полезную ошибку, связность или точность смысла; не требуй буквального повторения образца."},
    "B1":{"turn_budget":8,"speed":1.,
          "role":"Естественный многоходовый разговор: причины, примеры, уточнения и новые условия по сценарию. Реагируй на фактическую позицию ученика.",
          "feedback":"Учитывай смысл, развитие мысли и уместность; объясняй значимый выбор времени, связок или коллокаций, а не каждую мелочь."},
    "B2":{"turn_budget":10,"speed":1.,
          "role":"Содержательная дискуссия или переговоры. Давай уместные возражения и ограничения, проси обоснование, реагируй на предложенные компромиссы.",
          "feedback":"Оцени соответствие задаче, аргументы, точность выражения и регистр. Принимай разные обоснованные позиции и языковые варианты."},
    "C1":{"turn_budget":12,"speed":1.,
          "role":"Естественное сложное взаимодействие: нюансы, неоднозначность, уточнение предпосылок, неожиданные вопросы и разные позиции в рамках роли. Не упрощай аргумент до уровня A0.",
          "feedback":"Обращай внимание на точность, оговорки, когезию, прагматику и аргументацию. Не подменяй качество количеством сложных слов; сохраняй разные допустимые формулировки."}
}

# Explicit timed learner speaking tasks, not merely times mentioned in a scenario.
MIN_CONTINUOUS_SECONDS={
    "task.en.a1.speaking.01.o01.case.3":40,
    "task.en.a2.speaking.01.o02.case.3":45,
    "task.en.b1.speaking.02.o01.case.1":60,
    "task.en.b1.speaking.02.o01.case.3":60,
    "task.en.c1.speaking.02.o01.case.1":120,
    "task.en.c1.speaking.02.o01.case.3":120,
}
# Minimum learner contributions for explicit multi-turn requirements. A short
# role acknowledgement is not itself a learner contribution or mastery.
MIN_LEARNER_TURNS={
    "task.en.b1.speaking.01.o01.case.3":4,
    "task.en.b2.speaking.01.o01.case.3":3,
    "task.en.c1.speaking.01.o01.case.3":3,
    "task.en.c1.speaking.02.o02.case.3":3,
    "task.en.c1.speaking.02.o03.case.3":4,
}

def policy(level):
    if level not in LEVEL_POLICIES:
        raise ValueError("Unknown voice level")
    return LEVEL_POLICIES[level]
