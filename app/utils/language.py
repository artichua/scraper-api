import re
from threading import Lock

from langdetect import DetectorFactory, LangDetectException
from langdetect.detector_factory import PROFILES_DIRECTORY

_factory = None
_lock = Lock()


def idioma(texto, declarado=None):
    global _factory
    if isinstance(declarado, dict):
        declarado = declarado.get("alternateName") or declarado.get("name")
    if isinstance(declarado, str):
        codigo = declarado.lower().strip().replace("_", "-").split("-")[0]
        if re.fullmatch("[a-z]{2,3}", codigo) and codigo not in {"und", "mul"}:
            return codigo
    muestra = texto[:5000]
    if len(re.findall(r"[^\W\d_]", muestra)) < 60:
        return None
    with _lock:
        if _factory is None:
            fabrica = DetectorFactory()
            fabrica.load_profile(PROFILES_DIRECTORY)
            fabrica.seed = 0
            _factory = fabrica
    detector = _factory.create()
    detector.append(muestra)
    try:
        candidatos = detector.get_probabilities()
    except LangDetectException:
        return None
    if candidatos and candidatos[0].prob >= 0.8:
        return candidatos[0].lang.split("-")[0]
