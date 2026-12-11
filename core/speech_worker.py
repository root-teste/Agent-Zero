"""Síntese CPU com pesos locais. Texto apenas em stdin; WAV apenas em stdout."""
import io
import json
import sys
import wave


def main():
    from piper import PiperVoice
    data = json.loads(sys.stdin.buffer.read(16000))
    text = data["text"]
    if not isinstance(text, str) or not text.strip() or len(text) > 1200:
        raise ValueError()
    voice = PiperVoice.load(sys.argv[1], use_cuda=False)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        frames = 0
        configured = False
        for chunk in voice.synthesize(text):
            if not configured:
                output.setnchannels(chunk.sample_channels)
                output.setsampwidth(chunk.sample_width)
                output.setframerate(chunk.sample_rate)
                configured = True
            frames += len(chunk.audio_int16_bytes) // (chunk.sample_channels * chunk.sample_width)
            if frames > chunk.sample_rate * 90:
                raise ValueError()
            output.writeframes(chunk.audio_int16_bytes)
    sys.stdout.buffer.write(buffer.getvalue())


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(1)
