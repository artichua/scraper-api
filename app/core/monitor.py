from collections import OrderedDict
from threading import BoundedSemaphore, Lock
from time import monotonic

from fastapi import HTTPException

from app.utils.cache import Cache
from app.utils.network import DestinoInvalido, resolver

_en_curso = Cache(0, 0)
_cupos = BoundedSemaphore(4)
_lock = Lock()
_datos = OrderedDict()


def ejecutar(ruta, url, funcion, *args):
    inicio = monotonic()
    clave = (ruta, "catalogos" if ruta in ("buscar", "buscar_catalogo") else "desconocido")
    exito = False
    try:
        def procesar():
            if not _cupos.acquire(timeout=1):
                raise HTTPException(429, "Servidor ocupado", headers={"Retry-After": "5"})
            try:
                dominio = "catalogos" if ruta in ("buscar", "buscar_catalogo") else resolver(url)[0].hostname
                return (ruta, dominio), funcion(url, *args)
            finally:
                _cupos.release()

        clave, resultado = _en_curso.obtener((ruta, url, args), procesar, lambda _: False)
        exito = bool(resultado.get("total") or resultado.get("acceso") == "libre"
                     or resultado.get("html_bytes") or resultado.get("titulo"))
        return resultado
    except HTTPException:
        raise
    except DestinoInvalido:
        raise HTTPException(422, "Se requiere una URL HTTP o HTTPS pública con puerto estándar")
    except Exception:
        raise HTTPException(502, "No se pudo procesar el sitio de origen")
    finally:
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
