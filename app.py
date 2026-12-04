import csv
import json
import hashlib
import math
import os
import random
import threading
import datetime as dt
import tkinter as tk
from tkinter import ttk, filedialog

import customtkinter as ctk
from PIL import Image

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



# Configuración 

APP_TITULO = "Bussfy — León"

CAMPUS = (21.166036, -101.714899)
CAMPUS_NOMBRE = "Tecnológico de Monterrey · Campus León"
CAPACIDAD_CAMION = 15                # alumnos por camión
VEL_CAMION_KMH = 25                  # velocidad promedio en ciudad
FACTOR_SIM = 20                      # 1 s real = 20 s simulados (para que se vea moverse)
PRECIO_MENSUAL = 1500.0              # MXN por alumno al mes: ajusta a tu modelo
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datos")
USER_AGENT = "Bussfy/1.0 (proyecto escolar)"

# Paleta
NAVY = "#0F1B2D"
NAVY2 = "#1A2A40"
YELLOW = "#FFC531"
YELLOW_H = "#F0B400"
BLUE = "#1D4ED8"
ORANGE = "#F28C28"
BG = "#F4F7FB"
CARD = "#FFFFFF"
MUTED = "#5B6472"
BORDER = "#E1E8F0"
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

F = {}  # fuentes 
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
CACHE_RUTAS = os.path.join(ASSETS, "rutas_calles.json")


def clave_ruta(puntos):
    return hashlib.sha256(json.dumps(puntos).encode()).hexdigest()


def leer_calles():
    try:
        with open(CACHE_RUTAS, encoding="utf-8") as archivo:
            return json.load(archivo)
    except (OSError, ValueError):
        return {}


def consultar_calles(puntos):
    """OSRM conserva el orden de las paradas y ajusta los puntos a calles."""
    coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in puntos)
    res = requests.get(f"https://router.project-osrm.org/route/v1/driving/{coords}",
                       params={"overview": "full", "geometries": "geojson", "steps": "true"}, timeout=18)
    res.raise_for_status()
    data = res.json()
    if data.get("code") != "Ok":
        raise ValueError("No se encontró una ruta por calles")
    tramos = []
    for leg in data["routes"][0]["legs"]:
        puntos_leg = []
        for step in leg["steps"]:
            for lon, lat in step["geometry"]["coordinates"]:
                p = [lat, lon]
                if not puntos_leg or puntos_leg[-1] != p:
                    puntos_leg.append(p)
        if len(puntos_leg) < 2:
            raise ValueError("Tramo incompleto")
        tramos.append(puntos_leg)
    return tramos


def imagen_bus(master, ancho=560, alto=260):
    ruta = os.path.join(ASSETS, "bus-leon.png")
    if not os.path.exists(ruta):
        return ilustracion_bus(master, alto)
    imagen = Image.open(ruta).convert("RGB")
    from PIL import ImageOps
    imagen = ImageOps.fit(imagen, (ancho * 2, alto * 2))
    foto = ctk.CTkImage(light_image=imagen, dark_image=imagen, size=(ancho, alto))
    label = ctk.CTkLabel(master, text="", image=foto)
    label.imagen = foto
    return label


class Etapas(ctk.CTkFrame):
    def __init__(self, master, app, alumno):
        super().__init__(master, fg_color=CARD, corner_radius=20, border_width=1, border_color=BORDER)
        self.app, self.alumno = app, alumno
        ctk.CTkLabel(self, text="Etapas del trayecto", text_color=NAVY, font=F["h3"]).pack(anchor="w", padx=18, pady=(14, 6))
        self.pasos = []
        for texto in ["En la parada", "A bordo de la unidad", "Llegada al campus"]:
            l = ctk.CTkLabel(self, text=texto, text_color=MUTED, font=F["p"], anchor="w")
            l.pack(fill="x", padx=18, pady=3)
            self.pasos.append(l)
        self.avisos = ctk.CTkLabel(self, text="", text_color=MUTED, font=F["sm"], justify="left", anchor="w", wraplength=700)
        self.avisos.pack(fill="x", padx=18, pady=(10, 16))

    def tick(self):
        fase = self.app.sim.estado_alumno(self.alumno)["fase"]
        for i, l in enumerate(self.pasos):
            l.configure(text=("●  " if fase == i else "✓  " if fase > i else "○  ") + ["En la parada", "A bordo de la unidad", "Llegada al campus"][i],
                        text_color=BLUE if fase == i else GREEN if fase > i else MUTED)
        eventos = [e for e in self.app.sim.eventos if e["ruta"] == self.alumno.get("ruta") and
                   (e["alumno_id"] is None or e["alumno_id"] == self.alumno["id"])]
        self.avisos.configure(text="AVISOS RECIENTES\n" + ("\n".join(f"{e['hora']}   {e['texto']}" for e in eventos[:3]) or "Aún no hay eventos de esta simulación."))


# Utilidades

def haversine(a, b):
    """Distancia en km entre dos puntos (lat, lon)."""
    r = 6371.0
    la1, lo1 = map(math.radians, a)
    la2, lo2 = map(math.radians, b)
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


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
        return float(x)
    except (TypeError, ValueError):
        return default



# Datos 

class Ruta:
    def __init__(self, codigo, turno, paradas, color, idx):
        self.codigo = codigo
        self.turno = turno
        self.paradas = paradas
        self.color = color
        self.camion = f"Unidad {idx + 1:02d}"
        self.puntos = [(num(p["lat"]), num(p["lon"])) for p in paradas] + [CAMPUS]
        self.por_calles = False
        self.trazado = list(self.puntos)
        self.acum = [0.0]
        for a, b in zip(self.puntos, self.puntos[1:]):
            self.acum.append(self.acum[-1] + haversine(a, b))
        tramos = leer_calles().get(clave_ruta(self.puntos))
        if tramos and len(tramos) == len(paradas):
            self.por_calles = True
            self.trazado, self.acum = [], [0.0]
            for tramo in tramos:
                enlace = haversine(self.trazado[-1], tramo[0]) if self.trazado else 0.0
                self.trazado.extend(tramo if not self.trazado or enlace else tramo[1:])
                self.acum.append(self.acum[-1] + enlace + sum(haversine(a, b) for a, b in zip(tramo, tramo[1:])))
        self.acum_trazado = [0.0]
        for a, b in zip(self.trazado, self.trazado[1:]):
            self.acum_trazado.append(self.acum_trazado[-1] + haversine(a, b))

    @property
    def km(self):
        return self.acum[-1]

    @property
    def tipo_distancia(self):
        return "por calles · OSRM" if self.por_calles else "aproximados · línea recta"

    def posicion(self, d):
        d = max(0.0, min(d, self.km))
        for i in range(len(self.trazado) - 1):
            if d <= self.acum_trazado[i + 1]:
                tramo = self.acum_trazado[i + 1] - self.acum_trazado[i]
                t = 0 if tramo == 0 else (d - self.acum_trazado[i]) / tramo
                a, b = self.trazado[i], self.trazado[i + 1]
                return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        return self.trazado[-1]


class Datos:
    def __init__(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        self.f_alumnos = os.path.join(DATA_DIR, "domicilios.csv")
        self.f_pagos = os.path.join(DATA_DIR, "pagos.csv")
        self.alumnos = self._leer(self.f_alumnos, CAMPOS_ALUMNO)
        self.pagos = self._leer(self.f_pagos, CAMPOS_PAGO)
        if not self.alumnos:
            self._sembrar()
            self.generar_rutas()
        self.guardar()

    # archivo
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

    # datos de ejemplo 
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

    # alumnos 
    def por_id(self, aid):
        return next((a for a in self.alumnos if a["id"] == str(aid)), None)

    def siguiente_id(self):
        return str(max([int(a["id"]) for a in self.alumnos if a["id"].isdigit()] + [0]) + 1)

    def agregar(self, alumno):
        alumno = {c: alumno.get(c, "") for c in CAMPOS_ALUMNO}
        alumno["id"] = self.siguiente_id()
        self.alumnos.append(alumno)
        self.generar_rutas()
        return alumno

    def eliminar(self, aid):
        self.alumnos = [a for a in self.alumnos if a["id"] != str(aid)]
        self.generar_rutas()

    def importar_csv(self, ruta):
        nuevos = 0
        with open(ruta, newline="", encoding="utf-8-sig") as fh:
            for fila in csv.DictReader(fh):
                if not fila.get("alumno") or not fila.get("lat") or not fila.get("lon"):
                    continue
                fila.setdefault("pagador", "Padre")
                fila.setdefault("turno", "Matutino")
                self.alumnos.append({**{c: (fila.get(c) or "") for c in CAMPOS_ALUMNO},
                                     "id": self.siguiente_id()})
                nuevos += 1
        self.generar_rutas()
        return nuevos

    def exportar_csv(self, ruta):
        self._escribir(ruta, CAMPOS_ALUMNO, self.alumnos)

    # rutas 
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

    # pagos
    def registrar_pago(self, alumno, monto, pagador, metodo, fecha=None, guardar=True):
        self.pagos.append({
            "fecha": fecha or dt.date.today().isoformat(), "alumno_id": alumno["id"],
            "alumno": alumno["alumno"], "mes": mes_actual(), "monto": f"{monto:.2f}",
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


# Simulación de camiones 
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
                return f"Siguiente: parada {i + 1} · {p['colonia']} · {minutos(eta)} en demo"
        eta = (r.km - e["d"]) / VEL_CAMION_KMH * 60
        return f"Siguiente: {CAMPUS_NOMBRE} · {minutos(eta)} en demo"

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
            return {"fase": 0, "titulo": f"Parada en {minutos(eta)} de simulación",
                    "detalle": f"{r.camion} · Ruta {c}{extra}"}
        eta = (r.km - e["d"]) / VEL_CAMION_KMH * 60
        return {"fase": 1, "titulo": "A bordo, rumbo al campus",
                "detalle": f"{r.camion} · campus en {minutos(eta)} de simulación"}


# Widgets reutilizables

def tarjeta(master, color=CARD, **kw):
    borde = 1 if color == CARD else 0
    return ctk.CTkFrame(master, fg_color=color, corner_radius=20,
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


def etiqueta(master, texto, color=BLUE):
    return ctk.CTkLabel(master, text=f"  {texto}  ", fg_color="#EAF0FF",
                        text_color=color, corner_radius=8, height=28, font=F["eti"])


def ilustracion_bus(master, alto=210):
    """Ilustración vectorial local: no necesita archivos ni conexión."""
    cv = tk.Canvas(master, height=alto, bg=NAVY, highlightthickness=0)
    def pintar(event=None):
        cv.delete("all")
        w = max(cv.winfo_width(), 380)
        cv.create_oval(w-245, -110, w+100, 245, fill="#1D3555", outline="")
        cv.create_oval(w-115, 12, w+90, 205, fill="#294565", outline="")
        cv.create_line(26, 168, w-26, 168, fill="#6B829B", width=3, dash=(5, 8))
        x, y = max(38, w-340), 72
        cv.create_rectangle(x, y+32, x+284, y+116, fill=YELLOW, outline="", width=0)
        cv.create_arc(x+242, y+32, x+284, y+100, start=0, extent=90, fill=YELLOW, outline=YELLOW)
        cv.create_rectangle(x+24, y+43, x+91, y+83, fill="#B8D9EF", outline="")
        cv.create_rectangle(x+101, y+43, x+168, y+83, fill="#B8D9EF", outline="")
        cv.create_rectangle(x+178, y+43, x+239, y+83, fill="#B8D9EF", outline="")
        cv.create_rectangle(x+248, y+45, x+270, y+95, fill="#B8D9EF", outline="")
        cv.create_rectangle(x+20, y+95, x+233, y+103, fill=NAVY, outline="")
        for cx in (x+65, x+231):
            cv.create_oval(cx-22, y+103, cx+22, y+147, fill=NAVY, outline=YELLOW, width=5)
            cv.create_oval(cx-8, y+117, cx+8, y+133, fill="#D6E2ED", outline="")
        cv.create_text(x+128, y+112, text="BUSSFY", fill=NAVY, font=("Segoe UI", 12, "bold"))
        cv.create_oval(x-3, y-2, x+15, y+16, fill=YELLOW, outline="")
        cv.create_line(x+6, y+16, x+6, y+32, fill=YELLOW, width=3)
    cv.bind("<Configure>", pintar)
    return cv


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


class Avisos:
    """Mensajes con el mismo estilo que las páginas; conserva la API usada abajo."""
    @staticmethod
    def _mostrar(titulo, mensaje, pregunta=False):
        raiz = tk._default_root
        ventana = ctk.CTkToplevel(raiz)
        ventana.title(titulo)
        x = raiz.winfo_rootx() + max(0, (raiz.winfo_width() - 460) // 2)
        y = raiz.winfo_rooty() + max(0, (raiz.winfo_height() - 250) // 2)
        ventana.geometry(f"460x250+{x}+{y}")
        ventana.minsize(400, 220)
        ventana.configure(fg_color=BG)
        ventana.transient(raiz)
        ventana.grab_set()
        resultado = {"si": False}
        t = tarjeta(ventana)
        t.pack(fill="both", expand=True, padx=16, pady=16)
        ctk.CTkLabel(t, text=titulo, text_color=NAVY, font=F["h2"]).pack(anchor="w", padx=20, pady=(18, 6))
        ctk.CTkLabel(t, text=mensaje, text_color=MUTED, font=F["p"],
                     wraplength=390, justify="left").pack(anchor="w", padx=20, fill="x")
        acciones = ctk.CTkFrame(t, fg_color="transparent")
        acciones.pack(side="bottom", anchor="e", padx=20, pady=18)
        def cerrar(si=False):
            resultado["si"] = si
            ventana.destroy()
        if pregunta:
            boton(acciones, "Cancelar", lambda: cerrar(False), "borde").pack(side="left", padx=(0, 8))
        aceptar = "Eliminar" if pregunta and titulo == "Eliminar" else ("Confirmar" if pregunta else "Entendido")
        boton(acciones, aceptar, lambda: cerrar(True),
              "peligro" if aceptar == "Eliminar" else "primario").pack(side="left")
        ventana.protocol("WM_DELETE_WINDOW", lambda: cerrar(False))
        ventana.wait_visibility()
        ventana.focus_force()
        ventana.wait_window()
        return resultado["si"]

    @classmethod
    def showinfo(cls, titulo, mensaje):
        cls._mostrar(titulo, mensaje)

    @classmethod
    def showwarning(cls, titulo, mensaje):
        cls._mostrar(titulo, mensaje)

    @classmethod
    def showerror(cls, titulo, mensaje):
        cls._mostrar(titulo, mensaje)

    @classmethod
    def askyesno(cls, titulo, mensaje):
        return cls._mostrar(titulo, mensaje, True)


messagebox = Avisos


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
        self.real = HAS_MAP and os.environ.get("BUSSFY_MAPA_CALLES", "1") != "0"
        if self.real:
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
                            text="Esquema aproximado · líneas rectas entre paradas; no representa calles")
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

    # interfaz común 
    def al_clic(self, cb):
        self._cb = cb

    def marcador(self, lat, lon, texto="", color=BLUE, grande=False):
        if self.real:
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
        if self.real:
            h.set_position(lat, lon)
            return
        h["pos"] = (lat, lon)
        for i in h["ids"]:
            self.cv.delete(i)
        self._pintar(h)

    def borrar(self, h):
        if h is None:
            return
        if self.real:
            h.delete()
            return
        for i in h["ids"]:
            self.cv.delete(i)
        if h in self.objs:
            self.objs.remove(h)

    def ruta(self, puntos, color=BLUE, ancho=4):
        if len(puntos) < 2:
            return None
        if self.real:
            return self.m.set_path(puntos, color=color, width=ancho)
        o = {"tipo": "ruta", "pts": puntos, "color": color, "ancho": ancho, "ids": []}
        self.objs.insert(0, o)
        self._redibujar()
        return o

    def limpiar(self):
        if self.real:
            self.m.delete_all_marker()
            self.m.delete_all_path()
        else:
            self.objs = []
            self._redibujar()

    def ajustar(self, puntos):
        if len(puntos) < 2:
            return
        lats = [p[0] for p in puntos]
        lons = [p[1] for p in puntos]
        m = 0.008
        if not self.real:
            la0, la1 = min(lats) - m, max(lats) + m
            lo0, lo1 = min(lons) - m, max(lons) + m
            w, h = max(self.cv.winfo_width(), 1), max(self.cv.winfo_height(), 1)
            centro_lat, centro_lon = (la0 + la1) / 2, (lo0 + lo1) / 2
            ancho_lon = max(lo1 - lo0, (la1 - la0) * w / h)
            alto_lat = max(la1 - la0, (lo1 - lo0) * h / w)
            self.bbox = (centro_lat - alto_lat / 2, centro_lat + alto_lat / 2,
                         centro_lon - ancho_lon / 2, centro_lon + ancho_lon / 2)
            self._redibujar()
            return
        try:
            self.m.fit_bounding_box((max(lats) + m, min(lons) - m), (min(lats) - m, max(lons) + m))
        except Exception:
            self.m.set_position(*CAMPUS)



# Páginas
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



class Inicio(Pagina):
    def construir(self):
        app = self.app
        if app.rol == "padre":
            a = app.alumno
            self.encabezado(None, f"Hola, {a['tutor'].split()[0]}",
                            f"Así se vería el trayecto de {a['alumno']} en esta simulación.")
            t = tarjeta(self.cuerpo, NAVY)
            t.pack(fill="x", padx=28, pady=8)
            ctk.CTkLabel(t, text=a["alumno"], text_color="#C9D2DE", font=F["sm"]).pack(anchor="w", padx=22, pady=(18, 0))
            self.l_titulo = ctk.CTkLabel(t, text="", text_color="white", font=F["h1"])
            self.l_titulo.pack(anchor="w", padx=22)
            self.l_titulo.configure(wraplength=780, justify="left")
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
            self.etapas = Etapas(self.cuerpo, app, a)
            self.etapas.pack(fill="x", padx=28, pady=(8, 18))
        else:
            self.encabezado(None, "Panel de la escuela",
                            "Organiza domicilios, consulta cada ruta y muestra el recorrido simulado a las familias.")
            hero = tarjeta(self.cuerpo, NAVY)
            hero.pack(fill="x", padx=28, pady=(2, 14))
            imagen_bus(hero, 230, 155).pack(side="right", padx=16, pady=16)
            etiqueta(hero, "RESUMEN DE LA DEMO").pack(anchor="w", padx=22, pady=(18, 7))
            ctk.CTkLabel(hero, text="Una ruta clara para cada familia",
                         text_color="white", font=F["h2"]).pack(anchor="w", padx=22)
            ctk.CTkLabel(hero, text="Importa alumnos, revisa capacidad y paradas, y sigue una unidad de prueba en el mapa.",
                         text_color="#C9D8E8", font=F["sm"], wraplength=550, justify="left").pack(anchor="w", padx=22, pady=(4, 12))
            acciones = ctk.CTkFrame(hero, fg_color="transparent")
            acciones.pack(anchor="w", padx=22, pady=(0, 18))
            boton(acciones, "Ver rutas y domicilios", lambda: app.ir("3) Domicilios y rutas (CSV)")).pack(side="left", padx=(0, 8))
            boton(acciones, "Abrir simulación", lambda: app.ir("Seguimiento simulado"), "borde").pack(side="left")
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
            self.etapas.tick()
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


class Seguimiento(Pagina):
    scroll = False

    def construir(self):
        self.encabezado("DEMO SIMULADA", "Seguimiento simulado",
                        "El recorrido muestra cómo se comunicarían las paradas. Las posiciones y referencias de minutos son simuladas; no son GPS ni horas reales de llegada.")
        barra = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        barra.pack(fill="x", padx=28, pady=(0, 8))
        self.l_calles = ctk.CTkLabel(barra, text="", text_color=MUTED, font=F["sm"])
        self.l_calles.pack(side="left")
        if self.app.rol == "escuela":
            boton(barra, "Actualizar rutas por calles", self.app.actualizar_calles,
                  "borde", height=34).pack(side="right")
        cont = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        cont.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        cont.grid_columnconfigure(0, weight=1)
        cont.grid_rowconfigure(0, weight=1)
        self.mapa = MapaWidget(cont, alto=240)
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
        self.etapas = None
        calles = all(r.por_calles for r in self.visibles().values())
        self.l_calles.configure(text="© OpenStreetMap contributors · trazado OSRM · movimiento simulado" if calles else
                               "Hay rutas aproximadas. Actualiza las calles con conexión desde Escuela.")
        for w in self.lista.winfo_children():
            w.destroy()
        self.buses, self.cards = {}, {}
        sim, padre = self.app.sim, self.app.rol == "padre"
        self.mapa.marcador(*CAMPUS, texto=CAMPUS_NOMBRE, color=NAVY, grande=True)
        todos = [CAMPUS]
        if not self.visibles():
            ctk.CTkLabel(self.lista, text="Sin rutas asignadas todavía.", text_color=MUTED, font=F["p"]).pack(pady=20)
        for c, r in self.visibles().items():
            # Se muestra el recorrido completo sin marcadores ni nombres de otros alumnos.
            puntos = r.trazado
            self.mapa.ruta(puntos, r.color, 5)
            for i, p in enumerate(r.paradas):
                mio = padre and p["id"] == self.app.alumno["id"]
                if padre and not mio:
                    continue  # privacidad: un padre solo ve su propia parada
                self.mapa.marcador(*r.posicion(r.acum[i]),
                                   texto="Tu parada" if mio else f"{i + 1}", color=r.color)
            self.buses[c] = self.mapa.marcador(*sim.posicion(c), texto=r.camion, color=YELLOW, grande=True)
            todos += puntos + [sim.posicion(c)]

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
            ctk.CTkLabel(t, text=f"{r.turno} · {len(r.paradas)}/{CAPACIDAD_CAMION} plazas\n{r.km:.1f} km {r.tipo_distancia}",
                         text_color=MUTED, font=F["sm"], justify="left").pack(anchor="w", padx=14, pady=(0, 12))
            if padre:
                a = self.app.alumno
                ctk.CTkLabel(t, text=f"TU PARADA · {a['orden']}\n{a['calle']}\n{a['colonia']}", text_color=NAVY,
                             font=F["sm"], wraplength=260, justify="left").pack(anchor="w", padx=14, pady=(0, 14))
                self.etapas = Etapas(self.lista, self.app, a)
                self.etapas.pack(fill="x", pady=8)
        self.mapa.ajustar(todos)
        self.tick()

    def tick(self):
        sim = self.app.sim
        if getattr(self, "etapas", None):
            self.etapas.tick()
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
        self.avisos = ctk.CTkScrollableFrame(self.cuerpo, height=145, corner_radius=16, fg_color=CARD,
                                            border_width=1, border_color=BORDER)
        self.ultimo_aviso = None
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
        etiqueta(self.info, f"RUTA {a['ruta'] or '—'}  ·  PARADA {a['orden'] or '—'}").pack(anchor="w", padx=20, pady=(0, 8))
        datos = [("Turno y grado", f"{a['turno']} · {a['grado']}"),
                 ("Parada (domicilio)", f"{a['calle']}, {a['colonia']}, C.P. {a['cp']}"),
                 ("Ruta y camión", f"Ruta {a['ruta']} · {r.camion} · parada {a['orden']} de {len(r.paradas)}" if r else "Sin asignar"),
                 ("Tutor / contacto", f"{a['tutor']} · {a['telefono']}"), ("Quién paga", a["pagador"])]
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
        if nuevo != self.ultimo_aviso:
            self.ultimo_aviso = nuevo
            for w in self.avisos.winfo_children():
                w.destroy()
            for linea in lineas or ["Aún no hay avisos de este camión."]:
                row = ctk.CTkFrame(self.avisos, fg_color="#F1F5FA", corner_radius=10)
                row.pack(fill="x", padx=6, pady=4)
                ctk.CTkLabel(row, text="●  " + linea, text_color=NAVY, font=F["p"],
                             anchor="w", justify="left", wraplength=850).pack(fill="x", padx=14, pady=8)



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
        if self.mapa.real:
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
        a = self.app.datos.agregar(v)
        self.app.sim.reiniciar()
        messagebox.showinfo("Domicilio guardado",
                            f"{a['alumno']} quedó en la ruta {a['ruta']}, parada {a['orden']}.\n"
                            "Las rutas se recalcularon automáticamente.")
        for w in self.e.values():
            w.delete(0, "end")
        self.pos = None
        self.l_coord.configure(text="Ubicación: sin marcar", text_color=MUTED)
        self.refrescar()



class Domicilios(Pagina):
    scroll = True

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

        self.resumen = ctk.CTkFrame(self.cuerpo, fg_color="transparent")
        self.resumen.pack(fill="x", padx=28, pady=(4, 8))
        self.detalle = tarjeta(self.cuerpo)
        self.detalle.pack(fill="x", padx=28, pady=(0, 12))
        marco, self.tv = tabla(self.cuerpo, ["ID", "Alumno", "Tutor", "Turno", "Colonia", "Ruta", "Parada", "Paga"],
                               [50, 190, 170, 100, 170, 70, 70, 110], alto=10)
        marco.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        self.tv.bind("<<TreeviewSelect>>", self._seleccion)
        self.ruta_actual = None

    def refrescar(self):
        for w in self.resumen.winfo_children():
            w.destroy()
        rutas = self.app.sim.rutas
        if not rutas:
            ctk.CTkLabel(self.resumen, text="Sin rutas. Registra o importa domicilios para comenzar.",
                         text_color=MUTED, font=F["p"]).pack(anchor="w", pady=8)
        for c, r in rutas.items():
            t = tarjeta(self.resumen)
            t.pack(side="left", fill="both", expand=True, padx=(0, 8))
            ctk.CTkLabel(t, text=f"  RUTA {c}  ", fg_color=r.color, text_color="white",
                         corner_radius=8, height=28, font=F["eti"]).pack(anchor="w", padx=14, pady=(12, 3))
            ctk.CTkLabel(t, text=f"{len(r.paradas)} / {CAPACIDAD_CAMION} lugares", text_color=NAVY,
                         font=F["h4"]).pack(anchor="w", padx=14)
            b = ctk.CTkProgressBar(t, height=7, progress_color=r.color, fg_color="#E6ECF3")
            b.pack(fill="x", padx=14, pady=(8, 4))
            b.set(len(r.paradas) / CAPACIDAD_CAMION)
            ctk.CTkLabel(t, text=f"{CAPACIDAD_CAMION-len(r.paradas)} disponibles · {r.turno}",
                         text_color=MUTED, font=F["xs"]).pack(anchor="w", padx=14, pady=(0, 12))
            t.bind("<Button-1>", lambda e, codigo=c: self._mostrar_ruta(codigo))
            for hijo in t.winfo_children():
                hijo.bind("<Button-1>", lambda e, codigo=c: self._mostrar_ruta(codigo))
        self._mostrar_ruta(self.ruta_actual if self.ruta_actual in rutas else next(iter(rutas), None))
        self._llenar()

    def _seleccion(self, event=None):
        sel = self.tv.selection()
        if sel:
            valores = self.tv.item(sel[0])["values"]
            if len(valores) > 5:
                self._mostrar_ruta(str(valores[5]))

    def _mostrar_ruta(self, codigo):
        self.ruta_actual = codigo
        for w in self.detalle.winfo_children():
            w.destroy()
        r = self.app.sim.rutas.get(codigo)
        if not r:
            ctk.CTkLabel(self.detalle, text="Selecciona una ruta para ver su ficha.",
                         text_color=MUTED, font=F["p"]).pack(anchor="w", padx=18, pady=18)
            return
        top = ctk.CTkFrame(self.detalle, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(16, 4))
        ctk.CTkLabel(top, text=f"Ruta {codigo}  ·  {r.camion}", text_color=NAVY,
                     font=F["h3"]).pack(side="left")
        etiqueta(top, r.turno, r.color).pack(side="right")
        ctk.CTkLabel(self.detalle,
                     text=f"{len(r.paradas)} alumnos     ·     {CAPACIDAD_CAMION-len(r.paradas)} lugares disponibles     ·     {r.km:.1f} km {r.tipo_distancia}",
                     text_color=MUTED, font=F["sm"], wraplength=850, justify="left").pack(anchor="w", padx=20)
        recorrido = ctk.CTkScrollableFrame(self.detalle, height=112, orientation="horizontal",
                                           fg_color="transparent")
        recorrido.pack(fill="x", padx=14, pady=(8, 12))
        for i, p in enumerate(r.paradas, 1):
            paso = ctk.CTkFrame(recorrido, fg_color="#F1F5FA", corner_radius=12)
            paso.pack(side="left", padx=4, fill="y")
            ctk.CTkLabel(paso, text=f"{i:02d}  {p['alumno']}", text_color=NAVY,
                         font=F["sm"], width=160).pack(padx=10, pady=(8, 0))
            ctk.CTkLabel(paso, text=p["colonia"] or "Sin colonia", text_color=MUTED,
                         font=F["xs"], width=160).pack(padx=10, pady=(0, 8))
        ctk.CTkLabel(recorrido, text="  →  CAMPUS", text_color=NAVY,
                     font=F["eti"]).pack(side="left", padx=10)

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
                self._cambio(f"Se importaron {n} domicilios. Columnas mínimas: alumno, lat, lon.")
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

    # vista de la escuela 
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


class Indicadores(Pagina):
    def construir(self):
        self.encabezado("Sección 4", "Indicadores del proyecto", "Se calculan con los domicilios, las rutas y los pagos registrados.")
        self.k = {}
        nombres = [("alumnos", "Alumnos inscritos"), ("camiones", "Camiones necesarios"),
                   ("ocup", "Ocupación promedio"), ("km", "Km por recorrido (prom.)"),
                   ("min", "Referencia de recorrido"), ("autos", "Domicilios con ruta"),
                   ("ingreso", "Cuota mensual de prueba"), ("cob", "Cobranza del mes")]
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
        ocup = (n / (nr * CAPACIDAD_CAMION) * 100) if nr else 0
        km_prom = (sum(r.km for r in rutas.values()) / nr) if nr else 0
        cobrado = sum(d.pagado(a["id"]) for a in d.alumnos)
        esperado = n * PRECIO_MENSUAL
        self.k["alumnos"][0].configure(text=str(n))
        self.k["camiones"][0].configure(text=str(nr))
        self.k["camiones"][1].configure(text=f"{CAPACIDAD_CAMION} lugares c/u")
        self.k["ocup"][0].configure(text=f"{ocup:.0f}%")
        self.k["km"][0].configure(text=f"{km_prom:.1f} km")
        self.k["km"][1].configure(text="por calles (OSRM)" if rutas and all(r.por_calles for r in rutas.values()) else "incluye tramos aproximados")
        self.k["min"][0].configure(text=minutos(km_prom / VEL_CAMION_KMH * 60))
        self.k["min"][1].configure(text=f"cálculo simple a {VEL_CAMION_KMH} km/h; no es ETA")
        self.k["autos"][0].configure(text=str(sum(bool(a["ruta"]) for a in d.alumnos)))
        self.k["autos"][1].configure(text=f"de {n} domicilios registrados")
        self.k["ingreso"][0].configure(text=dinero(esperado))
        self.k["ingreso"][1].configure(text="supuesto configurable, sin validar")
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
        c2, self.v_min, self.n_min = kpi(k, "Referencia de duración")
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
        self.mapa.ruta(r.trazado, r.color, 5)
        for i, p in enumerate(r.paradas):
            self.mapa.marcador(num(p["lat"]), num(p["lon"]), texto=str(i + 1), color=r.color)
        self.mapa.marcador(*CAMPUS, texto=CAMPUS_NOMBRE, color=NAVY, grande=True)
        self.mapa.ajustar(r.trazado)
        self.v_km.configure(text=f"{r.km:.1f} km")
        self.n_km.configure(text=r.tipo_distancia)
        self.v_min.configure(text=minutos(r.km / VEL_CAMION_KMH * 60))
        self.n_min.configure(text=f"cálculo simple a {VEL_CAMION_KMH} km/h; no es ETA")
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
                res = requests.get(url, params={"overview": "full", "geometries": "geojson"},
                                   headers={"User-Agent": USER_AGENT}, timeout=15).json()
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
        self.n_km.configure(text="por calles · OSRM")
        self.v_min.configure(text=minutos(mins))
        self.n_min.configure(text="sin tráfico, según OSRM")
        self.l_api.configure(text="Listo · ruta real dibujada en azul marino")


class Propuesta(Pagina):
    def construir(self):
        self.encabezado("Sección 1", "El problema y la propuesta")
        bloques = [
            ("EL PROBLEMA", "#FDE7E2", RED,
             "Cada mañana cientos de familias llevan a sus hijos en auto propio al campus. Se forman filas en el acceso, "
             "los papás pierden tiempo y no saben a qué hora exacta llegan o salen sus hijos."),
            ("LA PROPUESTA", "#FFF4D6", NAVY,
             "Un servicio de camiones escolares que pasa por cada alumno a su domicilio. Las rutas se arman solas "
             "agrupando domicilios cercanos. Esta demo muestra una simulación del recorrido y avisos para las familias."),
            ("CÓMO FUNCIONA", "#E7EEFF", BLUE,
             "1. La familia registra su domicilio (la parada).\n"
             "2. El sistema agrupa domicilios por turno y zona y asigna un camión a cada ruta.\n"
             "3. La demo simula el movimiento; un producto futuro podría integrar GPS del chofer.\n"
             "4. La familia recibe avisos: el camión va en camino, su hijo abordó, llegó al campus."),
            ("MODELO DE NEGOCIO", "#E6F4EA", GREEN,
             f"Cuota mensual de prueba por alumno ({dinero(PRECIO_MENSUAL)}, configurable y sin validar). Tres esquemas: la escuela lo incluye "
             "en su colegiatura, el padre lo paga directo, o se comparte 50/50. Los pagos se registran en la app."),
            ("QUÉ VE CADA USUARIO", "#F1ECFF", "#5B21B6",
             "Padre: su hijo, su parada, el recorrido simulado de su camión, avisos y pagos. Por privacidad no ve las "
             "direcciones de otros alumnos.\nEscuela: todos los camiones, domicilios, rutas (CSV), cobranza e indicadores."),
        ]
        for tit, fondo, color, texto in bloques:
            t = ctk.CTkFrame(self.cuerpo, fg_color=fondo, corner_radius=16)
            t.pack(fill="x", padx=28, pady=6)
            ctk.CTkLabel(t, text=tit, text_color=color, font=F["eti"]).pack(anchor="w", padx=20, pady=(16, 2))
            ctk.CTkLabel(t, text=texto, text_color=NAVY, font=F["p"], wraplength=900, justify="left").pack(
                anchor="w", padx=20, pady=(0, 16))
        ctk.CTkFrame(self.cuerpo, fg_color="transparent", height=12).pack()


class ClimaGraficas(Pagina):
    def construir(self):
        self.encabezado("CONTEXTO", "Clima y gráficas",
                        "El clima se consulta bajo demanda. Las gráficas de rutas usan los datos locales y funcionan sin internet.")
        panel = tarjeta(self.cuerpo, NAVY)
        panel.pack(fill="x", padx=28, pady=(0, 14))
        ctk.CTkLabel(panel, text="CLIMA EN LEÓN", text_color=YELLOW, font=F["eti"]).pack(anchor="w", padx=20, pady=(18, 4))
        self.clima = ctk.CTkLabel(panel, text="Consulta opcional · sin datos meteorológicos cargados",
                                  text_color="white", font=F["h3"], wraplength=760, justify="left")
        self.clima.pack(anchor="w", padx=20)
        boton(panel, "Consultar clima actual", self._consultar).pack(anchor="w", padx=20, pady=(12, 18))
        self.graficas = tarjeta(self.cuerpo)
        self.graficas.pack(fill="x", padx=28, pady=(0, 22))

    def refrescar(self):
        for w in self.graficas.winfo_children():
            w.destroy()
        ctk.CTkLabel(self.graficas, text="Ocupación por ruta", text_color=NAVY,
                     font=F["h3"]).pack(anchor="w", padx=20, pady=(16, 12))
        if not self.app.sim.rutas:
            ctk.CTkLabel(self.graficas, text="Aún no hay rutas para graficar.", text_color=MUTED,
                         font=F["p"]).pack(anchor="w", padx=20, pady=(0, 18))
        for c, r in self.app.sim.rutas.items():
            row = ctk.CTkFrame(self.graficas, fg_color="transparent")
            row.pack(fill="x", padx=20, pady=6)
            ctk.CTkLabel(row, text=f"Ruta {c}", width=90, text_color=NAVY,
                         font=F["sm"]).pack(side="left")
            b = ctk.CTkProgressBar(row, height=14, progress_color=r.color,
                                   fg_color="#E6ECF3")
            b.pack(side="left", fill="x", expand=True, padx=8)
            b.set(len(r.paradas) / CAPACIDAD_CAMION)
            ctk.CTkLabel(row, text=f"{len(r.paradas)} de {CAPACIDAD_CAMION}", width=95,
                         text_color=MUTED, font=F["sm"]).pack(side="left")
        ctk.CTkLabel(self.graficas, text="Capacidad configurada por unidad; no representa tráfico evitado.",
                     text_color=MUTED, font=F["xs"]).pack(anchor="w", padx=20, pady=(8, 18))

    def _consultar(self):
        if not HAS_REQ:
            self.clima.configure(text="Sin conexión disponible. Las rutas y gráficas siguen funcionando.")
            return
        self.clima.configure(text="Consultando el clima...")
        def trabajo():
            try:
                respuesta = requests.get("https://api.open-meteo.com/v1/forecast",
                                         params={"latitude": CAMPUS[0], "longitude": CAMPUS[1],
                                                 "current": "temperature_2m,precipitation,wind_speed_10m",
                                                 "timezone": "America/Mexico_City"}, timeout=8)
                respuesta.raise_for_status()
                actual = respuesta.json()["current"]
                texto = (f"{actual['temperature_2m']} °C  ·  lluvia {actual['precipitation']} mm  ·  "
                         f"viento {actual['wind_speed_10m']} km/h\nÚltima observación: {actual['time']}")
            except Exception:
                texto = "No se pudo consultar el clima. Las rutas y gráficas siguen disponibles."
            self.after(0, lambda: self.clima.configure(text=texto))
        threading.Thread(target=trabajo, daemon=True).start()


class AsistenteIA(Pagina):
    def construir(self):
        self.encabezado("AYUDA", "Asistente con IA",
                        "Consulta los datos de esta demo. Para preguntas libres puedes usar una clave temporal de OpenAI.")
        t = tarjeta(self.cuerpo)
        t.pack(fill="x", padx=28, pady=(0, 14))
        ctk.CTkLabel(t, text="Preguntas rápidas · disponibles sin internet", text_color=NAVY,
                     font=F["h3"]).pack(anchor="w", padx=20, pady=(16, 8))
        botones = ctk.CTkFrame(t, fg_color="transparent")
        botones.pack(anchor="w", padx=20, pady=(0, 14))
        for texto, clave in [("¿Cuántas rutas hay?", "rutas"), ("¿Qué ocupación tienen?", "ocupacion"),
                             ("¿Cómo funciona el seguimiento?", "seguimiento")]:
            boton(botones, texto, lambda q=clave: self._rapida(q), "borde").pack(side="left", padx=(0, 8))
        consulta = tarjeta(self.cuerpo)
        consulta.pack(fill="x", padx=28, pady=(0, 14))
        ctk.CTkLabel(consulta, text="Pregunta libre con IA (opcional)", text_color=NAVY,
                     font=F["h3"]).pack(anchor="w", padx=20, pady=(16, 4))
        ctk.CTkLabel(consulta, text="La clave se usa solo en memoria durante esta sesión. También puedes definir OPENAI_API_KEY en tu equipo.",
                     text_color=MUTED, font=F["xs"], wraplength=850, justify="left").pack(anchor="w", padx=20)
        self.clave = entrada(consulta, "Clave temporal de OpenAI (opcional)")
        self.clave.configure(show="*")
        self.clave.pack(fill="x", padx=20, pady=(10, 6))
        self.pregunta = entrada(consulta, "Escribe una pregunta sobre las rutas escolares")
        self.pregunta.pack(fill="x", padx=20, pady=6)
        boton(consulta, "Preguntar a la IA", self._preguntar).pack(anchor="w", padx=20, pady=(6, 16))
        self.respuesta = ctk.CTkLabel(self.cuerpo, text="Selecciona una pregunta rápida para comenzar.",
                                      text_color=NAVY, font=F["p"], wraplength=850, justify="left")
        self.respuesta.pack(anchor="w", padx=28, pady=(0, 24))

    def _rapida(self, clave):
        rutas = self.app.sim.rutas
        if clave == "rutas":
            texto = f"Hay {len(rutas)} rutas calculadas: " + (", ".join(rutas) or "ninguna todavía") + "."
        elif clave == "ocupacion":
            texto = " · ".join(f"{c}: {len(r.paradas)}/{CAPACIDAD_CAMION} lugares" for c, r in rutas.items()) or "Aún no hay rutas."
        else:
            texto = "El mapa reproduce posiciones simuladas. No utiliza GPS real ni predice la hora de llegada."
        self.respuesta.configure(text=texto)

    def _preguntar(self):
        clave = self.clave.get().strip() or os.environ.get("OPENAI_API_KEY", "").strip()
        pregunta = self.pregunta.get().strip()
        if not pregunta or not clave:
            self.respuesta.configure(text="Escribe una pregunta y proporciona una clave temporal o configura OPENAI_API_KEY.")
            return
        self.respuesta.configure(text="Consultando...")
        contexto = "; ".join(f"Ruta {c}: {r.turno}, {len(r.paradas)} alumnos, {r.km:.1f} km aproximados"
                              for c, r in self.app.sim.rutas.items())
        def trabajo():
            try:
                if not HAS_REQ:
                    raise RuntimeError("Falta la biblioteca requests")
                res = requests.post("https://api.openai.com/v1/responses",
                                    headers={"Authorization": f"Bearer {clave}"},
                                    json={"model": "gpt-4.1-mini", "input": [
                                        {"role": "system", "content": "Responde en español y brevemente sobre esta demo de transporte escolar. El seguimiento es simulado, la distancia es en línea recta y la cuota es de prueba. Datos: " + contexto},
                                        {"role": "user", "content": pregunta}]}, timeout=20)
                res.raise_for_status()
                data = res.json()
                texto = " ".join(p.get("text", "") for item in data.get("output", [])
                                 for p in item.get("content", []) if p.get("type") == "output_text")
                if not texto:
                    raise RuntimeError("Respuesta vacía")
            except Exception:
                texto = "No se pudo consultar la IA. Las preguntas rápidas funcionan sin conexión."
            self.after(0, lambda: self.respuesta.configure(text=texto))
        threading.Thread(target=trabajo, daemon=True).start()


# Inicio de sesión

class Login(ctk.CTkFrame):
    def __init__(self, app):
        super().__init__(app, fg_color=BG, corner_radius=0)
        self.app = app
        marco = tarjeta(self)
        marco.place(relx=0.5, rely=0.5, anchor="center", relwidth=0.86, relheight=0.82)
        izquierda = ctk.CTkFrame(marco, fg_color=NAVY, corner_radius=20)
        izquierda.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(izquierda, text="BUSSFY  /  LEÓN", text_color=YELLOW,
                     font=F["eti"]).pack(anchor="w", padx=38, pady=(40, 14))
        ctk.CTkLabel(izquierda, text="El trayecto escolar,\nmás claro para todos.",
                     text_color="white", font=F["hero"], justify="left").pack(anchor="w", padx=38)
        ctk.CTkLabel(izquierda,
                     text="Rutas organizadas para la escuela. Información clara para cada familia.",
                     text_color="#C9D8E8", font=F["p"], wraplength=460,
                     justify="left").pack(anchor="w", padx=38, pady=(12, 10))
        imagen_bus(izquierda, 560, 270).pack(fill="x", padx=16, pady=(8, 0))
        ctk.CTkLabel(izquierda, text="●  Rutas por turno     ●  Paradas ordenadas     ●  Demo simulada",
                     text_color="#B8CADD", font=F["sm"], wraplength=460).pack(anchor="w", padx=38, pady=(0, 24))
        t = ctk.CTkFrame(marco, fg_color=CARD, width=430, corner_radius=20)
        t.pack(side="right", fill="y")
        t.pack_propagate(False)
        ctk.CTkLabel(t, text="ACCESO A LA DEMO", text_color=BLUE,
                     font=F["eti"]).pack(anchor="w", padx=38, pady=(48, 8))
        ctk.CTkLabel(t, text="Bienvenido a Bussfy", text_color=NAVY,
                     font=F["h1"]).pack(anchor="w", padx=38)
        ctk.CTkLabel(t, text="Elige qué experiencia quieres mostrar.", text_color=MUTED,
                     font=F["p"]).pack(anchor="w", padx=38, pady=(4, 28))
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
        ctk.CTkLabel(t, text="Datos de ejemplo · recorrido simulado", text_color=MUTED,
                     font=F["xs"]).pack(pady=(0, 24))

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



# Ventana principal

MENU_PADRE = [("Inicio", Inicio), ("Seguimiento simulado", Seguimiento), ("Mi hijo", MiHijo),
              ("Pagos", Pagos),
              ("Problema y propuesta", Propuesta)]
MENU_ESCUELA = [("Inicio", Inicio), ("Seguimiento simulado", Seguimiento), ("Alumnos", MiHijo),
                ("1) Problema y propuesta", Propuesta), ("2) Registrar domicilio", Registro),
                ("3) Domicilios y rutas (CSV)", Domicilios), ("4) Indicadores", Indicadores),
                ("5) Mapas y distancias (API)", Mapas), ("Pagos", Pagos)]


class App(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode("light")
        super().__init__()
        self.title(APP_TITULO)
        self.geometry("1366x736")
        self.minsize(1120, 720)
        self.configure(fg_color=BG)
        F.update({
            "hero": ctk.CTkFont(size=32, weight="bold"),
            "h1": ctk.CTkFont(size=28, weight="bold"), "h2": ctk.CTkFont(size=20, weight="bold"),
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
        self.actualizando_calles = False

    def actualizar_calles(self):
        if self.actualizando_calles:
            return
        if not HAS_REQ:
            messagebox.showwarning("Sin conexión", "Instala las dependencias. Se conservan las rutas locales.")
            return
        self.actualizando_calles = True
        rutas = list(self.datos.rutas().values())
        if hasattr(self.actual, "l_calles"):
            self.actual.l_calles.configure(text="Consultando trazados por calles…")
        def trabajo():
            cache = leer_calles()
            errores = 0
            for r in rutas:
                try:
                    cache[clave_ruta(r.puntos)] = consultar_calles(r.puntos)
                except Exception:
                    errores += 1
            try:
                os.makedirs(ASSETS, exist_ok=True)
                temporal = CACHE_RUTAS + ".tmp"
                with open(temporal, "w", encoding="utf-8") as archivo:
                    json.dump(cache, archivo)
                os.replace(temporal, CACHE_RUTAS)
            except OSError:
                errores += 1
            def terminar():
                self.actualizando_calles = False
                self.sim.reiniciar()
                if self.actual:
                    self.actual.refrescar()
                if errores:
                    messagebox.showwarning("Consulta incompleta", "No se pudieron actualizar todos los trazados. Se conservan los guardados; las rutas nuevas sin caché se indican como aproximadas.")
            self.after(0, terminar)
        threading.Thread(target=trabajo, daemon=True).start()

    def _estilo_tablas(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.layout("App.Treeview", [("App.Treeview.treearea", {"sticky": "nswe"})])
        s.configure("App.Treeview", background=CARD, fieldbackground=CARD, foreground=NAVY,
                    rowheight=36, borderwidth=0, font=("Segoe UI", 10))
        s.configure("App.Treeview.Heading", background="#F3F4EF", foreground=NAVY, relief="flat",
                    font=("Segoe UI", 10, "bold"), padding=9)
        s.map("App.Treeview", background=[("selected", "#FFE8A3")], foreground=[("selected", NAVY)])
        s.map("App.Treeview.Heading", background=[("active", "#E3E5DE")])

    def _tick(self):
        try:
            self.sim.paso(1.0)
            if self.actual is not None and hasattr(self.actual, "tick"):
                self.actual.tick()
        except Exception as ex:  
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
        ctk.CTkLabel(marca, text=" B ", fg_color=YELLOW, corner_radius=8, text_color=NAVY,
                     font=F["h4"], height=34).pack(side="left")
        txt = ctk.CTkFrame(marca, fg_color="transparent")
        txt.pack(side="left", padx=10)
        ctk.CTkLabel(txt, text="Bussfy", text_color="white", font=F["h4"]).pack(anchor="w")
        ctk.CTkLabel(txt, text="León · ciclo 2026", text_color="#9FB0C6", font=F["xs"]).pack(anchor="w")

        self.botones = {}
        navegacion = ctk.CTkScrollableFrame(lateral, fg_color="transparent", height=370)
        navegacion.pack(fill="both", expand=True, padx=2)
        for nombre, _ in self.menu:
            b = ctk.CTkButton(navegacion, text=nombre, anchor="w", height=38, corner_radius=10, font=F["nav"],
                              fg_color="transparent", hover_color=NAVY2, text_color="white",
                              command=lambda n=nombre: self.ir(n))
            b.pack(fill="x", padx=8, pady=2)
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

