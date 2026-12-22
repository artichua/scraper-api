import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import closing
from threading import BoundedSemaphore

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr

router = APIRouter(prefix="/auth", tags=["Sesiones"])
bearer = HTTPBearer(auto_error=False)
_cupos = BoundedSemaphore(2)


def conexion():
    db = sqlite3.connect(os.getenv("LECTURA_DB", "/tmp/lectura.sqlite3"))
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def iniciar():
    with closing(conexion()) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS usuarios(
            usuario TEXT PRIMARY KEY, sal BLOB NOT NULL, clave BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sesiones(
            firma BLOB PRIMARY KEY, usuario TEXT REFERENCES usuarios(usuario), vence INTEGER
        );
        CREATE TABLE IF NOT EXISTS libros(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario TEXT REFERENCES usuarios(usuario), url TEXT NOT NULL,
            ficha TEXT NOT NULL, favorito INTEGER NOT NULL DEFAULT 0,
            capitulo TEXT, posicion INTEGER NOT NULL DEFAULT 0,
            UNIQUE(usuario,url)
        );
        CREATE TABLE IF NOT EXISTS vistos(
            libro INTEGER REFERENCES libros(id) ON DELETE CASCADE,
            url TEXT NOT NULL, PRIMARY KEY(libro,url)
        );
        """)


class Credenciales(BaseModel):
    usuario: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,50}$")
    clave: SecretStr = Field(min_length=12, max_length=256)


def derivar(datos, sal):
    if not _cupos.acquire(False):
        raise HTTPException(429, "Vuelve a intentarlo en unos segundos")
    try:
        return hashlib.scrypt(datos.clave.get_secret_value().encode(), salt=sal,
                              n=2**17, r=8, p=1, maxmem=200_000_000)
    finally:
        _cupos.release()


def firma(token):
    return hashlib.sha256(token.encode()).digest()


def sesion(db, usuario, respuesta):
    token = secrets.token_urlsafe(32)
    ahora = int(time.time())
    vence = ahora + 30 * 86400
    db.execute("DELETE FROM sesiones WHERE vence<=?", (ahora,))
    db.execute("INSERT INTO sesiones VALUES (?,?,?)", (firma(token), usuario, vence))
    respuesta.headers["Cache-Control"] = "no-store"
    return {"usuario": usuario, "access_token": token, "token_type": "bearer", "vence": vence}


@router.post("/registro", status_code=201)
def registrar(datos: Credenciales, response: Response):
    usuario = datos.usuario.lower()
    sal = secrets.token_bytes(16)
    clave = derivar(datos, sal)
    with closing(conexion()) as db, db:
        try:
            db.execute("INSERT INTO usuarios VALUES (?,?,?)", (usuario, sal, clave))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Nombre ocupado")
        return sesion(db, usuario, response)


@router.post("/login")
def login(datos: Credenciales, response: Response):
    usuario = datos.usuario.lower()
    with closing(conexion()) as db, db:
        fila = db.execute("SELECT * FROM usuarios WHERE usuario=?", (usuario,)).fetchone()
        clave = derivar(datos, fila["sal"] if fila else bytes(16))
        if not fila or not secrets.compare_digest(clave, fila["clave"]):
            raise HTTPException(401, "Credenciales incorrectas")
        return sesion(db, usuario, response)


def actual(auth: HTTPAuthorizationCredentials = Depends(bearer)):
    with closing(conexion()) as db:
        fila = auth and db.execute("SELECT usuario FROM sesiones WHERE firma=? AND vence>?",
                                   (firma(auth.credentials), time.time())).fetchone()
        if not fila:
            raise HTTPException(401, "Inicia sesión", headers={"WWW-Authenticate": "Bearer"})
        return fila["usuario"]


@router.post("/logout", status_code=204)
def salir(usuario: str = Depends(actual), auth: HTTPAuthorizationCredentials = Depends(bearer)):
    with closing(conexion()) as db, db:
        db.execute("DELETE FROM sesiones WHERE firma=? AND usuario=?", (firma(auth.credentials), usuario))
