from collections import OrderedDict
from threading import BoundedSemaphore, Lock
from time import monotonic

from fastapi import HTTPException

from app.utils.network import DestinoInvalido, resolver

_cupos = BoundedSemaphore(4)
_lock = Lock()
_datos = OrderedDict()


def ejecutar(ruta, url, funcion, *args):
    if not _cupos.acquire(blocking=False):
        raise HTTPException(429, "Servidor ocupado", headers={"Retry-After": "5"})
    inicio = monotonic()
    clave = None
    exito = False
    try:
        destino, _ = resolver(url)
        clave = (ruta, destino.hostname)
        resultado = funcion(url, *args)
        exito = bool(resultado.get("total") or resultado.get("acceso") == "libre"
                     or resultado.get("html_bytes") or resultado.get("titulo"))
        return resultado
    except DestinoInvalido:
        raise HTTPException(422, "Se requiere una URL HTTP o HTTPS pública con puerto estándar")
    except Exception:
        raise HTTPException(502, "No se pudo procesar el sitio de origen")
    finally:
        _cupos.release()
        if clave:
            with _lock:
                datos = _datos.setdefault(clave, [0, 0, 0.0])
                datos[0] += 1
                datos[1] += int(exito)
                datos[2] += monotonic() - inicio
                _datos.move_to_end(clave)
                if len(_datos) > 500:
                    _datos.popitem(last=False)


def metricas():
    with _lock:
        return [{"ruta": ruta, "dominio": dominio, "solicitudes": n,
                 "exitos": ok, "tiempo_medio_ms": round(t * 1000 / n, 1)}
                for (ruta, dominio), (n, ok, t) in _datos.items()]
