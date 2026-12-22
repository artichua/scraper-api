import hashlib
import json
import sqlite3
import time
from contextlib import closing

from app.core.knowledge import conocimiento


def catalogo(clave, cargar):
    """Solo persiste metadatos públicos, sin almacenar el texto de la consulta."""
    firma = hashlib.sha256(json.dumps(clave).encode()).hexdigest()
    with closing(sqlite3.connect(conocimiento.archivo)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS catalogos(
            clave TEXT PRIMARY KEY, vence REAL NOT NULL, datos TEXT NOT NULL)""")
        fila = db.execute("SELECT datos FROM catalogos WHERE clave=? AND vence>?",
                          (firma, time.time())).fetchone()
        if fila:
            return json.loads(fila[0])
    libros = cargar()
    datos = json.dumps(libros, ensure_ascii=False)
    if len(datos.encode()) <= 250_000:
        with closing(sqlite3.connect(conocimiento.archivo)) as db, db:
            db.execute("INSERT OR REPLACE INTO catalogos VALUES(?,?,?)", (firma, time.time()+180, datos))
            db.execute("""DELETE FROM catalogos WHERE vence<=? OR clave IN
                (SELECT clave FROM catalogos ORDER BY vence DESC LIMIT -1 OFFSET 256)""", (time.time(),))
    return libros
