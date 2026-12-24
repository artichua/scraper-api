from typing import Literal

from pydantic import BaseModel, Field


class Capitulo(BaseModel):
    idioma: str | None = None
    paginas: int | None = None
    parcial: bool = False
    numero: int | float | None = None
    volumen: int | float | None = None
    titulo: str
    url: str
    es_paga: bool = False
    mensaje: str | None = None
    contenido: str | None = None
    contenido_error: str | None = None


class Indice(BaseModel):
    duplicados: int = 0
    posibles_faltantes: list[dict] = Field(default_factory=list)
    numeros_repetidos: list[dict] = Field(default_factory=list)
    total: int
    capitulos: list[Capitulo]
    error: str | None = None
    aprendido_de: str | None = None
    confianza: float | None = None
    fuente: str | None = None
    book_id: str | None = None
    paginacion_limitada: bool = False


class Fragmento(BaseModel):
    texto: str
    estilos: list[Literal["negrita", "cursiva"]]


class Bloque(BaseModel):
    tipo: Literal["parrafo", "cita", "titulo", "imagen"]
    fragmentos: list[Fragmento] | None = None
    url: str | None = None
    alt: str | None = None


class Lectura(BaseModel):
    bloques: list[Bloque] = Field(default_factory=list)
    imagenes: list[str] = Field(default_factory=list)
    idioma: str | None = None
    paginas: int | None = None
    parcial: bool = False
    url: str
    acceso: Literal["libre", "bloqueado"]
    contenido: str | None = None
    mensaje: str | None = None
    contenido_visible: str | None = None


class Novela(BaseModel):
    finalizada: bool | None = None
    url: str
    titulo: str
    autor: str | None = None
    portada: str | None = None
    sinopsis: str | None = None
    generos: list[str]
    idioma: str | None = None
    estado: str | None = None
    total_capitulos: int | None = None
    isbn: str | None = None
    editorial: str | None = None
    fecha_publicacion: str | None = None
