
import sqlite3
from pathlib import Path
from .migrations import migrate


class TutorConnection(sqlite3.Connection):
    """Connection-local derived caches; released when the profile/connection closes."""


class Storage:
    def __init__(self, path="data/tutor.db"):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        self.conn = sqlite3.connect(path, factory=TutorConnection)
        self.conn.row_factory = sqlite3.Row

        self.conn.execute("pragma foreign_keys = on")

        migrate(self.conn)

    def get_or_create_profile(self, name, language=None, level=None, voice=None):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Profile name cannot be empty")
        name = name.strip()
        row = self.conn.execute("select * from profiles where name=?", (name,)).fetchone()
        if row is not None:
            if language is not None and row["target_language"] != language:
                raise ValueError("Profile language cannot be changed; create another profile")
            with self.conn:
                self.conn.execute("update profiles set level=coalesce(?,level), voice=coalesce(?,voice) where id=?", (level, voice, row["id"]))
        else:
            with self.conn:
                self.conn.execute("insert into profiles(name,target_language,level,voice) values(?,?,?,?)", (name,language or 'en',level or 'A0',voice or 'daniel'))
        return self.conn.execute("select * from profiles where name=?", (name,)).fetchone()

    def list_profiles(self):
        return self.conn.execute("""
            select *
            from profiles
            order by name
        """).fetchall()

    def create_conversation(self, profile_id, mode="study"):
        with self.conn:
            cursor = self.conn.execute("""
                insert into conversations (profile_id, mode)
                values (?, ?)
            """, (profile_id, mode))

        return cursor.lastrowid

    def get_latest_conversation(self, profile_id, mode="study"):
        row = self.conn.execute("""
            select id
            from conversations
            where profile_id = ? and mode = ?
            order by id desc
            limit 1
        """, (profile_id, mode)).fetchone()

        if row is None:
            return self.create_conversation(profile_id, mode)

        return row["id"]

    def save_turn(self, conversation_id, user_text, assistant_text, source="text", audio_status="pending"):
        with self.conn:
            cursor = self.conn.execute("insert into turns(conversation_id,user_text,assistant_text,source,audio_status) values(?,?,?,?,?)", (conversation_id,user_text,assistant_text,source,audio_status))
            return cursor.lastrowid

    def save_initiative(self, conversation_id, initiative_key, assistant_text, prepare_locked=None):
        """An assistant-only event, not a fictional student utterance. Commit exposure with it."""
        with self.conn:
            self.conn.execute('begin immediate')
            if self.conn.execute('select 1 from turns where conversation_id=? and initiative_key=?',
                                 (conversation_id,initiative_key)).fetchone():
                return None
            turn=self.conn.execute("insert into turns(conversation_id,user_text,assistant_text,source,audio_status,initiative_key) values(?,'',?,'unknown','skipped',?)",
                                  (conversation_id,assistant_text,initiative_key)).lastrowid
            if prepare_locked:prepare_locked()
            return turn

    def save_voice_exchange(self, conversation_id, key, answer, feedback, source='speech'):
        """Store the genuine learner reply for display, not personal memory extraction.

        The exercise table remains the authoritative source of scores. This uses
        the existing initiative key to exclude practice transcripts from memory.
        """
        if not key.startswith(('voice:feedback:', 'voice:echo-done:', 'voice:clarify:')) or source not in ('speech','text'):
            raise ValueError('Invalid voice exercise event')
        with self.conn:
            self.conn.execute('begin immediate')
            if self.conn.execute('select 1 from turns where conversation_id=? and initiative_key=?',
                                 (conversation_id,key)).fetchone():
                return None
            return self.conn.execute("insert into turns(conversation_id,user_text,assistant_text,source,audio_status,initiative_key) values(?,?,?,?,'pending',?)",
                                     (conversation_id,answer,feedback,source,key)).lastrowid

    def audio_status(self, turn_id, status):
        with self.conn:
            self.conn.execute("update turns set audio_status=? where id=?", (status,turn_id))

    def load_history(self, conversation_id, limit=12, *, for_model=False):
        rows = self.conn.execute("""
            select user_text, assistant_text, source, initiative_key, practice_session_id
            from turns
            where conversation_id = ?
            order by id desc
            limit ?
        """, (
            conversation_id,
            limit,
        )).fetchall()

        messages = []

        for row in reversed(rows):
            if for_model and (row['practice_session_id'] is not None or
                    (row['initiative_key'] or '').startswith(('voice:feedback:', 'voice:echo-done:', 'voice:clarify:'))):
                # Voice exercise transcripts are not conversational/personal facts.
                continue
            if row['practice_session_id'] is not None and not row['user_text']:
                messages.append({'role':'assistant','content':row['assistant_text']})
                continue
            if (row['initiative_key'] or '').startswith(('voice:feedback:', 'voice:echo-done:', 'voice:clarify:')) and row['user_text']:
                messages.append({'role':'user','content':f"[Input mode: {row['source']}]\n{row['user_text']}"})
                messages.append({'role':'assistant','content':row['assistant_text']})
                continue
            if row['initiative_key'] is not None:
                # Gemma and context fitting require alternating role pairs. Only
                # the model representation contains this explicit event marker.
                if for_model:
                    messages.append({'role':'user','content':'[Tutor event: the tutor initiated a message; no student statement.]'})
                messages.append({'role':'assistant','content':row['assistant_text']})
                continue
            messages.extend([
                {
                    "role": "user",
                    "content": f"[Input mode: {row['source']}]\n{row['user_text']}",
                },
                {
                    "role": "assistant",
                    "content": row["assistant_text"],
                },
            ])

        return messages

    def count_turns(self, conversation_id):
        row = self.conn.execute("""
            select count(*) as count
            from turns
            where conversation_id = ?
        """, (conversation_id,)).fetchone()

        return row["count"]

    def close(self):
        self.conn.review_cache = None
        self.conn.close()
