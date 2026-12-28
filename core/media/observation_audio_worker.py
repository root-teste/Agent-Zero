"""Worker fixo de transcrição offline. Recebe apenas o WAV validado."""
import json
import sys
import wave


def main():
    import numpy as np
    from faster_whisper import WhisperModel
    # Entrada PCM já validada. Evita depender do descodificador PyAV do HiDock.
    with wave.open(sys.argv[1], "rb") as source:
        if source.getframerate() != 16000 or source.getsampwidth() != 2:
            raise ValueError()
        audio = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2").astype(np.float32) / 32768
        if source.getnchannels() == 2:
            audio = audio.reshape(-1, 2).mean(axis=1)
    model = WhisperModel("mobiuslabsgmbh/faster-whisper-large-v3-turbo",
                         device="cpu", compute_type="int8", cpu_threads=4,
                         local_files_only=True)
    language = sys.argv[2] if len(sys.argv) > 2 else "auto"
    if language not in ("auto", "pt", "en"):
        raise ValueError()
    segments, info = model.transcribe(audio, language=None if language == "auto" else language, beam_size=1,
                                   vad_filter=True, condition_on_previous_text=False)
    text = " ".join(segment.text.strip() for segment in segments)
    print(json.dumps({"text": text[:12000], "language": info.language}, ensure_ascii=True))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print('{"error":"transcription_unavailable"}')
        sys.exit(1)
