import base64
import csv
import json
import os
import sqlite3
import sys
import threading
from pathlib import Path

import webview
from reportlab.lib.pagesizes import landscape, letter
from reportlab.pdfgen.canvas import Canvas

BASE = Path.home() / "corte_tintoreria.db"
CANDADO = threading.Lock()


def consulta(sql, valores=()):
    con = sqlite3.connect(BASE)
    try:
        with con:
            return con.execute(sql, valores).fetchall()
    finally:
        con.close()


def datos_anteriores():
    """Pasa lo capturado en la versión anterior de la app."""
    datos = {}

    def dia(f):
        return datos.setdefault(f, {"maquila": [], "gasto": [], "nota": [], "campos": [],
                                    "sistema": "", "tarjeta": "", "pagadas": ""})

    tablas = {t for (t,) in consulta("SELECT name FROM sqlite_master WHERE type='table'")}
    if "mov" in tablas:
        for f, tipo, nombre, monto in consulta("SELECT fecha, tipo, concepto, monto FROM mov ORDER BY id"):
            if tipo in ("maquila", "gasto"):
                dia(f)[tipo].append([nombre, monto])
            elif tipo == "nota":
                dia(f)["nota"].append(nombre)
            else:
                signo = -1 if tipo == "ingreso" or (tipo == "salida" and monto < 0) else 1
                dia(f)["campos"].append({"n": nombre, "t": signo, "v": str(abs(monto))})
    if "dia" in tablas:
        for f, sistema, tarjeta, pagadas in consulta("SELECT fecha, ingresos, tarjeta, pagadas FROM dia"):
            dia(f).update(sistema=str(sistema or ""), tarjeta=str(tarjeta or ""), pagadas=str(pagadas or ""))
    return datos


def cargar():
    consulta("CREATE TABLE IF NOT EXISTS web(clave TEXT PRIMARY KEY, valor TEXT)")
    guardado = dict(consulta("SELECT clave, valor FROM web"))
    if "datos" not in guardado:
        guardado["datos"] = json.dumps(datos_anteriores())
        consulta("INSERT INTO web VALUES('datos', ?)", (guardado["datos"],))
    return json.loads(guardado["datos"]), guardado.get("logo", "")


class Api:
    def __init__(self):
        self._ventana = None
        self._turno = 0

    def guardar(self, turno, texto):
        with CANDADO:
            if turno > self._turno:
                self._turno = turno
                consulta("INSERT OR REPLACE INTO web VALUES('datos', ?)", (texto,))

    def logo(self, texto):
        consulta("INSERT OR REPLACE INTO web VALUES('logo', ?)", (texto,))

    def _pedir_ruta(self, nombre):
        tipo = webview.FileDialog.SAVE if hasattr(webview, "FileDialog") else webview.SAVE_DIALOG
        ruta = self._ventana.create_file_dialog(tipo, save_filename=nombre)
        return ruta[0] if isinstance(ruta, (list, tuple)) else ruta

    def pdf(self, titulo, fecha, columnas):
        ruta = self._pedir_ruta(f"corte_{fecha}.pdf")
        if not ruta:
            return "No se guardó el PDF."
        try:
            hoja = Canvas(ruta, pagesize=landscape(letter))
            for inicio in range(0, max(map(len, columnas)), 32):
                hoja.setFont("Helvetica-Bold", 15)
                hoja.drawString(34, 570, "Tintorería J&J - " + titulo)
                hoja.setStrokeColor("#bfd3e2")
                for i, columna in enumerate(columnas):
                    x = 34 + i * 247
                    for n, fila in enumerate(columna[inicio:inicio + 32]):
                        texto, valor = str(fila[0]), str(fila[1])
                        y = 535 - n * 16
                        hoja.setFont("Helvetica-Bold" if len(fila) > 2 and fila[2] else "Helvetica", 10)
                        hoja.drawString(x, y, texto[:28])
                        hoja.drawRightString(x + 227, y, valor)
                        if texto:
                            hoja.line(x, y - 4, x + 227, y - 4)
                hoja.showPage()
            hoja.save()
        except OSError:
            return "No se pudo guardar. Cierra el PDF si está abierto."
        if hasattr(os, "startfile"):
            os.startfile(ruta)
        return "PDF del corte listo."

    def csv(self, fecha, texto):
        ruta = self._pedir_ruta(f"corte_{fecha}.csv")
        if not ruta:
            return "No se exportó."
        d = json.loads(texto)
        try:
            with open(ruta, "w", newline="", encoding="utf-8-sig") as archivo:
                w = csv.writer(archivo)
                w.writerow(["Tipo", "Concepto", "Monto"])
                for tipo in ("maquila", "gasto"):
                    w.writerows([tipo, n, m] for n, m in d.get(tipo, []))
                w.writerows(["ingreso" if c["t"] < 0 else "egreso", c["n"], c["v"]] for c in d.get("campos", []))
                for clave in ("sistema", "tarjeta", "pagadas"):
                    w.writerow([clave, "", d.get(clave, "")])
        except OSError:
            return "No se pudo guardar. Cierra el archivo si está abierto."
        return "Archivo exportado."


def pagina():
    carpeta = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    html = (carpeta / "interfaz.html").read_text(encoding="utf-8")
    datos, logo = cargar()
    archivo = Path(sys.argv[0]).resolve().parent / "logo.png"
    if not logo and archivo.exists():
        logo = "data:image/png;base64," + base64.b64encode(archivo.read_bytes()).decode()
    inicio = f"window.DATOS={json.dumps(datos)};window.LOGO={json.dumps(logo)};".replace("<", "\\u003c")
    return html.replace("<head>", f"<head><script>{inicio}</script>", 1)


if __name__ == "__main__":
    api = Api()
    api._ventana = webview.create_window("Tintorería J&J - Corte diario", html=pagina(), js_api=api,
                                         width=1280, height=860, maximized=True)
    webview.start()
