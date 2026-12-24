import os
import secrets
from collections import OrderedDict
from threading import Lock
from time import monotonic

from fastapi import Header, HTTPException, Request

_lock = Lock()
_clientes = OrderedDict()
_LIMITE = max(1, int(os.getenv("SOLICITUDES_MINUTO", "120")))


async def acceso(request: Request, x_api_key: str = Header(default="")):
    if request.url.path.endswith("/health"):
        return
    ip = request.client.host if request.client else "local"
    ahora = monotonic()
    with _lock:
        inicio, usadas = _clientes.get(ip, (ahora, 0))
        if ahora - inicio >= 60:
            inicio, usadas = ahora, 0
        if usadas >= _LIMITE:
            raise HTTPException(429, "Límite de solicitudes por IP",
                                headers={"Retry-After": str(max(1, int(61 - ahora + inicio)))})
        _clientes[ip] = (inicio, usadas+1)
        _clientes.move_to_end(ip)
        if len(_clientes) > 10000:
            _clientes.popitem(last=False)
    # La app privada puede usar el modo público limitado por IP. La API_KEY
    # sigue disponible para instalaciones que necesiten protección adicional.
    clave = (
        os.getenv("API_KEY")
        if os.getenv("PUBLIC_APP", "false").lower() != "true"
        else None
    )
    if clave and not secrets.compare_digest(clave.encode(), x_api_key.encode()):
        raise HTTPException(401, "Clave de API inválida")
