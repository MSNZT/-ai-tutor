"""Local Supertonic 3 backend. Import and load only in a voice session."""
SUPERTONIC_VOICES = tuple(f'{prefix}{i}' for prefix in ('M','F') for i in range(1,6))
DEFAULT_SUPERTONIC_VOICE = 'M1'


class SupertonicTTS:
    def __init__(self, voice=DEFAULT_SUPERTONIC_VOICE, *, engine_factory=None, trim=True, stress=True, stress_factory=None):
        if voice not in SUPERTONIC_VOICES:
            raise ValueError('Unknown Supertonic voice')
        if engine_factory is None:
            try:
                from supertonic import TTS
            except ImportError as exc:
                raise RuntimeError('Установи Supertonic в .venv: uv pip install --python .venv/bin/python supertonic') from exc
            engine_factory = TTS
        self.engine = engine_factory(model='supertonic-3')
        self.trim = trim
        self.last_trim = {}
        from .russian_stress import RussianStress
        self.stress = RussianStress(enabled=stress,factory=stress_factory)
        self.last_stress = {}
        self.voice = None
        self.speed = 1.
        self.set_voice(voice)

    def set_voice(self, voice):
        if voice not in SUPERTONIC_VOICES:
            raise ValueError('Unknown Supertonic voice')
        if voice != self.voice:
            self.style = self.engine.get_voice_style(voice)
            self.voice = voice

    def set_speed(self,value):
        if not .8<=value<=1.3:
            raise ValueError('Invalid native speech rate')
        self.speed=value

    def stream(self, text, language='en', debug=False):
        if not text.strip():
            return
        if language == 'ru':
            text = self.stress.apply(text)
            self.last_stress = dict(self.stress.last)
            from .russian_orthoepy import spoken_russian
            text=spoken_russian(text)
        else:
            self.last_stress = {'stress_mode':'not_russian','stress_ms':0.}
        wav, _ = self.engine.synthesize(text,voice_style=self.style,
            lang=language,speed=self.speed,total_steps=10,silence_duration=.3)
        audio = wav.astype('float32',copy=False).reshape(-1)
        if not audio.size:
            raise RuntimeError('Supertonic returned no audio')
        rate = int(self.engine.sample_rate)
        if self.trim:
            from ..audio.edge_silence import trim_edges
            audio,self.last_trim = trim_edges(audio,rate)
        else:
            self.last_trim = {'generated_ms':round(audio.size*1000/rate,1),
                'removed_leading_ms':0.,'removed_trailing_ms':0.,
                'output_ms':round(audio.size*1000/rate,1)}
        yield audio, rate
