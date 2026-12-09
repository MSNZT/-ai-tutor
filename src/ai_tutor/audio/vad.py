from pathlib import Path
import numpy as np

from ..config import Config

SAMPLE_RATE = 16000
FRAME_SIZE = 512
FRAME_MS = 32

PRE_ROLL_MS = 320
END_SILENCE_MS = 600
MIN_SPEECH_MS = 192
MAX_RECORD_SECONDS = 20

START_THRESHOLD = 0.65
END_THRESHOLD = 0.35

START_FRAMES = 4


class SileroVAD:
    def __init__(self, model_path=None):
        import onnxruntime as ort
        model_path = model_path or Config().vad
        if not Path(model_path).is_file():
            raise FileNotFoundError(model_path)

        options = ort.SessionOptions()

        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1

        self.session = ort.InferenceSession(
            str(model_path),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )

        self.sample_rate = np.array(
            SAMPLE_RATE,
            dtype=np.int64,
        )

        self.reset()

    def reset(self):
        self.state = np.zeros(
            (2, 1, 128),
            dtype=np.float32,
        )

        self.context = np.zeros(
            (1, 64),
            dtype=np.float32,
        )

    def probability(self, frame):
        frame = np.asarray(
            frame,
            dtype=np.float32,
        ).reshape(1, FRAME_SIZE)

        model_input = np.concatenate(
            (self.context, frame),
            axis=1,
        )

        probability, self.state = self.session.run(
            None,
            {
                "input": model_input,
                "state": self.state,
                "sr": self.sample_rate,
            },
        )

        self.context = model_input[:, -64:].copy()

        return float(probability.item())
