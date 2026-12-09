"""UI-independent input gate; serialize commands on the tutor worker."""
from dataclasses import dataclass

@dataclass
class SessionControls:
    input_mode: str = 'auto'
    paused: bool = False
    draft: str | None = None

    def __post_init__(self):
        self.set_input_mode(self.input_mode)

    def set_input_mode(self, mode):
        if mode not in ('auto','confirm'):
            raise ValueError('Invalid input mode')
        if self.draft is not None and mode != self.input_mode:
            raise ValueError('Send or discard draft before switching input mode')
        self.input_mode = mode

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def receive(self, transcript):
        if self.paused:
            raise ValueError('Session paused')
        if self.draft is not None:
            raise ValueError('A draft is already pending')
        transcript = transcript.strip()
        if not transcript:
            return None
        if self.input_mode == 'auto':
            return transcript
        self.draft = transcript
        return None

    def discard(self):
        self.draft = None

    def send(self):
        if self.paused or self.draft is None:
            raise ValueError('Cannot send: paused or no draft')
        text, self.draft = self.draft, None
        return text
