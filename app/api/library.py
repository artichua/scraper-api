import json
from contextlib import closing
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, HttpUrl

from app.api.endpoints import _leer
from app.core.accounts import actual, conexion
from app.core.monitor import ejecutar
from app.services.books import buscar_publicos, ficha
from app.services.scraper_service import scraper_inteligente

router = APIRouter(tags=["Lectura"])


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


class Alta(BaseModel):
    url: HttpUrl


class Cambios(BaseModel):
    favorito: bool | None = None
    capitulo: HttpUrl | None = None
    posicion: int | None = Field(default=None, ge=0, le=10_000_000)


def obtener_ficha(url):
    return Novela.model_validate(ficha(url)).model_dump()


@router.get("/novela", response_model=Novela)
def novela(url: str):
    return ejecutar("novela", url, obtener_ficha)


def libro(fila):
    return {**json.loads(fila["ficha"]), "id": fila["id"], "favorito": bool(fila["favorito"]),
            "capitulo": fila["capitulo"], "posicion": fila["posicion"]}


def propio(db, usuario, libro_id):
    fila = db.execute("SELECT * FROM libros WHERE id=? AND usuario=?", (libro_id, usuario)).fetchone()
    if not fila:
        raise HTTPException(404, "Libro no encontrado")
    return libro(fila)


@router.get("/biblioteca")
def biblioteca(q: str = Query("", max_length=150), favoritos: bool = False, usuario: str = Depends(actual)):
    with closing(conexion()) as db:
        filas = db.execute("SELECT * FROM libros WHERE usuario=? AND favorito>=? ORDER BY id DESC",
                           (usuario, int(favoritos)))
        libros = [libro(fila) for fila in filas]
    return [l for l in libros if q.casefold() in (l["titulo"] + " " + (l["autor"] or "")).casefold()]


@router.get("/buscar")
def buscar(q: str = Query(min_length=2, max_length=150),
           fuente: Literal["gutenberg", "biblioteca"] = "gutenberg",
           pagina: int = Query(1, ge=1, le=100), usuario: str = Depends(actual)):
    if fuente == "biblioteca":
        libros = biblioteca(q, False, usuario)
        return {"total": len(libros), "resultados": libros[(pagina-1)*32:pagina*32]}
    url = "https://gutendex.com/books/?" + urlencode({"search": q, "page": pagina})
    return ejecutar("buscar", url, buscar_publicos)


@router.post("/biblioteca", status_code=201)
def agregar(datos: Alta, usuario: str = Depends(actual)):
    url = str(datos.url)
    info = novela(url)
    with closing(conexion()) as db, db:
        cursor = db.execute("INSERT OR IGNORE INTO libros(usuario,url,ficha) VALUES (?,?,?)",
                            (usuario, url, json.dumps(info)))
        if not cursor.rowcount:
            raise HTTPException(409, "Libro ya agregado")
        return propio(db, usuario, cursor.lastrowid)


@router.get("/biblioteca/{libro_id}")
def consultar(libro_id: int, usuario: str = Depends(actual)):
    with closing(conexion()) as db:
        return propio(db, usuario, libro_id)


@router.patch("/biblioteca/{libro_id}")
def actualizar(libro_id: int, datos: Cambios, usuario: str = Depends(actual)):
    with closing(conexion()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        previo = propio(db, usuario, libro_id)
        capitulo = str(datos.capitulo) if datos.capitulo else previo["capitulo"]
        posicion = datos.posicion
        if posicion is None:
            posicion = previo["posicion"] if capitulo == previo["capitulo"] else 0
        if posicion and not capitulo:
            raise HTTPException(422, "Indica el capítulo")
        db.execute("UPDATE libros SET favorito=coalesce(?,favorito),capitulo=?,posicion=? WHERE id=?",
                   (datos.favorito, capitulo, posicion, libro_id))
        return propio(db, usuario, libro_id)


@router.delete("/biblioteca/{libro_id}", status_code=204)
def eliminar(libro_id: int, usuario: str = Depends(actual)):
    with closing(conexion()) as db, db:
        if not db.execute("DELETE FROM libros WHERE id=? AND usuario=?", (libro_id, usuario)).rowcount:
            raise HTTPException(404, "Libro no encontrado")


@router.post("/biblioteca/{libro_id}/actualizar")
def novedades(libro_id: int, max_paginas: int = Query(10, ge=1, le=20), usuario: str = Depends(actual)):
    url = consultar(libro_id, usuario)["url"]
    indice = ejecutar("capitulos", url, scraper_inteligente.extraer_capitulos, max_paginas)
    if not indice.get("capitulos"):
        raise HTTPException(502, "Sin capítulos para comparar")
    with closing(conexion()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        propio(db, usuario, libro_id)
        vistos = {r[0] for r in db.execute("SELECT url FROM vistos WHERE libro=?", (libro_id,))}
        nuevos = [c for c in indice["capitulos"] if c["url"] not in vistos]
        db.executemany("INSERT OR IGNORE INTO vistos VALUES (?,?)", [(libro_id, c["url"]) for c in nuevos])
        return {"primera_consulta": not vistos, "total_detectado": len(indice["capitulos"]),
                "nuevos": nuevos if vistos else []}


@router.get("/descargar")
def descargar_capitulo(url: str, usuario: str = Depends(actual)):
    datos = ejecutar("descargar", url, _leer)
    if datos["acceso"] != "libre":
        raise HTTPException(403, "Contenido no disponible")
    return JSONResponse(datos, headers={"Content-Disposition": 'attachment; filename="capitulo.json"',
                                        "Cache-Control": "private, no-store"})
