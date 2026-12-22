from typing import Literal

from pydantic import BaseModel


class Capitulo(BaseModel):
    titulo: str
    url: str
    es_paga: bool = False
    mensaje: str | None = None
    contenido: str | None = None
    contenido_error: str | None = None


class Indice(BaseModel):
    total: int
    capitulos: list[Capitulo]
    error: str | None = None
    aprendido_de: str | None = None
    confianza: float | None = None
    fuente: str | None = None
    book_id: str | None = None


class Lectura(BaseModel):
    url: str
    acceso: Literal["libre", "bloqueado"]
    contenido: str | None = None
    mensaje: str | None = None
    contenido_visible: str | None = None


class Novela(BaseModel):
    url: str
    titulo: str
    autor: str | None = None
    portada: str | None = None
    sinopsis: str | None = None
    generos: list[str]
    idioma: str | None = None
    estado: str | None = None
    total_capitulos: int | None = None
