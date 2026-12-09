"""Additive migration; retain existing IDs, tables and cursors."""
SCHEMA = """
create table if not exists profiles (
    id integer primary key,
    name text not null unique,
    created_at text not null default current_timestamp
);

create table if not exists conversations (
    id integer primary key,
    profile_id integer not null
        references profiles(id) on delete cascade,
    created_at text not null default current_timestamp
);

create table if not exists turns (
    id integer primary key,
    conversation_id integer not null
        references conversations(id) on delete cascade,
    user_text text not null,
    assistant_text text not null,
    created_at text not null default current_timestamp
);

create index if not exists idx_conversations_profile
    on conversations(profile_id, id);

create index if not exists idx_turns_conversation
    on turns(conversation_id, id);


create table if not exists profile_facts (
    profile_id integer not null
        references profiles(id) on delete cascade,

    key text not null,
    value text not null,
    source_turn_id integer not null,

    updated_at text not null
        default current_timestamp,

    primary key (profile_id, key)
);

create table if not exists memory_cursor (
    profile_id integer primary key
        references profiles(id) on delete cascade,

    last_turn_id integer not null default 0
);


create table if not exists learning_events (
    id integer primary key,

    profile_id integer not null
        references profiles(id) on delete cascade,

    source_turn_id integer not null
        references turns(id) on delete cascade,

    kind text not null
        check (kind in ('error', 'word')),

    original text not null,
    correction text not null,
    topic text not null,

    created_at text not null
        default current_timestamp,

    unique (
        profile_id,
        source_turn_id,
        kind,
        original
    )
);

create table if not exists learning_cursor (
    profile_id integer primary key
        references profiles(id) on delete cascade,

    last_turn_id integer not null default 0
);

create index if not exists idx_learning_events
    on learning_events(profile_id, kind, id);
"""

PERSONAL_VOCABULARY_SCHEMA = """
create table if not exists personal_vocabulary (
    id integer primary key autoincrement,
    profile_id integer not null references profiles(id) on delete cascade,
    text text not null check(length(trim(text)) > 0),
    lookup_key text not null,
    pos text not null default '',
    sense text not null default '',
    sense_key text not null default '',
    kind text not null check(kind in ('word','multiword','collocation','phrasal_verb','idiom','expression','pattern','sentence','slang','personal_mistake')),
    level text check(level in ('A0','A1','A2','B1','B2','C1','C2')),
    translation text not null default '',
    example text not null default '',
    register text not null default '',
    region text not null default '',
    notes text not null default '',
    lexicon_id text,
    source_payload text not null default '{}',
    archived integer not null default 0 check(archived in (0,1)),
    created_at text not null default current_timestamp,
    updated_at text not null default current_timestamp,
    unique(profile_id,lookup_key,pos,sense_key)
);
create index if not exists idx_personal_vocab_profile on personal_vocabulary(profile_id,archived,id);
create table if not exists vocabulary_observations (
    id integer primary key autoincrement,
    vocabulary_id integer not null references personal_vocabulary(id) on delete cascade,
    skill text not null check(skill in ('recognition','production')),
    result text not null check(result in ('incorrect','partial','correct')),
    evidence text not null check(length(trim(evidence)) > 0),
    event_key text unique,
    created_at text not null default current_timestamp
);
create index if not exists idx_vocab_observation on vocabulary_observations(vocabulary_id,skill,id desc);
"""


LESSON_SCHEMA = """
create table if not exists lesson_progress (
    profile_id integer not null references profiles(id) on delete cascade,
    block_id text not null,
    phase text not null check(phase in ('intro','practice','check','completed')),
    evidence text not null default '',
    updated_at text not null default current_timestamp,
    primary key(profile_id,block_id)
);
"""


EXERCISE_SCHEMA = """
create table if not exists exercises (
    id integer primary key autoincrement,
    profile_id integer not null references profiles(id) on delete cascade,
    block_id text not null,
    phase text not null check(phase in ('practice','check')),
    payload text not null,
    state text not null default 'pending' check(state in ('pending','answered','cancelled')),
    hint_used integer not null default 0 check(hint_used in (0,1)),
    answer text,
    grade text,
    created_at text not null default current_timestamp,
    answered_at text,
    check((state='answered' and answer is not null and grade is not null and answered_at is not null)
       or (state in ('pending','cancelled') and answer is null and grade is null and answered_at is null))
);
create unique index if not exists idx_exercise_pending on exercises(profile_id) where state='pending';
create index if not exists idx_exercise_history on exercises(profile_id,block_id,phase,id);
"""


PRACTICE_SCHEMA = """
create table if not exists conversation_practice (
    id integer primary key,
    conversation_id integer not null references conversations(id) on delete cascade,
    scenario_id text not null,
    bank_version integer not null,
    step integer not null default 0 check(step>=0),
    attempts integer not null default 0 check(attempts>=0),
    assisted integer not null default 0 check(assisted in (0,1)),
    results text not null default '[]',
    state text not null default 'active' check(state in ('active','completed','stopped')),
    created_at text not null default current_timestamp
);
create unique index if not exists idx_conversation_practice_active
    on conversation_practice(conversation_id) where state='active';
"""


DAILY_SCHEMA = """
create table if not exists daily_sessions (
    profile_id integer not null references profiles(id) on delete cascade,
    day text not null,
    review_queue text not null,
    block_id text,
    announced integer not null default 0 check(announced in (0,1)),
    reviews_closed integer not null default 0 check(reviews_closed in (0,1)),
    dialogue_id integer references conversation_practice(id) on delete set null,
    finished integer not null default 0 check(finished in (0,1)),
    primary key(profile_id,day)
);
"""


def migrate(conn):
    version = conn.execute("pragma user_version").fetchone()[0]
    if version > 10:
        raise ValueError(f"Database schema {version} is newer than this application")
    with conn:
        conn.execute("begin immediate")
        for statement in (SCHEMA + PERSONAL_VOCABULARY_SCHEMA + LESSON_SCHEMA + EXERCISE_SCHEMA + PRACTICE_SCHEMA + DAILY_SCHEMA).split(";"):
            if statement.strip():
                conn.execute(statement)
        for table, additions in {
            "profiles": {"target_language": "text not null default 'en' check(target_language in ('en','es'))", "level": "text not null default 'A0' check(level in ('A0','A1','A2','B1','B2','C1','C2'))", "voice": "text not null default 'daniel'"},
            "conversations": {"mode": "text not null default 'study' check(mode in ('study','free'))"},
            "turns": {"practice_session_id": "integer references conversation_practice(id) on delete cascade", "initiative_key": "text", "source": "text not null default 'unknown' check(source in ('unknown','text','speech'))", "audio_status": "text not null default 'unknown' check(audio_status in ('unknown','pending','complete','generated','failed','skipped'))"},
        }.items():
            existing = {row[1] for row in conn.execute(f"pragma table_info({table})")}
            for name, spec in additions.items():
                if name not in existing:
                    conn.execute(f"alter table {table} add column {name} {spec}")
        # Preserve old records, but block new cross-profile or missing references.
        for table in ("profile_facts", "learning_events"):
            for event in ("insert", "update"):
                conn.execute(f"""create trigger if not exists validate_{table}_{event}
                before {event} on {table}
                when not exists(select 1 from turns t join conversations c on c.id=t.conversation_id
                    where t.id=new.source_turn_id and c.profile_id=new.profile_id)
                begin select raise(abort, 'Invalid memory source'); end""")
        conn.execute("""create trigger if not exists delete_source_facts after delete on turns
        begin delete from profile_facts where source_turn_id=old.id; end""")
        conn.execute("""create trigger if not exists prevent_turn_reparenting
        before update of conversation_id on turns when new.conversation_id<>old.conversation_id
        begin select raise(abort, 'Cannot reparent a turn'); end""")
        conn.execute("""create trigger if not exists prevent_conversation_reparenting
        before update of profile_id on conversations when new.profile_id<>old.profile_id
        begin select raise(abort, 'Cannot reparent a conversation'); end""")
        for table in ("profile_facts", "learning_events"):
            for event in ("insert", "update"):
                conn.execute(f"""create trigger if not exists study_only_{table}_{event}
                before {event} on {table}
                when exists(select 1 from turns t join conversations c on c.id=t.conversation_id
                    where t.id=new.source_turn_id and c.mode='free')
                begin select raise(abort, 'Free conversation is isolated'); end""")
        conn.execute("""create trigger if not exists immutable_conversation_mode
        before update of mode on conversations when new.mode<>old.mode
        begin select raise(abort, 'Cannot change conversation mode'); end""")
        conn.execute("create unique index if not exists idx_turn_initiative on turns(conversation_id,initiative_key) where initiative_key is not null")
        conn.execute("""create trigger if not exists validate_practice_turn before insert on turns
        when new.practice_session_id is not null and not exists(select 1 from conversation_practice p
            where p.id=new.practice_session_id and p.conversation_id=new.conversation_id)
        begin select raise(abort, 'Invalid practice source'); end""")
        for table in ("profile_facts", "learning_events"):
            for event in ("insert", "update"):
                conn.execute(f"""create trigger if not exists no_roleplay_{table}_{event}
                    before {event} on {table}
                    when exists(select 1 from turns where id=new.source_turn_id and practice_session_id is not null)
                    begin select raise(abort, 'Roleplay is not personal memory'); end""")
        # Derived, disposable revision counters. The immutable observation log
        # remains the source of truth. Rollback also rolls back the revisions.
        conn.execute("""create table if not exists review_revisions (
            vocabulary_id integer primary key references personal_vocabulary(id) on delete cascade,
            revision integer not null)""")
        for event, refs in (("insert", ("new",)), ("delete", ("old",)), ("update", ("old", "new"))):
            commands = " ".join(f"""insert into review_revisions(vocabulary_id,revision)
                select {ref}.vocabulary_id,1 where exists(select 1 from personal_vocabulary where id={ref}.vocabulary_id)
                on conflict(vocabulary_id) do update set revision=revision+1;""" for ref in refs)
            conn.execute(f"""create trigger if not exists review_revision_{event}
                after {event} on vocabulary_observations begin {commands} end""")
        conn.execute("""create index if not exists idx_daily_review_day on exercises
            (profile_id, json_extract(payload,'$.daily_day'), id)
            where block_id='review.vocabulary' and json_valid(payload)""")
        conn.execute("""create table if not exists lexical_material_cache (
            entry_id text not null, signature text not null,
            status text not null check(status in ('accepted','rejected')),
            payload text not null, primary key(entry_id,signature))""")
        conn.execute("""create table if not exists lexical_corpus_attempts (
            profile_id integer not null references profiles(id) on delete cascade,
            day text not null, primary key(profile_id,day))""")
        conn.execute("pragma user_version=10")
