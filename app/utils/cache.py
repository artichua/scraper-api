from collections import OrderedDict
from concurrent.futures import Future
from threading import Lock
from time import monotonic


class Cache:
    """Agrupa peticiones idénticas en curso sin bloquear claves independientes."""

    def __init__(self, limite, segundos):
        self.datos = OrderedDict()
        self.pendientes = {}
        self.lock = Lock()
        self.limite = limite
        self.segundos = segundos

    def obtener(self, clave, cargar, guardar=bool):
        with self.lock:
            if clave in self.datos:
                vence, valor = self.datos.pop(clave)
                if vence > monotonic():
                    self.datos[clave] = (vence, valor)
                    return valor
            primero = clave not in self.pendientes
            futuro = self.pendientes.setdefault(clave, Future())
        if not primero:
            return futuro.result()
        try:
            valor = cargar()
            if guardar(valor):
                with self.lock:
                    self.datos[clave] = (monotonic() + self.segundos, valor)
                    if len(self.datos) > self.limite:
                        self.datos.popitem(last=False)
            futuro.set_result(valor)
            return valor
        except BaseException as error:
            futuro.set_exception(error)
            raise
        finally:
            with self.lock:
                del self.pendientes[clave]
