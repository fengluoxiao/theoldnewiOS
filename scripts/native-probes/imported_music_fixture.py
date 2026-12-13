"""Generated audio fed through the production Swift file importer on iOS 27."""
import math
import struct
import wave


def prepare(documents):
    directory = documents / 'LocalAudioFixture'
    directory.mkdir(exist_ok=True)
    audio = directory / 'Local Audio Test.wav'
    if not audio.exists():
        with wave.open(str(audio), 'wb') as output:
            output.setparams((1, 2, 22050, 0, 'NONE', 'not compressed'))
            second = b''.join(struct.pack('<h', int(6000 * math.sin(2 * math.pi * 440 * i / 22050))) for i in range(22050))
            for _ in range(45):
                output.writeframes(second)
    return audio
