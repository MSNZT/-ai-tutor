import math
from collections import deque
from .interruption import interrupted
import numpy as np
from .vad import (SileroVAD, SAMPLE_RATE, FRAME_SIZE, FRAME_MS, PRE_ROLL_MS, END_SILENCE_MS, MIN_SPEECH_MS, MAX_RECORD_SECONDS, START_THRESHOLD, END_THRESHOLD, START_FRAMES)

class Microphone:
    def __init__(
        self,
        device=None,
        threshold=START_THRESHOLD,
        debug=False,
        model_path=None,
    ):
        self.device = device
        self.threshold = threshold
        self.debug = debug
        self.last_speech_s = 0.

        self.vad = SileroVAD(model_path)

        self.end_threshold = min(
            END_THRESHOLD,
            threshold - 0.1,
        )

    def record(self, *, wait_seconds=None):
        import sounddevice as sd
        self.last_speech_s = 0.
        self.vad.reset()

        pre_roll = deque(
            maxlen=math.ceil(
                PRE_ROLL_MS / FRAME_MS
            )
        )

        frames = []

        idle_frames = 0
        idle_limit = None if wait_seconds is None else max(1, math.ceil(wait_seconds * SAMPLE_RATE / FRAME_SIZE))
        started = False
        consecutive_speech = 0
        speech_frames = 0
        silence_frames = 0

        min_speech_frames = math.ceil(
            MIN_SPEECH_MS / FRAME_MS
        )

        end_silence_frames = math.ceil(
            END_SILENCE_MS / FRAME_MS
        )

        max_frames = (
            MAX_RECORD_SECONDS
            * SAMPLE_RATE
            // FRAME_SIZE
        )

        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            blocksize=FRAME_SIZE,
            channels=1,
            dtype="float32",
            device=self.device,
        ) as stream:

            while True:
                if interrupted():
                    stream.abort()
                    return None
                data, overflowed = stream.read(
                    FRAME_SIZE
                )

                if interrupted():
                    stream.abort()
                    return None
                if overflowed:
                    print("\nПереполнение аудиобуфера.")
                    return None

                frame = data[:, 0].copy()

                probability = self.vad.probability(
                    frame
                )

                strong_speech = (
                    probability >= self.threshold
                )

                if not started:
                    idle_frames += 1
                    if idle_limit is not None and idle_frames > idle_limit:
                        return None
                    pre_roll.append((
                        frame,
                        strong_speech,
                    ))

                    if strong_speech:
                        consecutive_speech += 1
                    else:
                        consecutive_speech = 0

                    if consecutive_speech >= START_FRAMES:
                        started = True

                        frames = [
                            item[0]
                            for item in pre_roll
                        ]

                        speech_frames = sum(
                            item[1]
                            for item in pre_roll
                        )

                        if self.debug:
                            print(
                                "Начало речи: "
                                f"{probability:.3f}"
                            )

                    continue

                frames.append(frame)

                if strong_speech:
                    speech_frames += 1

                if probability < self.end_threshold:
                    silence_frames += 1
                else:
                    silence_frames = 0

                reached_end = (
                    silence_frames >= end_silence_frames
                    or len(frames) >= max_frames
                )

                if not reached_end:
                    continue

                if speech_frames >= min_speech_frames:
                    break

                if self.debug:
                    print(
                        "Короткий шум отброшен: "
                        f"{speech_frames * FRAME_MS} мс"
                    )

                started = False

                frames.clear()
                pre_roll.clear()

                speech_frames = 0
                silence_frames = 0
                consecutive_speech = 0

                self.vad.reset()

        if not frames:
            return None

        # Сохраняем 160 мс тишины в конце,
        # чтобы не обрезать последние звуки.

        trim_frames = max(
            0,
            silence_frames - 5,
        )

        if trim_frames:
            frames = frames[:-trim_frames]

        if not frames:
            return None

        audio = np.concatenate(frames)
        self.last_speech_s = speech_frames * FRAME_SIZE / SAMPLE_RATE

        if self.debug:
            print(
                f"Голосовая активность: "
                f"{speech_frames * FRAME_MS} мс"
            )

        return audio
