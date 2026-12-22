"""Cola local acotada. Los identificadores aleatorios son privados."""
import secrets
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import monotonic

from fastapi import HTTPException

_pool = ThreadPoolExecutor(max_workers=2)
_lock = Lock()
_trabajos = {}


def _limpiar():
    for clave, (_, vence) in list(_trabajos.items()):
        if vence < monotonic():
            del _trabajos[clave]


def enviar(funcion, *args):
    clave = secrets.token_urlsafe(24)
    with _lock:
        _limpiar()
        if len(_trabajos) >= 16:
            raise HTTPException(429, "Cola llena", headers={"Retry-After": "30"})
        futuro = _pool.submit(funcion, *args)
        _trabajos[clave] = (futuro, float("inf"))

    def terminar(_):
        with _lock:
            _trabajos[clave] = (futuro, monotonic()+300)
    futuro.add_done_callback(terminar)
    return {"id": clave, "estado": "aceptado"}


def consultar(clave):
    with _lock:
        _limpiar()
        if clave not in _trabajos:
            raise HTTPException(404, "Trabajo desconocido o vencido")
        futuro, _ = _trabajos[clave]
    if not futuro.done():
        return {"estado": "procesando" if futuro.running() else "pendiente"}
    if futuro.exception():
        return {"estado": "error"}
    return {"estado": "completado", "resultado": futuro.result()}
