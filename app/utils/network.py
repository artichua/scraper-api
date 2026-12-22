"""Transporte HTTP para destinos públicos, también para los recursos de Chromium."""
import ipaddress
import socket
from threading import BoundedSemaphore, Lock
from weakref import WeakValueDictionary
from time import sleep
from urllib.parse import urljoin, urlsplit

import requests
import urllib3
from requests.structures import CaseInsensitiveDict


AGENTE = "ScraperAPI/1.0 (https://github.com/artichua/scraper-api)"


class DestinoInvalido(ValueError):
    pass


def resolver(url):
    try:
        if len(url) > 4096 or "\\" in url or any(ord(c) < 32 for c in url):
            raise DestinoInvalido()
        u = urlsplit(requests.Request("GET", url).prepare().url)
        puerto = {"https": 443, "http": 80}.get(u.scheme)
        if not puerto or not u.hostname or u.username is not None or u.port not in (None, puerto):
            raise DestinoInvalido()
        if "%" in u.hostname:
            raise DestinoInvalido()
        ips = [ipaddress.ip_address(r[4][0]) for r in
               socket.getaddrinfo(u.hostname, puerto, type=socket.SOCK_STREAM)]
        for ip in ips:
            if not ip.is_global or ip.is_multicast or ip.is_reserved or (
                ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo
                                    or ip in ipaddress.ip_network("64:ff9b::/96"))
            ):
                raise DestinoInvalido()
        if not ips:
            raise DestinoInvalido()
        ip = min(ips, key=lambda item: item.version)
        return u, f"[{ip}]" if ip.version == 6 else str(ip)
    except (ValueError, OSError, requests.RequestException) as exc:
        raise DestinoInvalido("Destino inválido o no público") from exc


_limites = WeakValueDictionary()
_lock = Lock()


def _limite(host):
    with _lock:
        return _limites.setdefault(host, BoundedSemaphore(2))


def descargar(url, headers, timeout=15, seguir=True):
    for _ in range(6):
        u, ip = resolver(url)
        for intento in range(2):
            try:
                with _limite(u.hostname):
                    respuesta = _peticion(u, ip, headers, timeout)
            except (urllib3.exceptions.TimeoutError, urllib3.exceptions.ProtocolError):
                if intento:
                    raise
            else:
                if intento or respuesta.status_code not in (502, 503, 504) or "Retry-After" in respuesta.headers:
                    break
            sleep(0.35)
        if seguir and respuesta.is_redirect:
            url = urljoin(u.geturl(), respuesta.headers["Location"])
            continue
        return respuesta
    raise DestinoInvalido("Demasiadas redirecciones")


def _peticion(u, ip, headers, timeout):
    if u.scheme == "https":
        pool = urllib3.HTTPSConnectionPool(ip, server_hostname=u.hostname, assert_hostname=u.hostname)
    else:
        pool = urllib3.HTTPConnectionPool(ip)
    ruta = u.path or "/"
    if u.query:
        ruta += "?" + u.query
    with pool:
        with pool.urlopen("GET", ruta, headers={**headers, "Host": u.netloc},
                          redirect=False, retries=False, timeout=timeout,
                          preload_content=False) as origen:
            cuerpo = b"" if origen.get_redirect_location() else origen.read(5_000_001, decode_content=True)
            if len(cuerpo) > 5_000_000:
                raise ValueError("Respuesta demasiado grande")
            r = requests.Response()
            r.url = u.geturl()
            r.status_code = origen.status
            r.headers = CaseInsensitiveDict(origen.headers)
            r.encoding = requests.utils.get_encoding_from_headers(r.headers)
            if "charset=" not in r.headers.get("Content-Type", "").lower():
                r.encoding = "utf-8"
            r._content = cuerpo
            return r
