import json
import os
from pathlib import Path
import sqlite3
from contextlib import closing
from copy import deepcopy
import logging
from datetime import datetime
from typing import List, Optional
from dataclasses import dataclass, asdict

logger = logging.getLogger("scraper-inteligente")

@dataclass
class SitioAprendido:
    """Almacena lo que el sistema ha aprendido sobre un sitio"""
    dominio: str
    selector_contenido: Optional[str] = None
    selector_capitulos: Optional[str] = None
    patron_url_capitulo: Optional[str] = None
    tipo_paginacion: str = "auto"
    patron_paginacion: Optional[str] = None
    requiere_playwright: bool = False
    confianza: float = 0.0
    veces_usado: int = 0
    veces_exitoso: int = 0
    ultimo_acceso: Optional[str] = None
    ejemplos_urls: List[str] = None
    errores_comunes: List[str] = None

    def __post_init__(self):
        if self.ejemplos_urls is None:
            self.ejemplos_urls = []
        if self.errores_comunes is None:
            self.errores_comunes = []

    def actualizar_confianza(self, exito: bool):
        self.veces_usado += 1
        if exito:
            self.veces_exitoso += 1
        self.confianza = self.veces_exitoso / self.veces_usado if self.veces_usado > 0 else 0
        self.ultimo_acceso = datetime.now().isoformat()


class BaseConocimiento:
    """Almacena y recupera lo aprendido sobre sitios web"""

    def __init__(self, archivo=None):
        anterior = Path(os.getenv("CONOCIMIENTO_PATH", "/tmp/conocimiento_scraper.json"))
        self.archivo = Path(archivo or os.getenv("CONOCIMIENTO_DB", anterior.with_suffix(".sqlite3")))
        if self.archivo == anterior:
            raise ValueError("Usa rutas distintas para SQLite y el JSON anterior")
        self.archivo.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.archivo)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS sitios (dominio TEXT PRIMARY KEY, datos TEXT NOT NULL)")
            if archivo is None and anterior.is_file() and not db.execute("SELECT 1 FROM sitios LIMIT 1").fetchone():
                try:
                    datos = json.loads(anterior.read_text(encoding="utf-8"))
                    for dominio, valor in datos.items():
                        sitio = SitioAprendido(**valor)
                        db.execute("INSERT OR IGNORE INTO sitios VALUES (?,?)",
                                   (dominio, json.dumps(asdict(sitio))))
                except (OSError, ValueError, TypeError, AttributeError):
                    logger.exception("Error al importar el conocimiento anterior")

    def obtener(self, dominio: str) -> Optional[SitioAprendido]:
        with closing(sqlite3.connect(self.archivo)) as db:
            fila = db.execute("SELECT datos FROM sitios WHERE dominio=?", (dominio,)).fetchone()
            return SitioAprendido(**json.loads(fila[0])) if fila else None

    def listar(self):
        with closing(sqlite3.connect(self.archivo)) as db:
            return [SitioAprendido(**json.loads(fila[0])) for fila in db.execute("SELECT datos FROM sitios")]

    def registrar_resultado(self, sitio: SitioAprendido, exito: bool, aprendido=False):
        with closing(sqlite3.connect(self.archivo)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            fila = db.execute("SELECT datos FROM sitios WHERE dominio=?", (sitio.dominio,)).fetchone()
            previo = SitioAprendido(**json.loads(fila[0])) if fila else None
            actualizado = deepcopy(sitio) if aprendido or previo is None else previo
            if previo:
                actualizado.veces_usado = previo.veces_usado
                actualizado.veces_exitoso = previo.veces_exitoso
                actualizado.ejemplos_urls = list(dict.fromkeys(
                    previo.ejemplos_urls + actualizado.ejemplos_urls
                ))[-10:]
            actualizado.actualizar_confianza(exito)
            db.execute("INSERT OR REPLACE INTO sitios VALUES (?,?)",
                       (sitio.dominio, json.dumps(asdict(actualizado))))
            return actualizado.confianza


conocimiento = BaseConocimiento()
