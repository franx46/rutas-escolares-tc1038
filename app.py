"""
Rutas escolares — León
Prototipo de rutas escolares con seguimiento SIMULADO.

- Los camiones pasan por los alumnos a su parada (su domicilio).
- Padres y escuela ven en la app por dónde va el camión, la parada y el estado del alumno.
- El servicio lo paga la escuela, el padre o ambos (compartido).

Ejecutar:
    pip install -r requirements.txt
    python app.py

Datos: se guardan en la carpeta ./datos (domicilios.csv y pagos.csv).
La primera vez se crean alumnos de EJEMPLO para que puedas probar.
"""

import csv
import math
import os
import random
import threading
import datetime as dt
import queue
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import customtkinter as ctk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from win_canvas import fetch_data, guardar_csv, filtrar_horas, crear_figura, CARPETA_DATOS
from win_ia import consultar_openrouter

try:
    import keyring
except ImportError:
    keyring = None

try:
    import tkintermapview
    HAS_MAP = True
except ImportError:  # sin mapa real: se usa un mapa simplificado
    HAS_MAP = False

try:
    import requests
    HAS_REQ = True
except ImportError:  # sin requests: no hay geocodificación ni API de rutas
    HAS_REQ = False


# =====================================================================
# Configuración (ajusta aquí)
# =====================================================================
APP_TITULO = "Rutas escolares — León"
CAMPUS = (21.1405, -101.7380)        # lat, lon del campus: cámbialo por el real
CAMPUS_NOMBRE = "Campus poniente"
CAPACIDAD_CAMION = 15                # alumnos por camión
VEL_CAMION_KMH = 25                  # velocidad promedio en ciudad
FACTOR_SIM = 20                      # 1 s real = 20 s simulados (para que se vea moverse)
PRECIO_MENSUAL = 1500.0              # MXN por alumno al mes: ajusta a tu modelo
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datos")
USER_AGENT = "RutasEscolaresLeon/1.0 (proyecto escolar)"

# Paleta
NAVY = "#0F1B2D"
NAVY2 = "#1A2A40"
YELLOW = "#FFC531"
YELLOW_H = "#F0B400"
BLUE = "#1D4ED8"
ORANGE = "#F28C28"
BG = "#F3F4EF"
CARD = "#FFFFFF"
MUTED = "#5B6472"
BORDER = "#E3E5DE"
GREEN = "#15803D"
RED = "#B42318"
COLORES_RUTA = ["#1D4ED8", "#F28C28", "#7C3AED", "#0E9F6E",
                "#DB2777", "#0891B2", "#CA8A04", "#4B5563"]

TURNOS = ["Matutino", "Vespertino"]
PAGADORES = ["Escuela", "Padre", "Compartido"]
METODOS = ["Transferencia", "Tarjeta", "Efectivo"]
CAMPOS_ALUMNO = ["id", "alumno", "tutor", "telefono", "grado", "turno", "calle",
                 "colonia", "cp", "lat", "lon", "pagador", "ruta", "orden"]
CAMPOS_PAGO = ["fecha", "alumno_id", "alumno", "mes", "monto", "pagador", "metodo"]

F = {}  # fuentes (se llenan al crear la ventana)


# =====================================================================
# Utilidades
# =====================================================================
def haversine(a, b):
    """Distancia en km entre dos puntos (lat, lon)."""
    r = 6371.0
    la1, lo1 = map(math.radians, a)
    la2, lo2 = map(math.radians, b)
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, max(0.0, h))))


def rumbo(a, b):
    la1, lo1 = map(math.radians, a)
    la2, lo2 = map(math.radians, b)
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def desplazar(origen, grados, km):
    lat, lon = origen
    dlat = km / 111.0 * math.cos(math.radians(grados))
    dlon = km / (111.0 * math.cos(math.radians(lat))) * math.sin(math.radians(grados))
    return lat + dlat, lon + dlon


def mes_actual():
    return dt.date.today().strftime("%Y-%m")


def dinero(x):
    return f"${x:,.0f} MXN"


def minutos(m):
    m = max(0, round(m))
    return "menos de 1 min" if m < 1 else f"{m} min"


def num(x, default=0.0):
    try:
        valor = float(x)
        return valor if math.isfinite(valor) else default
    except (TypeError, ValueError):
        return default


def validar_alumno(fila):
    """Normaliza una fila y rechaza coordenadas inválidas antes de asignar rutas.

    El rectángulo es la zona de trabajo del prototipo, no el límite municipal.
    """
    alumno = {c: str(fila.get(c) or "").strip() for c in CAMPOS_ALUMNO}
    if not alumno["alumno"]:
        raise ValueError("Falta el nombre del alumno.")
    try:
        lat, lon = float(alumno["lat"]), float(alumno["lon"])
    except (ValueError, TypeError):
        raise ValueError("Latitud y longitud deben ser números.")
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise ValueError("Las coordenadas deben ser números finitos.")
    if not (21.0 <= lat <= 21.3 and -101.85 <= lon <= -101.45):
        raise ValueError("Domicilio fuera de la zona de trabajo configurada para León.")
    alumno["turno"] = alumno["turno"] or "Matutino"
    alumno["pagador"] = alumno["pagador"] or "Padre"
    alumno["tutor"] = alumno["tutor"] or "Tutor sin registrar"
    if alumno["turno"] not in TURNOS:
        raise ValueError("Turno válido: Matutino o Vespertino.")
    if alumno["pagador"] not in PAGADORES:
        raise ValueError("Pagador válido: Escuela, Padre o Compartido.")
    alumno["lat"], alumno["lon"] = str(lat), str(lon)
    return alumno


# =====================================================================
# Datos (CSV)
# =====================================================================
class Ruta:
    def __init__(self, codigo, turno, paradas, color, idx):
        self.codigo = codigo
        self.turno = turno
        self.paradas = paradas
        self.color = color
        self.camion = f"Unidad {idx + 1:02d}"
        self.puntos = [(num(p["lat"]), num(p["lon"])) for p in paradas] + [CAMPUS]
        self.acum = [0.0]
        for a, b in zip(self.puntos, self.puntos[1:]):
            self.acum.append(self.acum[-1] + haversine(a, b))

    @property
    def km(self):
        return self.acum[-1]

    def posicion(self, d):
        d = max(0.0, min(d, self.km))
        for i in range(len(self.puntos) - 1):
            if d <= self.acum[i + 1]:
                tramo = self.acum[i + 1] - self.acum[i]
                t = 0 if tramo == 0 else (d - self.acum[i]) / tramo
                a, b = self.puntos[i], self.puntos[i + 1]
                return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        return self.puntos[-1]


class Datos:
    def __init__(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        self.f_alumnos = os.path.join(DATA_DIR, "domicilios.csv")
        self.f_pagos = os.path.join(DATA_DIR, "pagos.csv")
        primera_ejecucion = not os.path.exists(self.f_alumnos)
        self.alumnos = self._leer(self.f_alumnos, CAMPOS_ALUMNO)
        self.pagos = self._leer(self.f_pagos, CAMPOS_PAGO)
        self.errores_importacion = []
        if primera_ejecucion:
            self._sembrar()
        # Un CSV vacío es válido: no reaparecen alumnos eliminados al reiniciar.
        self.alumnos = [validar_alumno(a) for a in self.alumnos]
        self.generar_rutas()

    # ---- archivo ----
    @staticmethod
    def _leer(ruta, campos):
        if not os.path.exists(ruta):
            return []
        with open(ruta, newline="", encoding="utf-8") as fh:
            filas = list(csv.DictReader(fh))
        return [{c: (f.get(c) or "") for c in campos} for f in filas]

    @staticmethod
    def _escribir(ruta, campos, filas):
        with open(ruta, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=campos, extrasaction="ignore")
            w.writeheader()
            w.writerows(filas)

    def guardar(self):
        self._escribir(self.f_alumnos, CAMPOS_ALUMNO, self.alumnos)
        self._escribir(self.f_pagos, CAMPOS_PAGO, self.pagos)

    # ---- datos de ejemplo ----
    def _sembrar(self):
        rnd = random.Random(7)
        nombres = ["Sofía Ramírez", "Diego Torres", "Valentina López", "Mateo Hernández",
                   "Regina García", "Santiago Martínez", "Camila Pérez", "Emiliano Sánchez",
                   "Ximena Flores", "Leonardo Rivera", "Renata Gómez", "Sebastián Díaz",
                   "Isabella Cruz", "Iker Morales", "Natalia Reyes", "Andrés Ortiz",
                   "Mariana Jiménez", "Daniel Vargas"]
        tutores = ["Laura", "Jorge", "Patricia", "Ricardo", "Mónica", "Alejandro", "Verónica",
                   "Fernando", "Gabriela", "Arturo", "Claudia", "Héctor", "Adriana", "Raúl",
                   "Silvia", "Eduardo", "Karla", "Óscar"]
        colonias = ["Jardines del Moral", "Valle del Campestre", "Lomas del Campestre",
                    "Los Gavilanes", "Cumbres del Campestre", "Puerta de Hierro",
                    "El Refugio", "Gran Jardín"]
        for i, n in enumerate(nombres):
            lat, lon = desplazar(CAMPUS, rnd.uniform(40, 150), rnd.uniform(1.5, 7.0))
            apellido = n.split()[-1]
            self.alumnos.append({
                "id": str(i + 1), "alumno": n, "tutor": f"{tutores[i]} {apellido}",
                "telefono": f"477 000 {i + 10:04d}",
                "grado": f"{rnd.randint(1, 6)}° {rnd.choice('AB')}",
                "turno": "Matutino" if rnd.random() < 0.7 else "Vespertino",
                "calle": f"Calle ejemplo {rnd.randint(100, 999)}",
                "colonia": rnd.choice(colonias), "cp": f"37{rnd.randint(100, 299)}",
                "lat": f"{lat:.6f}", "lon": f"{lon:.6f}",
                "pagador": rnd.choice(PAGADORES), "ruta": "", "orden": "",
            })
        hoy = dt.date.today().isoformat()
        for a in self.alumnos:
            if rnd.random() < 0.6:
                if a["pagador"] == "Compartido":
                    self.registrar_pago(a, PRECIO_MENSUAL / 2, "Escuela", "Transferencia", hoy, guardar=False)
                    self.registrar_pago(a, PRECIO_MENSUAL / 2, "Padre", "Tarjeta", hoy, guardar=False)
                else:
                    self.registrar_pago(a, PRECIO_MENSUAL, a["pagador"], "Transferencia", hoy, guardar=False)

    # ---- alumnos ----
    def por_id(self, aid):
        return next((a for a in self.alumnos if a["id"] == str(aid)), None)

    def siguiente_id(self):
        return str(max([int(a["id"]) for a in self.alumnos if a["id"].isdigit()] + [0]) + 1)

    def agregar(self, alumno):
        alumno = validar_alumno(alumno)
        alumno["id"] = self.siguiente_id()
        self.alumnos.append(alumno)
        self.generar_rutas()
        return alumno

    def eliminar(self, aid):
        self.alumnos = [a for a in self.alumnos if a["id"] != str(aid)]
        self.generar_rutas()

    def importar_csv(self, ruta):
        nuevos = 0
        pendientes = []
        errores = []
        with open(ruta, newline="", encoding="utf-8-sig") as fh:
            lector = csv.DictReader(fh)
            if not {"alumno", "lat", "lon"}.issubset(lector.fieldnames or []):
                raise ValueError("El CSV necesita las columnas alumno, lat, lon.")
            for linea, fila in enumerate(lector, 2):
                try:
                    pendientes.append(validar_alumno(fila))
                except ValueError as error:
                    errores.append(f"Fila {linea}: {error}")
        for alumno in pendientes:
            alumno["id"] = self.siguiente_id()
            self.alumnos.append(alumno)
            nuevos += 1
        self.errores_importacion = errores
        self.generar_rutas()
        return nuevos

    def exportar_csv(self, ruta):
        self._escribir(ruta, CAMPOS_ALUMNO, self.alumnos)

    # ---- rutas ----
    def generar_rutas(self):
        """Agrupa domicilios por turno y por zona (rumbo desde el campus),
        respetando la capacidad del camión, y ordena las paradas."""
        for a in self.alumnos:
            a["ruta"], a["orden"] = "", ""
        for turno in TURNOS:
            grupo = [a for a in self.alumnos if a["turno"] == turno and a["lat"] and a["lon"]]
            if not grupo:
                continue
            n = max(1, math.ceil(len(grupo) / CAPACIDAD_CAMION))
            grupo.sort(key=lambda a: rumbo(CAMPUS, (num(a["lat"]), num(a["lon"]))))
            tam = math.ceil(len(grupo) / n)
            for i in range(n):
                trozo = grupo[i * tam:(i + 1) * tam]
                for k, a in enumerate(self._ordenar_paradas(trozo), 1):
                    a["ruta"], a["orden"] = f"{turno[0]}{i + 1}", str(k)
        self.guardar()

    @staticmethod
    def _ordenar_paradas(alumnos):
        """Ordena las paradas para que el camión empiece lejos y termine en el campus.
        1) del más lejano al más cercano al campus; 2) mejora con 2-opt (quita cruces)."""
        if len(alumnos) < 2:
            return list(alumnos)
        pos = lambda a: (num(a["lat"]), num(a["lon"]))
        orden = sorted(alumnos, key=lambda a: -haversine(pos(a), CAMPUS))

        def largo(seq):
            pts = [pos(a) for a in seq] + [CAMPUS]
            return sum(haversine(x, y) for x, y in zip(pts, pts[1:]))

        mejor = largo(orden)
        mejoro = True
        while mejoro:
            mejoro = False
            for i in range(len(orden) - 1):
                for j in range(i + 1, len(orden)):
                    cand = orden[:i] + orden[i:j + 1][::-1] + orden[j + 1:]
                    l = largo(cand)
                    if l < mejor - 1e-9:
                        orden, mejor, mejoro = cand, l, True
        return orden

    def rutas(self):
        codigos = sorted({a["ruta"] for a in self.alumnos if a["ruta"]})
        res = {}
        for i, c in enumerate(codigos):
            paradas = sorted([a for a in self.alumnos if a["ruta"] == c], key=lambda a: int(a["orden"] or 0))
            res[c] = Ruta(c, paradas[0]["turno"], paradas, COLORES_RUTA[i % len(COLORES_RUTA)], i)
        return res

    # ---- pagos ----
    def registrar_pago(self, alumno, monto, pagador, metodo, fecha=None, guardar=True):
        if not math.isfinite(monto) or monto <= 0:
            raise ValueError("El monto debe ser finito y mayor a cero.")
        self.pagos.append({
            "fecha": fecha or dt.date.today().isoformat(), "alumno_id": alumno["id"],
            "alumno": alumno["alumno"], "mes": (fecha or dt.date.today().isoformat())[:7], "monto": f"{monto:.2f}",
            "pagador": pagador, "metodo": metodo,
        })
        if guardar:
            self.guardar()

    def pagado(self, aid, mes=None, pagador=None):
        mes = mes or mes_actual()
        return sum(num(p["monto"]) for p in self.pagos
                   if p["alumno_id"] == str(aid) and p["mes"] == mes
                   and (pagador is None or p["pagador"] == pagador))

    def al_corriente(self, aid):
        return self.pagado(aid) >= PRECIO_MENSUAL - 0.01

    @staticmethod
    def cuota(alumno, quien):
        """Cuánto le toca pagar a 'Padre' o a 'Escuela' por este alumno."""
        p = alumno["pagador"]
        if p == "Compartido":
            return PRECIO_MENSUAL / 2
        return PRECIO_MENSUAL if p == quien else 0.0


# =====================================================================
# Simulación de camiones (en producción esto lo envía el GPS del camión)
# =====================================================================
class Simulador:
    def __init__(self, datos):
        self.datos = datos
        self.estado = {}
        self.eventos = []
        self.reiniciar()

    def reiniciar(self):
        self.rutas = self.datos.rutas()
        rnd = random.Random()
        nuevo = {}
        for c, r in self.rutas.items():
            d = self.estado.get(c, {}).get("d", rnd.uniform(0, r.km * 0.4))
            nuevo[c] = {"d": min(d, r.km), "espera": 0}
        self.estado = nuevo

    def _evento(self, ruta, texto, alumno_id=None):
        self.eventos.insert(0, {"hora": dt.datetime.now().strftime("%H:%M:%S"),
                                "ruta": ruta, "texto": texto, "alumno_id": alumno_id})
        del self.eventos[200:]

    def paso(self, seg=1.0):
        avance = VEL_CAMION_KMH / 3600 * seg * FACTOR_SIM
        for c, r in self.rutas.items():
            e = self.estado[c]
            if e["espera"] > 0:
                e["espera"] -= 1
                if e["espera"] == 0:
                    e["d"] = 0.0
                    self._evento(c, f"{r.camion} inició su recorrido")
                continue
            antes = e["d"]
            e["d"] = min(r.km, antes + avance)
            for i, p in enumerate(r.paradas):
                ac = r.acum[i]
                if antes < ac <= e["d"] or (i == 0 and antes == 0 and e["d"] > 0):
                    self._evento(c, f"{r.camion} pasó por la parada {i + 1}", p["id"])
            if e["d"] >= r.km:
                e["espera"] = 10
                self._evento(c, f"{r.camion} llegó al {CAMPUS_NOMBRE.lower()}")

    def posicion(self, c):
        return self.rutas[c].posicion(self.estado[c]["d"])

    def progreso(self, c):
        r = self.rutas[c]
        return 1.0 if r.km == 0 else self.estado[c]["d"] / r.km

    def a_bordo(self, c):
        r, e = self.rutas[c], self.estado[c]
        if e["espera"] > 0 or e["d"] >= r.km:
            return 0
        return sum(1 for i in range(len(r.paradas)) if r.acum[i] <= e["d"] and not (i == 0 and e["d"] == 0))

    def siguiente(self, c):
        r, e = self.rutas[c], self.estado[c]
        if e["espera"] > 0:
            return "En el campus · sale de nuevo en breve"
        for i, p in enumerate(r.paradas):
            if r.acum[i] > e["d"]:
                eta = (r.acum[i] - e["d"]) / VEL_CAMION_KMH * 60
                return f"Siguiente: parada {i + 1} · {p['colonia']} · {minutos(eta)}"
        eta = (r.km - e["d"]) / VEL_CAMION_KMH * 60
        return f"Siguiente: {CAMPUS_NOMBRE} · {minutos(eta)}"

    def estado_alumno(self, a):
        """fase: 0 esperando, 1 a bordo, 2 llegó, -1 sin ruta."""
        c = a.get("ruta")
        if c not in self.rutas:
            return {"fase": -1, "titulo": "Sin ruta asignada",
                    "detalle": "La escuela asignará una ruta al guardar el domicilio."}
        r, e = self.rutas[c], self.estado[c]
        i = int(a["orden"]) - 1
        if e["espera"] > 0 or e["d"] >= r.km:
            return {"fase": 2, "titulo": "Llegó al campus", "detalle": f"{r.camion} entregó a los alumnos."}
        if e["d"] < r.acum[i] or (i == 0 and e["d"] == 0):
            eta = (r.acum[i] - e["d"]) / VEL_CAMION_KMH * 60
            faltan = sum(1 for k in range(i) if r.acum[k] > e["d"])
            extra = f" · {faltan} parada(s) antes" if faltan else " · eres la siguiente parada"
            return {"fase": 0, "titulo": f"El camión llega en {minutos(eta)}",
                    "detalle": f"{r.camion} · Ruta {c}{extra}"}
        eta = (r.km - e["d"]) / VEL_CAMION_KMH * 60
        return {"fase": 1, "titulo": "A bordo, rumbo al campus",
                "detalle": f"{r.camion} · llega al campus en {minutos(eta)}"}


# =====================================================================
# Widgets reutilizables
# =====================================================================
def tarjeta(master, color=CARD, **kw):
    borde = 1 if color == CARD else 0
    return ctk.CTkFrame(master, fg_color=color, corner_radius=16,
                        border_width=borde, border_color=BORDER, **kw)


def boton(master, texto, cmd, tipo="primario", **kw):
    estilos = {
        "primario": dict(fg_color=YELLOW, hover_color=YELLOW_H, text_color=NAVY),
        "oscuro": dict(fg_color=NAVY, hover_color=NAVY2, text_color="white"),
        "borde": dict(fg_color=CARD, hover_color="#EEF0EA", text_color=NAVY,
                      border_width=1, border_color=NAVY),
        "peligro": dict(fg_color=CARD, hover_color="#FDECEA", text_color=RED,
                        border_width=1, border_color=RED),
    }
    return ctk.CTkButton(master, text=texto, command=cmd, height=kw.pop("height", 42),
                         corner_radius=12, font=F["btn"], **estilos[tipo], **kw)


def kpi(master, titulo, valor="—", nota=""):
    t = tarjeta(master)
    ctk.CTkLabel(t, text=titulo, text_color=MUTED, font=F["sm"]).pack(anchor="w", padx=16, pady=(14, 0))
    v = ctk.CTkLabel(t, text=valor, text_color=NAVY, font=F["num"])
    v.pack(anchor="w", padx=16)
    n = ctk.CTkLabel(t, text=nota, text_color=MUTED, font=F["xs"])
    n.pack(anchor="w", padx=16, pady=(0, 12))
    return t, v, n


def fila_grid(master, n, **pack):
    f = ctk.CTkFrame(master, fg_color="transparent")
    f.pack(fill="x", **pack)
    for i in range(n):
        f.grid_columnconfigure(i, weight=1, uniform="col")
    return f


def segmentado(master, valores, cmd=None):
    s = ctk.CTkSegmentedButton(master, values=valores, command=cmd, height=40, font=F["sm"],
                               fg_color="#E3E5DE", selected_color=YELLOW, selected_hover_color=YELLOW_H,
                               unselected_color="#E3E5DE", unselected_hover_color="#D6D9D0",
                               text_color=NAVY, text_color_disabled=MUTED)
    return s


def selector(master, valores, cmd=None, **kw):
    return ctk.CTkOptionMenu(master, values=valores, command=cmd, height=40, corner_radius=10,
                             fg_color=CARD, button_color="#E3E5DE", button_hover_color="#D6D9D0",
                             text_color=NAVY, dropdown_fg_color=CARD, dropdown_text_color=NAVY,
                             dropdown_hover_color="#EEF0EA", font=F["p"], dropdown_font=F["p"], **kw)


def entrada(master, placeholder=""):
    return ctk.CTkEntry(master, placeholder_text=placeholder, height=40, corner_radius=10,
                        border_color="#D6D9D0", fg_color=CARD, text_color=NAVY, font=F["p"])


def tabla(master, columnas, anchos, alto=10):
    marco = tarjeta(master)
    tv = ttk.Treeview(marco, columns=columnas, show="headings", height=alto, style="App.Treeview")
    for c, w in zip(columnas, anchos):
        tv.heading(c, text=c, anchor="w")
        tv.column(c, width=w, minwidth=40, anchor="w", stretch=True)
    sb = ctk.CTkScrollbar(marco, command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    tv.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=10)
    sb.pack(side="right", fill="y", padx=4, pady=10)
    return marco, tv


class MapaWidget(ctk.CTkFrame):
    """Mapa real con tkintermapview (OpenStreetMap). Si no está instalado,
    dibuja un mapa simplificado en un Canvas con la misma interfaz."""

    def __init__(self, master, alto=420, **kw):
        super().__init__(master, fg_color=CARD, corner_radius=16, border_width=1, border_color=BORDER, **kw)
        self._cb = None
        if HAS_MAP:
            self.m = tkintermapview.TkinterMapView(self, corner_radius=14, height=alto)
            self.m.pack(fill="both", expand=True, padx=2, pady=2)
            self.m.set_position(*CAMPUS)
            self.m.set_zoom(13)
            self.m.add_left_click_map_command(lambda c: self._cb and self._cb(c[0], c[1]))
        else:
            self.objs = []
            self.bbox = (21.06, 21.21, -101.78, -101.60)  # lat_min, lat_max, lon_min, lon_max
            self.cv = tk.Canvas(self, bg="#E6E9E0", highlightthickness=0, height=alto)
            self.cv.pack(fill="both", expand=True, padx=8, pady=8)
            self.cv.bind("<Configure>", lambda e: self._redibujar())
            self.cv.bind("<Button-1>", self._clic_canvas)

    # --- canvas de respaldo ---
    def _xy(self, lat, lon):
        w, h = max(self.cv.winfo_width(), 50), max(self.cv.winfo_height(), 50)
        la0, la1, lo0, lo1 = self.bbox
        return (lon - lo0) / (lo1 - lo0) * w, (la1 - lat) / (la1 - la0) * h

    def _clic_canvas(self, e):
        if not self._cb:
            return
        w, h = max(self.cv.winfo_width(), 50), max(self.cv.winfo_height(), 50)
        la0, la1, lo0, lo1 = self.bbox
        self._cb(la1 - e.y / h * (la1 - la0), lo0 + e.x / w * (lo1 - lo0))

    def _redibujar(self):
        self.cv.delete("all")
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        for x in range(0, w, 70):
            self.cv.create_line(x, 0, x + 30, h, fill="white", width=6)
        for y in range(0, h, 80):
            self.cv.create_line(0, y, w, y - 20, fill="white", width=8)
        self.cv.create_text(10, h - 10, anchor="sw", fill=MUTED, font=("TkDefaultFont", 9),
                            text="Mapa simplificado · instala tkintermapview para ver calles reales")
        for o in self.objs:
            self._pintar(o)

    def _pintar(self, o):
        if o["tipo"] == "ruta":
            pts = [c for p in o["pts"] for c in self._xy(*p)]
            o["ids"] = [self.cv.create_line(*pts, fill=o["color"], width=o["ancho"], capstyle="round")]
        else:
            x, y = self._xy(*o["pos"])
            r = o["r"]
            o["ids"] = [self.cv.create_oval(x - r, y - r, x + r, y + r, fill=o["color"], outline="white", width=2)]
            if o["texto"]:
                o["ids"].append(self.cv.create_text(x + r + 4, y, anchor="w", text=o["texto"],
                                                    fill=NAVY, font=("TkDefaultFont", 10, "bold")))

    # --- interfaz común ---
    def al_clic(self, cb):
        self._cb = cb

    def marcador(self, lat, lon, texto="", color=BLUE, grande=False):
        if HAS_MAP:
            return self.m.set_marker(lat, lon, text=texto, marker_color_circle="white",
                                     marker_color_outside=color, text_color=NAVY,
                                     font=("Segoe UI", 11, "bold"))
        o = {"tipo": "marca", "pos": (lat, lon), "texto": texto, "color": color,
             "r": 9 if grande else 6, "ids": []}
        self.objs.append(o)
        self._pintar(o)
        return o

    def mover(self, h, lat, lon):
        if h is None:
            return
        if HAS_MAP:
            h.set_position(lat, lon)
            return
        h["pos"] = (lat, lon)
        for i in h["ids"]:
            self.cv.delete(i)
        self._pintar(h)

    def borrar(self, h):
        if h is None:
            return
        if HAS_MAP:
            h.delete()
            return
        for i in h["ids"]:
            self.cv.delete(i)
        if h in self.objs:
            self.objs.remove(h)

    def ruta(self, puntos, color=BLUE, ancho=4):
        if len(puntos) < 2:
            return None
        if HAS_MAP:
            return self.m.set_path(puntos, color=color, width=ancho)
        o = {"tipo": "ruta", "pts": puntos, "color": color, "ancho": ancho, "ids": []}
        self.objs.insert(0, o)
        self._redibujar()
        return o

    def limpiar(self):
        if HAS_MAP:
            self.m.delete_all_marker()
            self.m.delete_all_path()
        else:
            self.objs = []
            self._redibujar()

    def ajustar(self, puntos):
        if not HAS_MAP or len(puntos) < 2:
            return
        lats = [p[0] for p in puntos]
        lons = [p[1] for p in puntos]
        m = 0.006
        try:
            self.m.fit_bounding_box((max(lats) + m, min(lons) - m), (min(lats) - m, max(lons) + m))
        except Exception:
            self.m.set_position(*CAMPUS)


# =====================================================================
# Páginas
# =====================================================================
class Pagina(ctk.CTkFrame):
    scroll = True

    def __init__(self, app, master):
        super().__init__(master, fg_color=BG, corner_radius=0)
        self.app = app
        if self.scroll:
            self.cuerpo = ctk.CTkScrollableFrame(self, fg_color=BG, corner_radius=0)
        else:
            self.cuerpo = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.cuerpo.pack(fill="both", expand=True)
        self.construir()

    def encabezado(self, seccion, titulo, sub=None):
        f = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        f.pack(fill="x", padx=28, pady=(22, 10))
        if seccion:
            ctk.CTkLabel(f, text=seccion.upper(), text_color=MUTED, font=F["eti"]).pack(anchor="w")
        ctk.CTkLabel(f, text=titulo, text_color=NAVY, font=F["h1"]).pack(anchor="w")
        if sub:
            ctk.CTkLabel(f, text=sub, text_color=MUTED, font=F["p"], wraplength=850,
                         justify="left").pack(anchor="w", pady=(2, 0))
        return f

    def construir(self):
        pass

    def refrescar(self):
        pass


# ---------------------------------------------------------------------
class Inicio(Pagina):
    def construir(self):
        app = self.app
        if app.rol == "padre":
            a = app.alumno
            self.encabezado(None, f"Hola, {(a['tutor'].split() or ['familia'])[0]}",
                            f"Así va el transporte de {a['alumno']} hoy.")
            t = tarjeta(self.cuerpo, NAVY)
            t.pack(fill="x", padx=28, pady=8)
            ctk.CTkLabel(t, text=a["alumno"], text_color="#C9D2DE", font=F["sm"]).pack(anchor="w", padx=22, pady=(18, 0))
            self.l_titulo = ctk.CTkLabel(t, text="", text_color="white", font=F["h1"])
            self.l_titulo.pack(anchor="w", padx=22)
            self.l_det = ctk.CTkLabel(t, text="", text_color="#C9D2DE", font=F["p"])
            self.l_det.pack(anchor="w", padx=22)
            self.barra = ctk.CTkProgressBar(t, height=10, progress_color=YELLOW, fg_color="#2C3D55")
            self.barra.pack(fill="x", padx=22, pady=(14, 6))
            ctk.CTkLabel(t, text="Avance del camión en su recorrido", text_color="#9FB0C6",
                         font=F["xs"]).pack(anchor="w", padx=22, pady=(0, 18))

            fila = fila_grid(self.cuerpo, 2, padx=28, pady=8)
            p = tarjeta(fila)
            p.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
            ctk.CTkLabel(p, text="Tu parada", text_color=MUTED, font=F["sm"]).pack(anchor="w", padx=18, pady=(16, 0))
            ctk.CTkLabel(p, text=f"{a['calle']}, {a['colonia']}", text_color=NAVY, font=F["h3"],
                         wraplength=380, justify="left").pack(anchor="w", padx=18)
            ctk.CTkLabel(p, text=f"Parada {a['orden'] or '—'} · Ruta {a['ruta'] or '—'} · turno {a['turno'].lower()}",
                         text_color=MUTED, font=F["sm"]).pack(anchor="w", padx=18, pady=(2, 12))
            boton(p, "Ver el camión en el mapa", lambda: app.ir("Seguimiento simulado"), "oscuro").pack(
                anchor="w", padx=18, pady=(0, 18))

            g = tarjeta(fila)
            g.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
            ctk.CTkLabel(g, text=f"Mensualidad · {mes_actual()}", text_color=MUTED, font=F["sm"]).pack(anchor="w", padx=18, pady=(16, 0))
            self.l_pago = ctk.CTkLabel(g, text="", font=F["h3"])
            self.l_pago.pack(anchor="w", padx=18)
            self.l_pago2 = ctk.CTkLabel(g, text="", text_color=MUTED, font=F["sm"])
            self.l_pago2.pack(anchor="w", padx=18, pady=(2, 12))
            boton(g, "Ir a pagos", lambda: app.ir("Pagos"), "borde").pack(anchor="w", padx=18, pady=(0, 18))
        else:
            self.encabezado(None, "Panel de la escuela",
                            f"{CAMPUS_NOMBRE} · camiones escolares · simulación")
            fila = fila_grid(self.cuerpo, 4, padx=28, pady=8)
            self.k = {}
            for i, (k, t) in enumerate([("camiones", "Camiones en servicio"), ("alumnos", "Alumnos inscritos"),
                                        ("bordo", "Alumnos a bordo ahora"), ("pend", "Pagos pendientes del mes")]):
                card, v, n = kpi(fila, t)
                card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0 if i == 3 else 6))
                self.k[k] = (v, n)
            ctk.CTkLabel(self.cuerpo, text="Camiones ahora", text_color=NAVY, font=F["h3"]).pack(anchor="w", padx=28, pady=(14, 4))
            self.lista = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
            self.lista.pack(fill="x", padx=28, pady=(0, 20))

    def refrescar(self):
        if self.app.rol != "padre":
            for w in self.lista.winfo_children():
                w.destroy()
            self.filas = {}
            for c, r in self.app.sim.rutas.items():
                t = tarjeta(self.lista)
                t.pack(fill="x", pady=4)
                t.grid_columnconfigure(1, weight=1)
                ctk.CTkLabel(t, text=f"  {c}  ", fg_color=r.color, corner_radius=8, text_color="white",
                             font=F["btn"]).grid(row=0, column=0, rowspan=2, padx=16, pady=14)
                ctk.CTkLabel(t, text=f"{r.camion} · {len(r.paradas)} alumnos · {r.km:.1f} km · {r.turno}",
                             text_color=NAVY, font=F["h4"]).grid(row=0, column=1, sticky="w", pady=(12, 0))
                sig = ctk.CTkLabel(t, text="", text_color=MUTED, font=F["sm"])
                sig.grid(row=1, column=1, sticky="w", pady=(0, 12))
                b = ctk.CTkProgressBar(t, width=200, height=8, progress_color=r.color, fg_color="#E3E5DE")
                b.grid(row=0, column=2, rowspan=2, padx=18)
                self.filas[c] = (sig, b)
        self.tick()

    def tick(self):
        app, sim, datos = self.app, self.app.sim, self.app.datos
        if app.rol == "padre":
            a = app.alumno
            e = sim.estado_alumno(a)
            self.l_titulo.configure(text=e["titulo"])
            self.l_det.configure(text=e["detalle"])
            self.barra.set(sim.progreso(a["ruta"]) if a["ruta"] in sim.rutas else 0)
            cuota = datos.cuota(a, "Padre")
            if datos.al_corriente(a["id"]):
                self.l_pago.configure(text="Al corriente", text_color=GREEN)
                self.l_pago2.configure(text="El servicio de este mes está cubierto.")
            elif cuota == 0:
                self.l_pago.configure(text="Lo cubre la escuela", text_color=NAVY)
                self.l_pago2.configure(text="Pendiente de pago por parte de la escuela.")
            else:
                falta = max(0, cuota - datos.pagado(a["id"], pagador="Padre"))
                self.l_pago.configure(text=f"Pendiente: {dinero(falta)}" if falta else "Tu parte está pagada",
                                      text_color=RED if falta else GREEN)
                self.l_pago2.configure(text=f"Plan: {a['pagador'].lower()} · tu parte {dinero(cuota)}")
        else:
            n_al = len(datos.alumnos)
            bordo = sum(sim.a_bordo(c) for c in sim.rutas)
            pend = sum(1 for a in datos.alumnos if not datos.al_corriente(a["id"]))
            self.k["camiones"][0].configure(text=str(len(sim.rutas)))
            self.k["camiones"][1].configure(text=f"Capacidad {CAPACIDAD_CAMION} por unidad")
            self.k["alumnos"][0].configure(text=str(n_al))
            self.k["bordo"][0].configure(text=str(bordo))
            self.k["pend"][0].configure(text=str(pend), text_color=RED if pend else GREEN)
            self.k["pend"][1].configure(text=f"de {n_al} alumnos")
            for c, (sig, b) in getattr(self, "filas", {}).items():
                if c in sim.rutas:
                    sig.configure(text=f"{sim.siguiente(c)} · {sim.a_bordo(c)} a bordo")
                    b.set(sim.progreso(c))


# ---------------------------------------------------------------------
class Seguimiento(Pagina):
    scroll = False

    def construir(self):
        self.encabezado("Simulación", "Seguimiento de camiones",
                        "Ubicación simulada. En producción cada camión manda su GPS (celular del chofer o rastreador) cada pocos segundos.")
        cont = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        cont.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        cont.grid_columnconfigure(0, weight=1)
        cont.grid_rowconfigure(0, weight=1)
        self.mapa = MapaWidget(cont)
        self.mapa.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        self.lista = ctk.CTkScrollableFrame(cont, width=300, fg_color="transparent")
        self.lista.grid(row=0, column=1, sticky="ns")
        self.buses, self.cards = {}, {}

    def visibles(self):
        r = self.app.sim.rutas
        if self.app.rol == "padre":
            c = self.app.alumno.get("ruta")
            return {c: r[c]} if c in r else {}
        return r

    def refrescar(self):
        self.mapa.limpiar()
        for w in self.lista.winfo_children():
            w.destroy()
        self.buses, self.cards = {}, {}
        sim, padre = self.app.sim, self.app.rol == "padre"
        self.mapa.marcador(*CAMPUS, texto=CAMPUS_NOMBRE, color=NAVY, grande=True)
        todos = [CAMPUS]
        if not self.visibles():
            ctk.CTkLabel(self.lista, text="Sin rutas asignadas todavía.", text_color=MUTED, font=F["p"]).pack(pady=20)
        for c, r in self.visibles().items():
            if not padre:
                self.mapa.ruta(r.puntos, r.color, 5)
            for i, p in enumerate(r.paradas):
                mio = padre and p["id"] == self.app.alumno["id"]
                if padre and not mio:
                    continue  # privacidad: un padre solo ve su propia parada
                self.mapa.marcador(num(p["lat"]), num(p["lon"]),
                                   texto="Tu parada" if mio else f"{i + 1}", color=r.color)
            self.buses[c] = self.mapa.marcador(*sim.posicion(c), texto=r.camion, color=YELLOW, grande=True)
            todos += ([(num(self.app.alumno["lat"]), num(self.app.alumno["lon"])), sim.posicion(c)] if padre else r.puntos)

            t = tarjeta(self.lista)
            t.pack(fill="x", pady=5)
            top = ctk.CTkFrame(t, fg_color="transparent")
            top.pack(fill="x", padx=14, pady=(12, 0))
            ctk.CTkLabel(top, text=f" {c} ", fg_color=r.color, corner_radius=6, text_color="white",
                         font=F["sm"]).pack(side="left")
            ctk.CTkLabel(top, text=f"  {r.camion}", text_color=NAVY, font=F["h4"]).pack(side="left")
            sig = ctk.CTkLabel(t, text="", text_color=MUTED, font=F["xs"], wraplength=260, justify="left")
            sig.pack(anchor="w", padx=14, pady=(4, 0))
            bordo = ctk.CTkLabel(t, text="", text_color=NAVY, font=F["xs"])
            bordo.pack(anchor="w", padx=14)
            b = ctk.CTkProgressBar(t, height=8, progress_color=r.color, fg_color="#E3E5DE")
            b.pack(fill="x", padx=14, pady=(6, 14))
            self.cards[c] = (sig, bordo, b)
        self.mapa.ajustar(todos)
        self.tick()

    def tick(self):
        sim = self.app.sim
        for c, h in self.buses.items():
            if c in sim.rutas:
                self.mapa.mover(h, *sim.posicion(c))
                sig, bordo, b = self.cards[c]
                if self.app.rol == "padre":
                    e = sim.estado_alumno(self.app.alumno)
                    sig.configure(text=e["titulo"])
                    bordo.configure(text=e["detalle"])
                else:
                    sig.configure(text=sim.siguiente(c))
                    bordo.configure(text=f"{sim.a_bordo(c)} de {len(sim.rutas[c].paradas)} alumnos a bordo")
                b.set(sim.progreso(c))


# ---------------------------------------------------------------------
class MiHijo(Pagina):
    def construir(self):
        padre = self.app.rol == "padre"
        self.encabezado("Alumno" if padre else "Escuela", "Mi hijo" if padre else "Alumnos",
                        "Parada, camión y avisos del día." if padre else "Consulta la parada, el camión y los avisos de cada alumno.")
        if not padre:
            self.opciones = {f"{a['alumno']} (ID {a['id']})": a["id"] for a in self.app.datos.alumnos}
            s = selector(self.cuerpo, list(self.opciones) or ["Sin alumnos"], self._elegir, width=360)
            s.pack(anchor="w", padx=28, pady=(0, 8))
            self.sel_id = next(iter(self.opciones.values()), None)
        else:
            self.sel_id = self.app.alumno["id"]

        fila = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        fila.pack(fill="x", padx=28, pady=6)
        fila.grid_columnconfigure(0, weight=3, uniform="m")
        fila.grid_columnconfigure(1, weight=2, uniform="m")
        self.info = tarjeta(fila)
        self.info.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.est = tarjeta(fila, NAVY)
        self.est.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        ctk.CTkLabel(self.est, text="Estado ahora", text_color="#C9D2DE", font=F["sm"]).pack(anchor="w", padx=20, pady=(18, 0))
        self.l_t = ctk.CTkLabel(self.est, text="", text_color="white", font=F["h2"], wraplength=320, justify="left")
        self.l_t.pack(anchor="w", padx=20)
        self.l_d = ctk.CTkLabel(self.est, text="", text_color="#C9D2DE", font=F["sm"], wraplength=320, justify="left")
        self.l_d.pack(anchor="w", padx=20, pady=(0, 12))
        self.pasos = []
        for txt in ["Esperando en la parada", "A bordo", "Llegó al campus"]:
            f = ctk.CTkFrame(self.est, fg_color="transparent")
            f.pack(anchor="w", padx=20, pady=3)
            dot = ctk.CTkLabel(f, text="", width=16, height=16, corner_radius=8, fg_color="#2C3D55")
            dot.pack(side="left")
            lab = ctk.CTkLabel(f, text="  " + txt, text_color="#9FB0C6", font=F["p"])
            lab.pack(side="left")
            self.pasos.append((dot, lab))
        ctk.CTkFrame(self.est, fg_color="transparent", height=14).pack()

        ctk.CTkLabel(self.cuerpo, text="Avisos del camión", text_color=NAVY, font=F["h3"]).pack(anchor="w", padx=28, pady=(16, 4))
        self.avisos = ctk.CTkTextbox(self.cuerpo, height=200, corner_radius=16, fg_color=CARD, border_width=1,
                                     border_color=BORDER, text_color=NAVY, font=F["p"])
        self.avisos.pack(fill="x", padx=28, pady=(0, 24))

    def _elegir(self, valor):
        self.sel_id = self.opciones.get(valor)
        self.refrescar()

    def refrescar(self):
        for w in self.info.winfo_children():
            w.destroy()
        a = self.app.datos.por_id(self.sel_id) if self.sel_id else None
        if not a:
            ctk.CTkLabel(self.info, text="Sin alumno seleccionado", text_color=MUTED, font=F["p"]).pack(padx=20, pady=20)
            return
        ctk.CTkLabel(self.info, text=a["alumno"], text_color=NAVY, font=F["h2"]).pack(anchor="w", padx=20, pady=(18, 8))
        r = self.app.sim.rutas.get(a["ruta"])
        datos = [("Tutor", a["tutor"]), ("Teléfono", a["telefono"]), ("Grado y turno", f"{a['grado']} · {a['turno']}"),
                 ("Parada (domicilio)", f"{a['calle']}, {a['colonia']}, C.P. {a['cp']}"),
                 ("Ruta y camión", f"Ruta {a['ruta']} · {r.camion} · parada {a['orden']} de {len(r.paradas)}" if r else "Sin asignar"),
                 ("Quién paga", a["pagador"])]
        g = ctk.CTkFrame(self.info, fg_color="transparent")
        g.pack(fill="x", padx=20, pady=(0, 18))
        g.grid_columnconfigure(1, weight=1)
        for i, (k, v) in enumerate(datos):
            ctk.CTkLabel(g, text=k, text_color=MUTED, font=F["sm"]).grid(row=i, column=0, sticky="nw", pady=4, padx=(0, 18))
            ctk.CTkLabel(g, text=v, text_color=NAVY, font=F["p"], wraplength=420, justify="left").grid(row=i, column=1, sticky="w", pady=4)
        self.tick()

    def tick(self):
        a = self.app.datos.por_id(self.sel_id) if self.sel_id else None
        if not a:
            return
        e = self.app.sim.estado_alumno(a)
        self.l_t.configure(text=e["titulo"])
        self.l_d.configure(text=e["detalle"])
        for i, (dot, lab) in enumerate(self.pasos):
            hecho = e["fase"] >= i
            dot.configure(fg_color=YELLOW if hecho else "#2C3D55")
            lab.configure(text_color="white" if e["fase"] == i else ("#C9D2DE" if hecho else "#9FB0C6"))
        lineas = []
        for ev in self.app.sim.eventos:
            if ev["ruta"] != a["ruta"]:
                continue
            txt = f"{a['alumno'].split()[0]} abordó el camión" if ev["alumno_id"] == a["id"] else ev["texto"]
            lineas.append(f"{ev['hora']}   {txt}")
            if len(lineas) >= 30:
                break
        nuevo = "\n".join(lineas) or "Aún no hay avisos de este camión."
        if nuevo != self.avisos.get("1.0", "end").strip():
            self.avisos.configure(state="normal")
            self.avisos.delete("1.0", "end")
            self.avisos.insert("1.0", nuevo)
            self.avisos.configure(state="disabled")


# ---------------------------------------------------------------------
class Registro(Pagina):
    scroll = False

    def construir(self):
        self.encabezado("Sección 2", "Registrar un domicilio",
                        "El domicilio es la parada donde el camión recoge al alumno. Busca la dirección o haz clic en el mapa.")
        cont = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        cont.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        cont.grid_columnconfigure(0, weight=2, uniform="r")
        cont.grid_columnconfigure(1, weight=3, uniform="r")
        cont.grid_rowconfigure(0, weight=1)

        form = tarjeta(cont)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        form.grid_columnconfigure((0, 1), weight=1, uniform="f")
        self.e = {}

        def campo(fila, col, clave, etiqueta, ph="", span=1):
            ctk.CTkLabel(form, text=etiqueta, text_color=NAVY, font=F["sm"]).grid(
                row=fila * 2, column=col, columnspan=span, sticky="w", padx=16, pady=(10 if fila else 16, 2))
            w = entrada(form, ph)
            w.grid(row=fila * 2 + 1, column=col, columnspan=span, sticky="ew", padx=16)
            self.e[clave] = w

        campo(0, 0, "alumno", "Nombre del alumno", "Nombre y apellidos", 2)
        campo(1, 0, "tutor", "Padre, madre o tutor", "Nombre completo")
        campo(1, 1, "telefono", "Teléfono", "477 ...")
        campo(2, 0, "grado", "Grado y grupo", "Ej. 3° B")
        ctk.CTkLabel(form, text="Turno", text_color=NAVY, font=F["sm"]).grid(row=4, column=1, sticky="w", padx=16, pady=(10, 2))
        self.turno = segmentado(form, TURNOS)
        self.turno.set(TURNOS[0])
        self.turno.grid(row=5, column=1, sticky="ew", padx=16)
        campo(3, 0, "calle", "Calle y número", "Ej. Blvd. Campestre 1234", 2)
        campo(4, 0, "colonia", "Colonia", "Colonia")
        campo(4, 1, "cp", "C.P.", "37000")
        ctk.CTkLabel(form, text="¿Quién paga el servicio?", text_color=NAVY, font=F["sm"]).grid(
            row=10, column=0, columnspan=2, sticky="w", padx=16, pady=(10, 2))
        self.pagador = segmentado(form, PAGADORES)
        self.pagador.set("Padre")
        self.pagador.grid(row=11, column=0, columnspan=2, sticky="ew", padx=16)
        self.l_coord = ctk.CTkLabel(form, text="Ubicación: sin marcar", text_color=MUTED, font=F["xs"])
        self.l_coord.grid(row=12, column=0, columnspan=2, sticky="w", padx=16, pady=(10, 0))
        boton(form, "Buscar dirección en el mapa", self._geocodificar, "borde").grid(
            row=13, column=0, columnspan=2, sticky="ew", padx=16, pady=(8, 6))
        boton(form, "Guardar domicilio", self._guardar).grid(
            row=14, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 16))

        self.mapa = MapaWidget(cont)
        self.mapa.grid(row=0, column=1, sticky="nsew")
        self.mapa.al_clic(self._poner_pin)
        self.pin, self.pos = None, None

    def refrescar(self):
        self.mapa.limpiar()
        self.mapa.marcador(*CAMPUS, texto=CAMPUS_NOMBRE, color=NAVY, grande=True)
        self.pin = None
        if self.pos:
            self._poner_pin(*self.pos)

    def _poner_pin(self, lat, lon):
        self.mapa.borrar(self.pin)
        self.pin = self.mapa.marcador(lat, lon, texto="Domicilio", color=BLUE, grande=True)
        self.pos = (lat, lon)
        self.l_coord.configure(text=f"Ubicación: {lat:.5f}, {lon:.5f} · {haversine(self.pos, CAMPUS):.1f} km al campus",
                               text_color=GREEN)
        if HAS_MAP:
            self.mapa.m.set_position(lat, lon)

    def _geocodificar(self):
        partes = [self.e["calle"].get(), self.e["colonia"].get(), self.e["cp"].get()]
        if not any(p.strip() for p in partes):
            messagebox.showinfo("Falta la dirección", "Escribe la calle y la colonia primero.")
            return
        if not HAS_REQ:
            messagebox.showinfo("Sin conexión", "Instala 'requests' para buscar direcciones, o haz clic en el mapa.")
            return
        q = ", ".join(p for p in partes if p.strip()) + ", León, Guanajuato, México"

        def trabajo():
            try:
                r = requests.get("https://nominatim.openstreetmap.org/search",
                                 params={"q": q, "format": "json", "limit": 1},
                                 headers={"User-Agent": USER_AGENT}, timeout=10)
                r.raise_for_status()
                res = r.json()
                if res:
                    lat, lon = float(res[0]["lat"]), float(res[0]["lon"])
                    self.after(0, lambda: self._poner_pin(lat, lon))
                else:
                    self.after(0, lambda: messagebox.showinfo(
                        "No encontrada", "No encontré la dirección. Haz clic en el mapa para marcarla."))
            except Exception as ex:
                msg = str(ex)
                self.after(0, lambda: messagebox.showwarning(
                    "Sin conexión", f"No se pudo buscar la dirección.\n{msg}\n\nHaz clic en el mapa para marcarla."))
        threading.Thread(target=trabajo, daemon=True).start()

    def _guardar(self):
        v = {k: w.get().strip() for k, w in self.e.items()}
        if not v["alumno"] or not v["tutor"]:
            messagebox.showwarning("Faltan datos", "Escribe el nombre del alumno y del tutor.")
            return
        if not self.pos:
            messagebox.showwarning("Falta la ubicación", "Marca el domicilio en el mapa (clic) o búscalo.")
            return
        v.update(turno=self.turno.get(), pagador=self.pagador.get(),
                 lat=f"{self.pos[0]:.6f}", lon=f"{self.pos[1]:.6f}")
        try:
            a = self.app.datos.agregar(v)
        except ValueError as error:
            messagebox.showwarning("Domicilio inválido", str(error))
            return
        self.app.sim.reiniciar()
        messagebox.showinfo("Domicilio guardado",
                            f"{a['alumno']} quedó en la ruta {a['ruta']}, parada {a['orden']}.\n"
                            "Las rutas se recalcularon automáticamente.")
        for w in self.e.values():
            w.delete(0, "end")
        self.pos = None
        self.l_coord.configure(text="Ubicación: sin marcar", text_color=MUTED)
        self.refrescar()


# ---------------------------------------------------------------------
class Domicilios(Pagina):
    scroll = False

    def construir(self):
        self.encabezado("Sección 3", "Domicilios y rutas (CSV)",
                        f"Las rutas se arman por turno y zona, con máximo {CAPACIDAD_CAMION} alumnos por camión.")
        barra = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        barra.pack(fill="x", padx=28, pady=(0, 8))
        boton(barra, "Importar CSV", self._importar, "borde", width=150).pack(side="left", padx=(0, 8))
        boton(barra, "Exportar CSV", self._exportar, "oscuro", width=150).pack(side="left", padx=(0, 8))
        boton(barra, "Regenerar rutas", self._regenerar, width=160).pack(side="left", padx=(0, 8))
        boton(barra, "Eliminar seleccionado", self._eliminar, "peligro", width=180).pack(side="left")
        self.buscar = entrada(barra, "Buscar alumno, colonia o ruta")
        self.buscar.pack(side="right", fill="x", expand=True, padx=(16, 0))
        self.buscar.bind("<KeyRelease>", lambda e: self._llenar())

        self.chips = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        self.chips.pack(fill="x", padx=28, pady=(0, 8))
        marco, self.tv = tabla(self.cuerpo, ["ID", "Alumno", "Tutor", "Turno", "Colonia", "Ruta", "Parada", "Paga"],
                               [50, 190, 170, 100, 170, 70, 70, 110], alto=16)
        marco.pack(fill="both", expand=True, padx=28, pady=(0, 22))

    def refrescar(self):
        for w in self.chips.winfo_children():
            w.destroy()
        for c, r in self.app.sim.rutas.items():
            ctk.CTkLabel(self.chips, text=f"  {c} · {len(r.paradas)} alumnos · {r.km:.1f} km  ",
                         fg_color=r.color, text_color="white", corner_radius=10, height=30,
                         font=F["sm"]).pack(side="left", padx=(0, 8))
        self._llenar()

    def _llenar(self):
        q = self.buscar.get().strip().lower()
        self.tv.delete(*self.tv.get_children())
        for a in sorted(self.app.datos.alumnos, key=lambda a: (a["ruta"], int(a["orden"] or 0))):
            fila = (a["id"], a["alumno"], a["tutor"], a["turno"], a["colonia"], a["ruta"], a["orden"], a["pagador"])
            if q and q not in " ".join(fila).lower():
                continue
            self.tv.insert("", "end", values=fila)

    def _cambio(self, msg=None):
        self.app.sim.reiniciar()
        self.refrescar()
        if msg:
            messagebox.showinfo("Listo", msg)

    def _importar(self):
        ruta = filedialog.askopenfilename(filetypes=[("CSV", "*.csv")])
        if ruta:
            try:
                n = self.app.datos.importar_csv(ruta)
                errores = self.app.datos.errores_importacion
                detalle = "\n".join(errores[:5])
                self._cambio(f"Se importaron {n} domicilios; rechazados: {len(errores)}.\n{detalle}")
            except Exception as ex:
                messagebox.showerror("Error al importar", str(ex))

    def _exportar(self):
        ruta = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="domicilios_rutas.csv",
                                            filetypes=[("CSV", "*.csv")])
        if ruta:
            self.app.datos.exportar_csv(ruta)
            messagebox.showinfo("Exportado", f"Archivo guardado en:\n{ruta}")

    def _regenerar(self):
        self.app.datos.generar_rutas()
        self._cambio("Rutas recalculadas.")

    def _eliminar(self):
        sel = self.tv.selection()
        if not sel:
            messagebox.showinfo("Eliminar", "Selecciona un alumno en la tabla.")
            return
        aid, nombre = self.tv.item(sel[0])["values"][:2]
        if messagebox.askyesno("Eliminar", f"¿Eliminar a {nombre}? Las rutas se recalculan."):
            self.app.datos.eliminar(aid)
            self._cambio()


# ---------------------------------------------------------------------
class Pagos(Pagina):
    scroll = True

    def construir(self):
        if self.app.rol == "padre":
            self._construir_padre()
        else:
            self._construir_escuela()

    # ---- vista del padre ----
    def _construir_padre(self):
        a = self.app.alumno
        self.encabezado("Servicio", "Pagos", f"Mensualidad del transporte de {a['alumno']}.")
        fila = fila_grid(self.cuerpo, 2, padx=28, pady=6)
        plan = tarjeta(fila, NAVY)
        plan.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        ctk.CTkLabel(plan, text="Tu plan", text_color="#C9D2DE", font=F["sm"]).pack(anchor="w", padx=20, pady=(18, 0))
        ctk.CTkLabel(plan, text=f"{dinero(PRECIO_MENSUAL)} / mes", text_color="white", font=F["h1"]).pack(anchor="w", padx=20)
        txt = {"Escuela": "La escuela cubre el 100% del servicio.",
               "Padre": "Tú cubres el 100% del servicio.",
               "Compartido": "Escuela y familia pagan 50% cada una."}[a["pagador"]]
        ctk.CTkLabel(plan, text=txt, text_color="#C9D2DE", font=F["p"]).pack(anchor="w", padx=20, pady=(0, 18))

        self.caja = tarjeta(fila)
        self.caja.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self.l_est = ctk.CTkLabel(self.caja, text="", font=F["h2"])
        self.l_est.pack(anchor="w", padx=20, pady=(18, 0))
        self.l_est2 = ctk.CTkLabel(self.caja, text="", text_color=MUTED, font=F["sm"])
        self.l_est2.pack(anchor="w", padx=20, pady=(0, 8))
        f = ctk.CTkFrame(self.caja, fg_color="transparent")
        f.pack(fill="x", padx=20, pady=(0, 18))
        self.metodo = selector(f, METODOS, width=170)
        self.metodo.pack(side="left")
        self.b_pagar = boton(f, "Pagar ahora", self._pagar_padre, width=150)
        self.b_pagar.pack(side="left", padx=10)
        ctk.CTkLabel(self.cuerpo, text="Pago simulado: aquí se conecta la pasarela (Mercado Pago, Stripe o Conekta).",
                     text_color=MUTED, font=F["xs"]).pack(anchor="w", padx=28, pady=(4, 0))
        ctk.CTkLabel(self.cuerpo, text="Historial", text_color=NAVY, font=F["h3"]).pack(anchor="w", padx=28, pady=(16, 4))
        marco, self.tv_hist = tabla(self.cuerpo, ["Fecha", "Mes", "Monto", "Pagó", "Método"], [120, 90, 120, 110, 130], 8)
        marco.pack(fill="x", padx=28, pady=(0, 24))

    def _pagar_padre(self):
        a, d = self.app.alumno, self.app.datos
        falta = d.cuota(a, "Padre") - d.pagado(a["id"], pagador="Padre")
        if falta <= 0:
            return
        if messagebox.askyesno("Confirmar pago", f"¿Pagar {dinero(falta)} con {self.metodo.get().lower()}?"):
            d.registrar_pago(a, falta, "Padre", self.metodo.get())
            messagebox.showinfo("Pago registrado", "¡Gracias! Tu pago quedó registrado.")
            self.refrescar()

    # ---- vista de la escuela ----
    def _construir_escuela(self):
        self.encabezado("Servicio", "Pagos y cobranza",
                        f"Cuota {dinero(PRECIO_MENSUAL)} por alumno al mes · la paga la escuela, el padre o ambos (50/50).")
        fila = fila_grid(self.cuerpo, 4, padx=28, pady=6)
        self.k = {}
        for i, (k, t) in enumerate([("esp", "Ingreso esperado del mes"), ("cob", "Cobrado"),
                                    ("pen", "Por cobrar"), ("pct", "Alumnos al corriente")]):
            card, v, n = kpi(fila, t)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0 if i == 3 else 6))
            self.k[k] = (v, n)

        cont = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        cont.pack(fill="x", padx=28, pady=10)
        cont.grid_columnconfigure(0, weight=1)
        marco, self.tv = tabla(cont, ["Alumno", "Paga", "Parte escuela", "Parte padre", "Pagado", "Estatus"],
                               [160, 95, 100, 100, 95, 95], 12)
        marco.grid(row=0, column=0, sticky="nsew", padx=(0, 14))

        form = tarjeta(cont, width=300)
        form.grid(row=0, column=1, sticky="ns")
        ctk.CTkLabel(form, text="Registrar pago", text_color=NAVY, font=F["h3"]).pack(anchor="w", padx=18, pady=(16, 8))
        self.f_alumno = selector(form, ["—"], self._sugerir, width=264)
        self.f_alumno.pack(padx=18, pady=4)
        self.f_quien = segmentado(form, ["Escuela", "Padre"], lambda v: self._sugerir())
        self.f_quien.set("Escuela")
        self.f_quien.pack(fill="x", padx=18, pady=4)
        self.f_monto = entrada(form, "Monto")
        self.f_monto.pack(fill="x", padx=18, pady=4)
        self.f_metodo = selector(form, METODOS, width=264)
        self.f_metodo.pack(padx=18, pady=4)
        boton(form, "Registrar pago", self._pagar_escuela).pack(fill="x", padx=18, pady=(10, 18))

        ctk.CTkLabel(self.cuerpo, text="Historial de pagos", text_color=NAVY, font=F["h3"]).pack(anchor="w", padx=28, pady=(10, 4))
        marco, self.tv_hist = tabla(self.cuerpo, ["Fecha", "Alumno", "Mes", "Monto", "Pagó", "Método"],
                                    [110, 200, 90, 110, 100, 120], 8)
        marco.pack(fill="x", padx=28, pady=(0, 24))

    def _sugerir(self, *_):
        a = self.app.datos.por_id(self.ops.get(self.f_alumno.get())) if hasattr(self, "ops") else None
        if not a:
            return
        quien = self.f_quien.get()
        falta = max(0.0, self.app.datos.cuota(a, quien) - self.app.datos.pagado(a["id"], pagador=quien))
        self.f_monto.delete(0, "end")
        self.f_monto.insert(0, f"{falta:.2f}")

    def _pagar_escuela(self):
        a = self.app.datos.por_id(self.ops.get(self.f_alumno.get()))
        monto = num(self.f_monto.get(), -1)
        if not a or monto <= 0:
            messagebox.showwarning("Datos incompletos", "Elige un alumno y escribe un monto mayor a 0.")
            return
        self.app.datos.registrar_pago(a, monto, self.f_quien.get(), self.f_metodo.get())
        self.refrescar()

    def refrescar(self):
        d = self.app.datos
        if self.app.rol == "padre":
            a = self.app.alumno
            cuota = d.cuota(a, "Padre")
            falta = max(0.0, cuota - d.pagado(a["id"], pagador="Padre"))
            if d.al_corriente(a["id"]):
                self.l_est.configure(text="Al corriente", text_color=GREEN)
                self.l_est2.configure(text=f"Servicio de {mes_actual()} cubierto.")
            elif cuota == 0:
                self.l_est.configure(text="Lo cubre la escuela", text_color=NAVY)
                self.l_est2.configure(text="No tienes nada que pagar este mes.")
            elif falta == 0:
                self.l_est.configure(text="Tu parte está pagada", text_color=GREEN)
                self.l_est2.configure(text="Falta la parte de la escuela.")
            else:
                self.l_est.configure(text=f"Pendiente: {dinero(falta)}", text_color=RED)
                self.l_est2.configure(text=f"Mensualidad de {mes_actual()}")
            self.b_pagar.configure(state="normal" if falta > 0 else "disabled")
            pagos = [p for p in d.pagos if p["alumno_id"] == a["id"]]
            self.tv_hist.delete(*self.tv_hist.get_children())
            for p in reversed(pagos):
                self.tv_hist.insert("", "end", values=(p["fecha"], p["mes"], dinero(num(p["monto"])), p["pagador"], p["metodo"]))
            return

        n = len(d.alumnos)
        esperado = n * PRECIO_MENSUAL
        cobrado = sum(d.pagado(a["id"]) for a in d.alumnos)
        al_dia = sum(1 for a in d.alumnos if d.al_corriente(a["id"]))
        self.k["esp"][0].configure(text=dinero(esperado))
        self.k["esp"][1].configure(text=f"{n} alumnos × {dinero(PRECIO_MENSUAL)}")
        self.k["cob"][0].configure(text=dinero(cobrado), text_color=GREEN)
        self.k["pen"][0].configure(text=dinero(max(0, esperado - cobrado)), text_color=RED)
        self.k["pct"][0].configure(text=f"{(al_dia / n * 100) if n else 0:.0f}%")
        self.k["pct"][1].configure(text=f"{al_dia} de {n}")

        self.tv.delete(*self.tv.get_children())
        for a in sorted(d.alumnos, key=lambda a: d.al_corriente(a["id"])):
            ok = d.al_corriente(a["id"])
            self.tv.insert("", "end", values=(a["alumno"], a["pagador"], dinero(d.cuota(a, "Escuela")),
                                              dinero(d.cuota(a, "Padre")), dinero(d.pagado(a["id"])),
                                              "Al corriente" if ok else "Pendiente"), tags=("ok" if ok else "pend",))
        self.tv.tag_configure("pend", foreground=RED)
        self.tv.tag_configure("ok", foreground=GREEN)

        self.ops = {f"{a['alumno']} (ID {a['id']})": a["id"] for a in d.alumnos}
        self.f_alumno.configure(values=list(self.ops) or ["—"])
        if self.f_alumno.get() not in self.ops and self.ops:
            self.f_alumno.set(next(iter(self.ops)))
        self._sugerir()

        self.tv_hist.delete(*self.tv_hist.get_children())
        for p in reversed(d.pagos[-100:]):
            self.tv_hist.insert("", "end", values=(p["fecha"], p["alumno"], p["mes"], dinero(num(p["monto"])),
                                                   p["pagador"], p["metodo"]))


# ---------------------------------------------------------------------
class Indicadores(Pagina):
    def construir(self):
        self.encabezado("Sección 4", "Indicadores del proyecto", "Se calculan con los domicilios, las rutas y los pagos registrados.")
        self.k = {}
        nombres = [("alumnos", "Alumnos inscritos"), ("camiones", "Camiones necesarios"),
                   ("ocup", "Ocupación promedio"), ("km", "Km por recorrido (prom.)"),
                   ("min", "Tiempo de recorrido (prom.)"), ("autos", "Autos: escenario máximo"),
                   ("ingreso", "Ingreso mensual esperado"), ("cob", "Cobranza del mes")]
        for fila_i in range(2):
            fila = fila_grid(self.cuerpo, 4, padx=28, pady=6)
            for j in range(4):
                k, t = nombres[fila_i * 4 + j]
                card, v, n = kpi(fila, t)
                card.grid(row=0, column=j, sticky="nsew", padx=(0 if j == 0 else 6, 0 if j == 3 else 6))
                self.k[k] = (v, n)
        g = fila_grid(self.cuerpo, 2, padx=28, pady=(10, 24))
        t1 = tarjeta(g)
        t1.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        ctk.CTkLabel(t1, text="Alumnos por camión vs. capacidad", text_color=NAVY, font=F["h4"]).pack(anchor="w", padx=18, pady=(14, 0))
        self.cv1 = tk.Canvas(t1, height=260, bg=CARD, highlightthickness=0)
        self.cv1.pack(fill="x", padx=14, pady=10)
        t2 = tarjeta(g)
        t2.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        ctk.CTkLabel(t2, text="¿Quién paga el servicio?", text_color=NAVY, font=F["h4"]).pack(anchor="w", padx=18, pady=(14, 0))
        self.cv2 = tk.Canvas(t2, height=260, bg=CARD, highlightthickness=0)
        self.cv2.pack(fill="x", padx=14, pady=10)
        self.cv1.bind("<Configure>", lambda e: self._graficas())
        self.cv2.bind("<Configure>", lambda e: self._graficas())

    def refrescar(self):
        d, rutas = self.app.datos, self.app.sim.rutas
        n = len(d.alumnos)
        nr = len(rutas)
        asignados = sum(len(r.paradas) for r in rutas.values())
        ocup = (asignados / (nr * CAPACIDAD_CAMION) * 100) if nr else 0
        km_prom = (sum(r.km for r in rutas.values()) / nr) if nr else 0
        cobrado = sum(d.pagado(a["id"]) for a in d.alumnos)
        esperado = n * PRECIO_MENSUAL
        self.k["alumnos"][0].configure(text=str(n))
        self.k["camiones"][0].configure(text=str(nr))
        self.k["camiones"][1].configure(text=f"{CAPACIDAD_CAMION} lugares c/u")
        self.k["ocup"][0].configure(text=f"{ocup:.0f}%")
        self.k["km"][0].configure(text=f"{km_prom:.1f} km")
        self.k["km"][1].configure(text="línea recta entre paradas")
        self.k["min"][0].configure(text=minutos(km_prom / VEL_CAMION_KMH * 60))
        max_min = max((r.km / VEL_CAMION_KMH * 60 for r in rutas.values()), default=0)
        self.k["min"][1].configure(text=f"Máx. ≈ {max_min:.0f} min\nSin tráfico ni recogidas",
                                    text_color=RED if max_min > 45 else MUTED)
        self.k["autos"][0].configure(text=f"Hasta {asignados}")
        self.k["autos"][1].configure(text="supone 1 auto/alumno; no medido")
        self.k["ingreso"][0].configure(text=dinero(esperado))
        self.k["cob"][0].configure(text=f"{(cobrado / esperado * 100) if esperado else 0:.0f}%")
        self.k["cob"][1].configure(text=f"{dinero(cobrado)} cobrado")
        self._graficas()

    def _graficas(self):
        rutas, d = self.app.sim.rutas, self.app.datos
        cv = self.cv1
        cv.delete("all")
        w, h = max(cv.winfo_width(), 200), 260
        if rutas:
            base, top, izq = h - 30, 20, 34
            ancho = (w - izq - 10) / len(rutas)
            ycap = base - (base - top) * 1.0
            for i in range(0, CAPACIDAD_CAMION + 1, 5):
                y = base - (base - top) * i / CAPACIDAD_CAMION
                cv.create_line(izq, y, w - 10, y, fill="#EEF0EA")
                cv.create_text(izq - 6, y, text=str(i), anchor="e", fill=MUTED, font=("TkDefaultFont", 9))
            cv.create_line(izq, ycap, w - 10, ycap, fill=RED, dash=(4, 3))
            cv.create_text(w - 12, ycap - 8, text="capacidad", anchor="e", fill=RED, font=("TkDefaultFont", 9))
            for i, (c, r) in enumerate(rutas.items()):
                x0 = izq + i * ancho + ancho * 0.2
                x1 = izq + (i + 1) * ancho - ancho * 0.2
                y = base - (base - top) * min(len(r.paradas), CAPACIDAD_CAMION) / CAPACIDAD_CAMION
                cv.create_rectangle(x0, y, x1, base, fill=r.color, outline="")
                cv.create_text((x0 + x1) / 2, y - 9, text=str(len(r.paradas)), fill=NAVY, font=("TkDefaultFont", 10, "bold"))
                cv.create_text((x0 + x1) / 2, base + 14, text=c, fill=NAVY, font=("TkDefaultFont", 10))

        cv = self.cv2
        cv.delete("all")
        w = max(cv.winfo_width(), 200)
        cuenta = {p: sum(1 for a in d.alumnos if a["pagador"] == p) for p in PAGADORES}
        total = sum(cuenta.values()) or 1
        colores = {"Escuela": NAVY, "Padre": YELLOW, "Compartido": BLUE}
        for i, p in enumerate(PAGADORES):
            y = 30 + i * 70
            frac = cuenta[p] / total
            cv.create_text(10, y, text=p, anchor="w", fill=NAVY, font=("TkDefaultFont", 11, "bold"))
            cv.create_text(w - 10, y, text=f"{cuenta[p]} ({frac * 100:.0f}%)", anchor="e", fill=MUTED, font=("TkDefaultFont", 10))
            cv.create_rectangle(10, y + 14, w - 10, y + 32, fill="#EEF0EA", outline="")
            if frac:
                cv.create_rectangle(10, y + 14, 10 + (w - 20) * frac, y + 32, fill=colores[p], outline="")


# ---------------------------------------------------------------------
class Mapas(Pagina):
    scroll = False

    def construir(self):
        self.encabezado("Sección 5", "Mapas y distancias (API)",
                        "Distancia en línea recta (fórmula de Haversine) o por calles reales con la API de OSRM (OpenStreetMap).")
        barra = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        barra.pack(fill="x", padx=28, pady=(0, 8))
        ctk.CTkLabel(barra, text="Ruta:", text_color=NAVY, font=F["p"]).pack(side="left", padx=(0, 8))
        self.sel = selector(barra, ["—"], lambda v: self._mostrar(), width=160)
        self.sel.pack(side="left")
        boton(barra, "Calcular por calles (API)", self._api, "oscuro", width=220).pack(side="left", padx=12)
        self.l_api = ctk.CTkLabel(barra, text="", text_color=MUTED, font=F["sm"])
        self.l_api.pack(side="left")

        cont = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        cont.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        cont.grid_columnconfigure(0, weight=3, uniform="m")
        cont.grid_columnconfigure(1, weight=2, uniform="m")
        cont.grid_rowconfigure(0, weight=1)
        self.mapa = MapaWidget(cont)
        self.mapa.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        der = ctk.CTkFrame(cont, fg_color="transparent")
        der.grid(row=0, column=1, sticky="nsew")
        k = fila_grid(der, 2, pady=(0, 10))
        c1, self.v_km, self.n_km = kpi(k, "Distancia total")
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        c2, self.v_min, self.n_min = kpi(k, "Tiempo estimado")
        c2.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        marco, self.tv = tabla(der, ["Parada", "Colonia", "Tramo km", "Acum. km", "Min"], [60, 140, 70, 70, 45], 14)
        marco.pack(fill="both", expand=True)

    def refrescar(self):
        cods = list(self.app.sim.rutas)
        self.sel.configure(values=cods or ["—"])
        if self.sel.get() not in cods and cods:
            self.sel.set(cods[0])
        self._mostrar()

    def _mostrar(self):
        r = self.app.sim.rutas.get(self.sel.get())
        self.mapa.limpiar()
        self.tv.delete(*self.tv.get_children())
        self.l_api.configure(text="")
        if not r:
            return
        self.mapa.ruta(r.puntos, r.color, 5)
        for i, p in enumerate(r.paradas):
            self.mapa.marcador(num(p["lat"]), num(p["lon"]), texto=str(i + 1), color=r.color)
        self.mapa.marcador(*CAMPUS, texto=CAMPUS_NOMBRE, color=NAVY, grande=True)
        self.mapa.ajustar(r.puntos)
        self.v_km.configure(text=f"{r.km:.1f} km")
        self.n_km.configure(text="línea recta (Haversine)")
        self.v_min.configure(text=minutos(r.km / VEL_CAMION_KMH * 60))
        self.n_min.configure(text=f"a {VEL_CAMION_KMH} km/h")
        nombres = [p["colonia"] for p in r.paradas] + [CAMPUS_NOMBRE]
        for i in range(len(r.puntos)):
            tramo = r.acum[i] - (r.acum[i - 1] if i else 0)
            etiqueta = str(i + 1) if i < len(r.paradas) else "Campus"
            self.tv.insert("", "end", values=(etiqueta, nombres[i], f"{tramo:.2f}", f"{r.acum[i]:.2f}",
                                              f"{r.acum[i] / VEL_CAMION_KMH * 60:.0f}"))

    def _api(self):
        r = self.app.sim.rutas.get(self.sel.get())
        if not r:
            return
        if not HAS_REQ:
            messagebox.showinfo("Falta requests", "Instala 'requests' para usar la API de rutas.")
            return
        self.l_api.configure(text="Consultando API…")
        coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in r.puntos)
        url = f"https://router.project-osrm.org/route/v1/driving/{coords}"

        def trabajo():
            try:
                response = requests.get(url, params={"overview": "full", "geometries": "geojson"},
                                        headers={"User-Agent": USER_AGENT}, timeout=15)
                response.raise_for_status()
                res = response.json()
                if res.get("code") != "Ok":
                    raise RuntimeError(res.get("message", "Respuesta inválida"))
                ruta = res["routes"][0]
                km, mins = ruta["distance"] / 1000, ruta["duration"] / 60
                geo = [(lat, lon) for lon, lat in ruta["geometry"]["coordinates"]]
                self.after(0, lambda: self._api_ok(r, km, mins, geo))
            except Exception as ex:
                msg = str(ex)
                self.after(0, lambda: self.l_api.configure(text=f"Sin respuesta de la API: {msg[:60]}"))
        threading.Thread(target=trabajo, daemon=True).start()

    def _api_ok(self, r, km, mins, geo):
        if self.sel.get() != r.codigo:
            return
        self.mapa.ruta(geo, NAVY, 3)
        self.v_km.configure(text=f"{km:.1f} km")
        self.n_km.configure(text=f"por calles (recta: {r.km:.1f} km)")
        self.v_min.configure(text=minutos(mins))
        self.n_min.configure(text="sin tráfico, según OSRM")
        self.l_api.configure(text="Listo · ruta real dibujada en azul marino")


# ---------------------------------------------------------------------
class Propuesta(Pagina):
    def construir(self):
        self.encabezado("Sección 1", "El problema y la propuesta")
        bloques = [
            ("EL PROBLEMA", "#FDE7E2", RED,
             "Queremos estudiar cómo organizar traslados compartidos de familias hacia un campus de León. "
             "La magnitud de las filas y los tiempos de espera aún requiere observaciones o encuestas reales."),
            ("LA PROPUESTA", "#FFF4D6", NAVY,
             "Un servicio de camiones escolares que pasa por cada alumno a su domicilio. Las rutas se arman solas "
             "agrupando domicilios por turno y zona. En este prototipo el recorrido y los avisos son simulados; "
             "no hay GPS real ni confirmación de que un alumno haya abordado."),
            ("CÓMO FUNCIONA", "#E7EEFF", BLUE,
             "1. La familia registra su domicilio (la parada).\n"
             "2. El sistema agrupa domicilios por turno y zona y asigna un camión a cada ruta.\n"
             "3. Un simulador mueve los camiones sobre segmentos en línea recta.\n"
             "4. La app muestra avisos simulados. La API de mapas permite consultar un recorrido por calles."),
            ("MODELO DE NEGOCIO", "#E6F4EA", GREEN,
             f"Cuota mensual por alumno ({dinero(PRECIO_MENSUAL)}, configurable). Tres esquemas: la escuela lo incluye "
             "en su colegiatura, el padre lo paga directo, o se comparte 50/50. Los pagos se registran en la app."),
            ("QUÉ VE CADA USUARIO", "#F1ECFF", "#5B21B6",
             "Padre: su hijo, su parada, el camión simulado, avisos y pagos de prueba. No se muestran los "
             "marcadores de otros alumnos. El selector de rol es una demostración, no una autenticación.\n"
             "Escuela: camiones, domicilios, rutas (CSV), cobranza e indicadores. Usar datos ficticios."),
        ]
        for tit, fondo, color, texto in bloques:
            t = ctk.CTkFrame(self.cuerpo, fg_color=fondo, corner_radius=16)
            t.pack(fill="x", padx=28, pady=6)
            ctk.CTkLabel(t, text=tit, text_color=color, font=F["eti"]).pack(anchor="w", padx=20, pady=(16, 2))
            ctk.CTkLabel(t, text=texto, text_color=NAVY, font=F["p"], wraplength=900, justify="left").pack(
                anchor="w", padx=20, pady=(0, 16))
        ctk.CTkFrame(self.cuerpo, fg_color="transparent", height=12).pack()


# =====================================================================
# Inicio de sesión
# =====================================================================
class AsistenteIA(Pagina):
    scroll = False
    SERVICIO = "TC1038-RutasEscolares-OpenRouter"
    CUENTA = "clave-personal"

    def construir(self):
        self.encabezado("Sección 6", "Asistente con IA",
                        "Haz una pregunta al modelo de OpenRouter. La clave permanece oculta.")
        caja = tarjeta(self.cuerpo)
        caja.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        ctk.CTkLabel(caja, text="Tu clave de OpenRouter", font=F["h4"], text_color=NAVY).pack(
            anchor="w", padx=22, pady=(20, 4))
        fila = ctk.CTkFrame(caja, fg_color="transparent")
        fila.pack(fill="x", padx=22)
        self.clave = ctk.CTkEntry(fila, show="*", width=600, height=40,
                                 fg_color=CARD, text_color=NAVY, border_color=BORDER, font=F["p"])
        self.clave.pack(side="left", fill="x", expand=True)
        boton(fila, "Guardar clave", self.guardar_clave, "borde", width=140).pack(side="left", padx=(10, 0))
        boton(fila, "Olvidar", self.olvidar_clave, "borde", width=90).pack(side="left", padx=(10, 0))
        self.aviso_clave = ctk.CTkLabel(caja, text="", text_color=MUTED, font=F["xs"])
        self.aviso_clave.pack(anchor="w", padx=22)
        self.cargar_clave()
        ctk.CTkLabel(caja, text="Escribe tu pregunta", font=F["h4"], text_color=NAVY).pack(
            anchor="w", padx=22, pady=(10, 4))
        self.pregunta = ctk.CTkTextbox(caja, height=100, fg_color="#F8F9F6", text_color=NAVY,
                                       border_width=1, border_color=BORDER, font=F["p"])
        self.pregunta.pack(fill="x", padx=22)
        self.enviar = boton(caja, "Preguntar a la IA", self.preguntar)
        self.enviar.pack(anchor="w", padx=22, pady=12)
        self.estado = ctk.CTkLabel(caja, text="Listo para preguntar", text_color=MUTED, font=F["sm"])
        self.estado.pack(anchor="w", padx=22)
        ctk.CTkLabel(caja, text="Respuesta", font=F["h4"], text_color=NAVY).pack(
            anchor="w", padx=22, pady=(8, 4))
        self.respuesta = ctk.CTkTextbox(caja, height=220, fg_color="#F8F9F6", text_color=NAVY,
                                        border_width=1, border_color=BORDER, font=F["p"])
        self.respuesta.pack(fill="both", expand=True, padx=22, pady=(0, 18))
        self.respuesta.configure(state="disabled")
        self.resultados = queue.Queue()

    def cargar_clave(self):
        if keyring is None:
            self.aviso_clave.configure(text="Para recordar la clave instala las dependencias del proyecto.")
            return
        try:
            valor = keyring.get_password(self.SERVICIO, self.CUENTA)
            if valor:
                self.clave.insert(0, valor)
                self.aviso_clave.configure(text="Clave recuperada del almacén de credenciales de este equipo.")
            else:
                self.aviso_clave.configure(text="Escríbela una vez y pulsa Guardar clave para recordarla en este equipo.")
        except Exception:
            self.aviso_clave.configure(text="Almacén de credenciales no disponible; puedes usar la clave durante esta sesión.")

    def guardar_clave(self):
        valor = self.clave.get().strip()
        if not valor:
            self.aviso_clave.configure(text="Primero escribe la clave.")
        elif keyring is None:
            self.aviso_clave.configure(text="Instala keyring con requirements.txt para recordarla.")
        else:
            try:
                keyring.set_password(self.SERVICIO, self.CUENTA, valor)
                self.aviso_clave.configure(text="Guardada en las credenciales de este equipo; no en el proyecto.")
            except Exception:
                self.aviso_clave.configure(text="No se pudo guardar en este equipo; puedes continuar sin guardarla.")

    def olvidar_clave(self):
        self.clave.delete(0, "end")
        if keyring is not None:
            try:
                keyring.delete_password(self.SERVICIO, self.CUENTA)
            except Exception:
                pass
        self.aviso_clave.configure(text="Clave eliminada del campo y del almacén disponible.")

    def escribir(self, texto):
        self.respuesta.configure(state="normal")
        self.respuesta.delete("1.0", "end")
        self.respuesta.insert("end", texto)
        self.respuesta.configure(state="disabled")

    def preguntar(self):
        clave, pregunta = self.clave.get().strip(), self.pregunta.get("1.0", "end").strip()
        if not clave or not pregunta:
            self.estado.configure(text="Escribe tu clave y una pregunta.")
            return
        self.enviar.configure(state="disabled")
        self.estado.configure(text="Consultando a la IA...")
        self.escribir("")

        def trabajo():
            try:
                self.resultados.put((True, consultar_openrouter(clave, pregunta)))
            except requests.exceptions.HTTPError as error:
                codigo = error.response.status_code if error.response is not None else "desconocido"
                self.resultados.put((False, f"OpenRouter devolvió HTTP {codigo}."))
            except requests.exceptions.Timeout:
                self.resultados.put((False, "Se agotó el tiempo de espera."))
            except Exception:
                self.resultados.put((False, "No se pudo obtener la respuesta. Revisa la conexión y vuelve a intentar."))
        threading.Thread(target=trabajo, daemon=True).start()
        self.after(150, self.revisar)

    def revisar(self):
        if not self.winfo_exists():
            return
        try:
            ok, texto = self.resultados.get_nowait()
        except queue.Empty:
            self.after(150, self.revisar)
            return
        self.escribir(texto)
        self.estado.configure(text="Consulta terminada" if ok else "Ocurrió un error")
        self.enviar.configure(state="normal")


class ClimaGraficas(Pagina):
    scroll = True

    def construir(self):
        self.encabezado("Datos externos", "Clima y gráficas",
                        "Pronóstico de León para hoy y mañana. Ayuda a planear el traslado; no mide tráfico.")
        panel = tarjeta(self.cuerpo)
        panel.pack(fill="x", padx=28, pady=(0, 12))
        barra = ctk.CTkFrame(panel, fg_color="transparent")
        barra.pack(fill="x", padx=18, pady=16)
        self.cargar = boton(barra, "Consultar API", self.consultar)
        self.cargar.pack(side="left")
        self.filtro = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(barra, text="Solo entrada escolar (06–09 h)", variable=self.filtro,
                        command=self.dibujar, fg_color=YELLOW, hover_color=YELLOW_H,
                        text_color=NAVY, font=F["sm"]).pack(side="left", padx=18)
        self.guardar = boton(barra, "Guardar gráficas PNG", self.guardar_png, "borde")
        self.guardar.pack(side="right")
        self.guardar.configure(state="disabled")
        self.estado = ctk.CTkLabel(panel, text="Pulsa Consultar API para cargar datos reales.",
                                   text_color=MUTED, font=F["sm"])
        self.estado.pack(anchor="w", padx=18, pady=(0, 14))
        self.zona = tarjeta(self.cuerpo)
        self.zona.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        self.registros = []
        self.resultados = queue.Queue()
        self.figura = None
        self.canvas = None

    def consultar(self):
        self.cargar.configure(state="disabled")
        self.estado.configure(text="Consultando Open-Meteo...")

        def trabajo():
            try:
                datos = fetch_data()
                from datetime import datetime
                nombre = f"clima_{datetime.now():%Y%m%d_%H%M%S}.csv"
                guardar_csv(datos, CARPETA_DATOS / nombre)
                self.resultados.put((True, datos, nombre))
            except Exception as error:
                self.resultados.put((False, None, str(error)))
        threading.Thread(target=trabajo, daemon=True).start()
        self.after(150, self.revisar)

    def revisar(self):
        if not self.winfo_exists():
            return
        try:
            ok, datos, mensaje = self.resultados.get_nowait()
        except queue.Empty:
            self.after(150, self.revisar)
            return
        self.cargar.configure(state="normal")
        if ok:
            self.registros = datos
            self.archivo = mensaje
            self.dibujar()
        else:
            self.estado.configure(text="No se pudo consultar o guardar los datos. Revisa Internet y vuelve a intentar.")

    def dibujar(self):
        if not self.registros:
            return
        filas = filtrar_horas(self.registros, self.filtro.get())
        if self.canvas is not None:
            self.canvas.get_tk_widget().destroy()
            self.figura.clear()
        self.figura = crear_figura(filas)
        self.canvas = FigureCanvasTkAgg(self.figura, master=self.zona)
        self.canvas.draw()
        self.canvas.get_tk_widget().pack(fill="both", expand=True, padx=14, pady=14)
        self.estado.configure(text=f"{len(filas)} horas visibles de {len(self.registros)} · CSV guardado: {self.archivo}")
        self.guardar.configure(state="normal")

    def guardar_png(self):
        from pathlib import Path
        from datetime import datetime
        ruta = Path(__file__).resolve().parent / "docs" / "evidencia_francisco"
        try:
            ruta.mkdir(parents=True, exist_ok=True)
            archivo = ruta / f"graficas_{datetime.now():%Y%m%d_%H%M%S}.png"
            self.figura.savefig(archivo, dpi=140)
            self.estado.configure(text=f"Gráficas guardadas en {archivo.name}; toma también captura de esta pantalla.")
        except OSError:
            self.estado.configure(text="No se pudieron guardar las gráficas.")


class Login(ctk.CTkFrame):
    def __init__(self, app):
        super().__init__(app, fg_color=BG, corner_radius=0)
        self.app = app
        t = tarjeta(self)
        t.place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(t, text="  RE  ", fg_color=YELLOW, corner_radius=12, text_color=NAVY,
                     font=F["h2"], height=48).pack(pady=(32, 10))
        ctk.CTkLabel(t, text="Rutas de transporte escolar", text_color=NAVY, font=F["h1"]).pack(padx=48)
        ctk.CTkLabel(t, text=f"{CAMPUS_NOMBRE} de León · ciclo 2026", text_color=MUTED, font=F["p"]).pack(pady=(0, 22))
        ctk.CTkLabel(t, text="Entrar como", text_color=NAVY, font=F["sm"]).pack(anchor="w", padx=48)
        self.rol = segmentado(t, ["Padre de familia", "Escuela"], self._cambio_rol)
        self.rol.set("Padre de familia")
        self.rol.pack(fill="x", padx=48, pady=(4, 14))
        self.l_al = ctk.CTkLabel(t, text="Tu hijo o hija", text_color=NAVY, font=F["sm"])
        self.l_al.pack(anchor="w", padx=48)
        self.ops = {f"{a['alumno']} · tutor {a['tutor']}": a["id"] for a in app.datos.alumnos}
        self.sel = selector(t, list(self.ops) or ["Sin alumnos registrados"], width=380)
        self.sel.pack(padx=48, pady=(4, 20))
        boton(t, "Entrar", self._entrar, height=48).pack(fill="x", padx=48)
        boton(t, "Salir", app.destroy, "borde").pack(fill="x", padx=48, pady=(10, 14))
        ctk.CTkLabel(t, text="Demo sin autenticación · datos de ejemplo · GPS simulado.", text_color=MUTED, font=F["xs"]).pack(pady=(0, 24))

    def _cambio_rol(self, v):
        if v == "Escuela":
            self.sel.configure(state="disabled")
            self.l_al.configure(text_color=MUTED)
        else:
            self.sel.configure(state="normal")
            self.l_al.configure(text_color=NAVY)

    def _entrar(self):
        if self.rol.get() == "Escuela":
            self.app.entrar("escuela")
        else:
            aid = self.ops.get(self.sel.get())
            if not aid:
                messagebox.showinfo("Sin alumnos", "Primero la escuela debe registrar domicilios.")
                return
            self.app.entrar("padre", self.app.datos.por_id(aid))


# =====================================================================
# Ventana principal
# =====================================================================
MENU_PADRE = [("Inicio", Inicio), ("Seguimiento simulado", Seguimiento), ("Mi hijo", MiHijo),
              ("Pagos", Pagos), ("Problema y propuesta", Propuesta),
              ("6) Asistente con IA", AsistenteIA), ("Clima y gráficas", ClimaGraficas)]
MENU_ESCUELA = [("Inicio", Inicio), ("Seguimiento simulado", Seguimiento), ("Alumnos", MiHijo),
                ("1) Problema y propuesta", Propuesta), ("2) Registrar domicilio", Registro),
                ("3) Domicilios y rutas (CSV)", Domicilios), ("4) Indicadores", Indicadores),
                ("5) Mapas y distancias (API)", Mapas), ("Pagos", Pagos),
                ("6) Asistente con IA", AsistenteIA), ("Clima y gráficas", ClimaGraficas)]


class App(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode("light")
        super().__init__()
        self.title(APP_TITULO)
        self.geometry("1280x820")
        self.minsize(1120, 720)
        self.configure(fg_color=BG)
        F.update({
            "h1": ctk.CTkFont(size=26, weight="bold"), "h2": ctk.CTkFont(size=20, weight="bold"),
            "h3": ctk.CTkFont(size=17, weight="bold"), "h4": ctk.CTkFont(size=14, weight="bold"),
            "num": ctk.CTkFont(size=26, weight="bold"), "p": ctk.CTkFont(size=14),
            "sm": ctk.CTkFont(size=13), "xs": ctk.CTkFont(size=12),
            "eti": ctk.CTkFont(size=12, weight="bold"), "btn": ctk.CTkFont(size=14, weight="bold"),
            "nav": ctk.CTkFont(size=14),
        })
        self._estilo_tablas()
        self.datos = Datos()
        self.sim = Simulador(self.datos)
        self.rol, self.alumno = None, None
        self.vista, self.paginas, self.actual = None, {}, None
        self.mostrar_login()
        self.after(1000, self._tick)

    def _estilo_tablas(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.layout("App.Treeview", [("App.Treeview.treearea", {"sticky": "nswe"})])
        s.configure("App.Treeview", background=CARD, fieldbackground=CARD, foreground=NAVY,
                    rowheight=28, borderwidth=0, font=("TkDefaultFont", 10))
        s.configure("App.Treeview.Heading", background="#F3F4EF", foreground=NAVY, relief="flat",
                    font=("TkDefaultFont", 10, "bold"), padding=6)
        s.map("App.Treeview", background=[("selected", "#FFE8A3")], foreground=[("selected", NAVY)])
        s.map("App.Treeview.Heading", background=[("active", "#E3E5DE")])

    def _tick(self):
        try:
            self.sim.paso(1.0)
            if self.actual is not None and hasattr(self.actual, "tick"):
                self.actual.tick()
        except Exception as ex:  # que un error de pantalla no detenga la simulación
            print("tick:", ex)
        finally:
            self.after(1000, self._tick)

    def _limpiar(self):
        if self.vista is not None:
            self.vista.destroy()
        self.paginas, self.actual = {}, None

    def mostrar_login(self):
        self._limpiar()
        self.rol, self.alumno = None, None
        self.vista = Login(self)
        self.vista.pack(fill="both", expand=True)

    def entrar(self, rol, alumno=None):
        self._limpiar()
        self.rol, self.alumno = rol, alumno
        self.sim.reiniciar()
        self.menu = MENU_PADRE if rol == "padre" else MENU_ESCUELA
        self.vista = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.vista.pack(fill="both", expand=True)

        lateral = ctk.CTkFrame(self.vista, fg_color=NAVY, corner_radius=0, width=250)
        lateral.pack(side="left", fill="y")
        lateral.pack_propagate(False)
        marca = ctk.CTkFrame(lateral, fg_color="transparent")
        marca.pack(fill="x", padx=18, pady=(24, 18))
        ctk.CTkLabel(marca, text=" RE ", fg_color=YELLOW, corner_radius=8, text_color=NAVY,
                     font=F["h4"], height=34).pack(side="left")
        txt = ctk.CTkFrame(marca, fg_color="transparent")
        txt.pack(side="left", padx=10)
        ctk.CTkLabel(txt, text="Rutas escolares", text_color="white", font=F["h4"]).pack(anchor="w")
        ctk.CTkLabel(txt, text="León · ciclo 2026", text_color="#9FB0C6", font=F["xs"]).pack(anchor="w")

        self.botones = {}
        for nombre, _ in self.menu:
            b = ctk.CTkButton(lateral, text=nombre, anchor="w", height=42, corner_radius=10, font=F["nav"],
                              fg_color="transparent", hover_color=NAVY2, text_color="white",
                              command=lambda n=nombre: self.ir(n))
            b.pack(fill="x", padx=12, pady=2)
            self.botones[nombre] = b

        abajo = ctk.CTkFrame(lateral, fg_color="transparent")
        abajo.pack(side="bottom", fill="x", padx=12, pady=18)
        quien = f"{alumno['tutor']}" if rol == "padre" else "Administración escolar"
        ctk.CTkLabel(abajo, text=quien, text_color="white", font=F["sm"]).pack(anchor="w", padx=6)
        ctk.CTkLabel(abajo, text="Padre de familia" if rol == "padre" else "Escuela",
                     text_color="#9FB0C6", font=F["xs"]).pack(anchor="w", padx=6, pady=(0, 10))
        ctk.CTkButton(abajo, text="Cerrar sesión", height=38, corner_radius=10, fg_color=NAVY2,
                      hover_color="#2C3D55", text_color="white", font=F["sm"],
                      command=self.mostrar_login).pack(fill="x", pady=(0, 6))
        ctk.CTkButton(abajo, text="Salir", height=38, corner_radius=10, fg_color="transparent",
                      border_width=1, border_color="#9FB0C6", hover_color=NAVY2, text_color="white",
                      font=F["sm"], command=self.destroy).pack(fill="x")

        self.area = ctk.CTkFrame(self.vista, fg_color=BG, corner_radius=0)
        self.area.pack(side="left", fill="both", expand=True)
        self.ir("Inicio")

    def ir(self, nombre):
        clases = dict(self.menu)
        if nombre not in clases:
            return
        if self.actual is not None:
            self.actual.pack_forget()
        if nombre not in self.paginas:
            self.paginas[nombre] = clases[nombre](self, self.area)
        self.actual = self.paginas[nombre]
        self.actual.pack(fill="both", expand=True)
        self.actual.refrescar()
        for n, b in self.botones.items():
            activo = n == nombre
            b.configure(fg_color=YELLOW if activo else "transparent",
                        text_color=NAVY if activo else "white",
                        hover_color=YELLOW_H if activo else NAVY2)


if __name__ == "__main__":
    App().mainloop()
