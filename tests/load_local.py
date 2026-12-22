"""Prueba HTTP local y acotada. El origen se simula para no cargar a terceros."""
import collections
import concurrent.futures
import socket
import threading
import time
from unittest.mock import patch

import requests
import uvicorn

from app.main import app


def simular(*args, **kwargs):
    time.sleep(0.08)
    return "<article><p>" + "Las hojas del bosque se movían con el viento. " * 50 + "</p></article>"


def medir():
    with socket.socket() as sock, patch("app.services.scraper_service.obtener_html", side_effect=simular) as origen:
        sock.bind(("127.0.0.1", 0))
        puerto = sock.getsockname()[1]
        config = uvicorn.Config(app, log_level="warning", access_log=False, lifespan="off")
        server = uvicorn.Server(config)
        hilo = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        hilo.start()

        def solicitar(i):
            inicio = time.monotonic()
            with requests.Session() as cliente:
                cliente.trust_env = False
                r = cliente.get(f"http://127.0.0.1:{puerto}/api/v1/leer",
                                params={"url": f"https://1.1.1.1/capitulo/{i}"}, timeout=8)
            if r.status_code == 200:
                assert r.json()["acceso"] == "libre"
                assert r.headers["Content-Encoding"] == "gzip"
            return r.status_code, (time.monotonic() - inicio)*1000

        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            with concurrent.futures.ThreadPoolExecutor(12) as pool:
                for caso, entradas in [("compartidas", [0]*48), ("distintas", range(48))]:
                    origen.reset_mock()
                    datos = list(pool.map(solicitar, entradas))
                    estados = collections.Counter(k for k, _ in datos)
                    tiempos = sorted(t for k, t in datos if k == 200)
                    assert tiempos and set(estados) <= {200, 429}
                    print(caso, dict(estados), "descargas", origen.call_count,
                          "p95 exitosas (ms)", round(tiempos[int(0.95*len(tiempos))]))
        finally:
            server.should_exit = True
            hilo.join(timeout=5)


if __name__ == "__main__":
    medir()
