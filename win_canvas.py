"""Sesión 7: clima de León, CSV y tres gráficas Matplotlib en Tkinter.

Versión base para Francisco: hoy y mañana, colores azul/naranja y filtro
de entrada escolar. Revisar y explicar antes de entregar.
Ejecutar sola: python win_canvas.py. También se abre desde app.py.
"""
import csv
import math
import queue
import threading
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

import requests
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import matplotlib.dates as mdates

URL = "https://api.open-meteo.com/v1/forecast"
CARPETA_DATOS = Path(__file__).resolve().parent / "datos"
CAMPOS = ["hora", "temperatura_c", "prob_lluvia_pct", "humedad_pct"]
PARAMETROS = {
    "latitude": 21.12,
    "longitude": -101.68,
    "hourly": "temperature_2m,precipitation_probability,relative_humidity_2m",
    "forecast_days": 2,
    "timezone": "America/Mexico_City",
}


def procesar_datos(datos):
    """JSON -> lista de registros. Descarta horas con mediciones nulas."""
    hourly = datos["hourly"]
    horas = hourly["time"]
    temps = hourly["temperature_2m"]
    lluvias = hourly["precipitation_probability"]
    humedades = hourly["relative_humidity_2m"]
    if not (len(horas) == len(temps) == len(lluvias) == len(humedades)):
        raise ValueError("La API devolvió listas de distinta longitud.")
    registros = []
    for i in range(len(horas)):
        valores = [temps[i], lluvias[i], humedades[i]]
        if any(v is None for v in valores):
            continue
        valores = [float(v) for v in valores]
        if not all(math.isfinite(v) for v in valores):
            continue
        if not (0 <= valores[1] <= 100 and 0 <= valores[2] <= 100):
            continue
        datetime.fromisoformat(horas[i])
        registros.append(dict(zip(CAMPOS, [horas[i]] + valores)))
    if not registros:
        raise ValueError("No hay datos horarios válidos para graficar.")
    return registros


def fetch_data():
    """Consulta real; los errores se comunican en la ventana, no se inventan datos."""
    respuesta = requests.get(URL, params=PARAMETROS, timeout=15)
    respuesta.raise_for_status()
    return procesar_datos(respuesta.json())


def guardar_csv(registros, ruta):
    """Guarda todos los registros de la consulta, antes del filtro visual."""
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(".tmp")
    with temporal.open("w", newline="", encoding="utf-8") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=CAMPOS)
        escritor.writeheader()
        escritor.writerows(registros)
    temporal.replace(ruta)


def filtrar_horas(registros, solo_entrada=False):
    """Filtro local: conserva las horas 06:00, 07:00, 08:00 y 09:00."""
    resultado = []
    for registro in registros:
        hora = datetime.fromisoformat(registro["hora"]).hour
        if not solo_entrada or 6 <= hora <= 9:
            resultado.append(registro)
    return resultado


def crear_figura(registros):
    """Tres tipos de gráfica con variables, títulos y unidades explícitas."""
    if not registros:
        raise ValueError("No hay registros para este filtro.")
    horas = [datetime.fromisoformat(r["hora"]) for r in registros]
    temps = [r["temperatura_c"] for r in registros]
    lluvia = [r["prob_lluvia_pct"] for r in registros]
    humedad = [r["humedad_pct"] for r in registros]
    fig = Figure(figsize=(10, 7), dpi=100)
    ejes = fig.subplots(3, 1)
    # Márgenes estables al volver a dibujar dentro de Tkinter.
    fig.subplots_adjust(left=0.10, right=0.97, top=0.95, bottom=0.09, hspace=0.72)
    ejes[0].plot(horas, temps, color="#1D4ED8", marker="o", markersize=3)
    ejes[0].set(title="Línea · temperatura prevista en León", ylabel="Temperatura (°C)")
    ejes[1].bar(horas, lluvia, width=0.03, color="#F28C28")
    ejes[1].set(title="Barras · probabilidad de lluvia", ylabel="Probabilidad (%)", ylim=(0, 105))
    for ax in ejes[:2]:
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=3, maxticks=8))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m %H:%M"))
        ax.set_xlabel("Fecha y hora local de León")
    ejes[2].scatter(temps, humedad, c="#0E9F6E", s=24, alpha=0.7)
    ejes[2].set(title="Dispersión · temperatura y humedad por hora",
                xlabel="Temperatura (°C)", ylabel="Humedad relativa (%)", ylim=(0, 105))
    for ax in ejes:
        ax.grid(True, linestyle="--", alpha=0.25)
        ax.set_axisbelow(True)
    return fig


def open_win_canvas(parent):
    """Abre una ventana; la consulta va en un hilo y Tkinter se actualiza en el principal."""
    win = tk.Toplevel(parent)
    win.title("Sesión 7 · Francisco · Clima y movilidad escolar")
    win.geometry("1080x900")
    win.minsize(850, 700)
    frm = ttk.Frame(win, padding=12)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text="Clima para planear el traslado escolar", font=("Segoe UI", 16, "bold")).pack(anchor="w")
    ttk.Label(frm, text="Pronóstico de hoy y mañana · León · Open-Meteo · zona America/Mexico_City").pack(anchor="w")
    ttk.Label(frm, text="Apoya la preparación del traslado; no mide tráfico ni calcula retrasos.").pack(anchor="w", pady=(2, 8))
    barra = ttk.Frame(frm)
    barra.pack(fill="x")
    estado = tk.StringVar(value="Pulsa Consultar API para cargar datos reales de pronóstico.")
    solo_entrada = tk.BooleanVar(value=False)
    grafica = ttk.Frame(frm)
    contenido = {"registros": [], "figura": None, "canvas": None, "cierre": False,
                 "consulta": "", "archivo": "", "aviso": ""}
    resultados = queue.Queue()

    def dibujar():
        if not contenido["registros"]:
            return
        filas = filtrar_horas(contenido["registros"], solo_entrada.get())
        if contenido["canvas"] is not None:
            contenido["canvas"].get_tk_widget().destroy()
            contenido["figura"].clear()
        fig = crear_figura(filas)
        canvas = FigureCanvasTkAgg(fig, master=grafica)
        canvas.draw()
        canvas.get_tk_widget().pack(fill="both", expand=True)
        contenido.update(figura=fig, canvas=canvas)
        estado.set(f"{len(filas)} horas visibles de {len(contenido['registros'])}. "
                   f"Consulta: {contenido['consulta']}. {contenido['archivo']}{contenido['aviso']}")
        exportar.configure(state="normal")

    def consultar():
        cargar.configure(state="disabled")
        estado.set("Consultando API…")

        def trabajo():
            try:
                registros = fetch_data()
                aviso = ""
                nombre = ""
                try:
                    nombre = f"clima_{datetime.now():%Y%m%d_%H%M%S}.csv"
                    guardar_csv(registros, CARPETA_DATOS / nombre)
                except OSError as error:
                    aviso = f" No se pudo guardar CSV: {error}"
                    nombre = ""
                resultados.put((True, registros, nombre, aviso))
            except Exception as error:
                resultados.put((False, str(error), "", ""))
        threading.Thread(target=trabajo, daemon=True).start()

    def revisar_resultado():
        if contenido["cierre"]:
            return
        try:
            ok, valor, nombre, aviso = resultados.get_nowait()
        except queue.Empty:
            win.after(100, revisar_resultado)
            return
        cargar.configure(state="normal")
        if ok:
            contenido.update(registros=valor, consulta=datetime.now().astimezone().isoformat(timespec="seconds"),
                             archivo=f"CSV: {nombre}." if nombre else "", aviso=aviso)
            dibujar()
        else:
            estado.set("Falló la consulta. " + ("Se conserva la consulta anterior; no está actualizada." if contenido["registros"] else "No hay datos cargados."))
            messagebox.showerror("API no disponible", f"Revisa tu conexión e intenta otra vez.\n{valor}", parent=win)
        win.after(100, revisar_resultado)

    def guardar_figura():
        carpeta = Path(__file__).resolve().parent / "docs" / "evidencia_francisco"
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
            nombre = carpeta / f"graficas_{datetime.now():%Y%m%d_%H%M%S}.png"
            contenido["figura"].savefig(nombre, dpi=140)
            messagebox.showinfo("Gráficas guardadas", f"{nombre}\nTambién toma una captura de esta ventana para la entrega.", parent=win)
        except OSError as error:
            messagebox.showerror("No se pudo guardar", str(error), parent=win)

    cargar = ttk.Button(barra, text="Consultar API", command=consultar)
    cargar.pack(side="left", padx=(0, 12))
    ttk.Checkbutton(barra, text="Solo entrada escolar (06–09 h)", variable=solo_entrada, command=dibujar).pack(side="left")
    exportar = ttk.Button(barra, text="Guardar gráficas PNG", command=guardar_figura, state="disabled")
    exportar.pack(side="right")
    ttk.Label(frm, textvariable=estado, wraplength=1000).pack(fill="x", pady=6)
    grafica.pack(fill="both", expand=True)

    def cerrar():
        contenido["cierre"] = True
        if contenido["figura"]:
            contenido["figura"].clear()
        win.destroy()
    win.protocol("WM_DELETE_WINDOW", cerrar)
    win.after(100, revisar_resultado)
    return win


if __name__ == "__main__":
    root = tk.Tk()
    root.title("Prueba Sesión 7")
    ttk.Button(root, text="Abrir clima y gráficas", command=lambda: open_win_canvas(root)).pack(padx=40, pady=30)
    root.mainloop()
