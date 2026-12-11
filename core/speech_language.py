"""Escolha de voz pelo texto da resposta, inteiramente offline."""
import re
from threading import Lock
from langdetect.detector_factory import DetectorFactory, PROFILES_DIRECTORY
from langdetect.lang_detect_exception import LangDetectException

_factory = None
_lock = Lock()


def resolve(text, requested="auto"):
    if requested in ("pt-BR", "en-US"):
        return requested
    if requested != "auto":
        raise ValueError("Unsupported language")
    # Código/URLs não devem dominar a classificação de uma resposta em português.
    clean = re.sub(r"```.*?```|`[^`]*`|https?://\S+", " ", text, flags=re.S)
    words = re.findall(r"[^\W\d_]+", clean.lower(), re.UNICODE)
    if not words:
        return "pt-BR"
    if " ".join(words) in {"hello", "hello there", "hi", "yes", "thank you", "thanks", "you are welcome", "sure", "good morning", "good evening"}:
        return "en-US"
    global _factory
    with _lock:
        if _factory is None:
            factory = DetectorFactory()
            factory.load_profile(PROFILES_DIRECTORY)
            factory.seed = 0
            _factory = factory
        detector = _factory.create()
        detector.append(clean[:1200])
        try:
            result = detector.get_probabilities()
        except LangDetectException:
            return "pt-BR"
    # A probabilidade do classificador é apenas um limiar de seleção, não garantia linguística.
    if result and result[0].lang == "en" and result[0].prob >= 0.85:
        return "en-US"
    return "pt-BR"
