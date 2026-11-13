# Rutas escolares

Prototipo en Python para registrar domicilios de alumnos, formar rutas por turno y
mostrar el recorrido en una interfaz. El seguimiento, los pagos y los datos de
ejemplo son simulados. La sección de clima consulta Open-Meteo.

## Ejecutar

Desde la carpeta del proyecto, en Windows:

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

Para probar la lógica:

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests
```

## Uso rápido

Entra como Escuela para registrar un domicilio o importar `data/domicilios_prueba.csv`.
Consulta las rutas y los indicadores. Entra como Padre para ver el seguimiento
simulado de un alumno. También hay una sección de clima con tres gráficas y otra
para consultar OpenRouter con una clave personal. La clave se escribe dentro de la
app; si se pulsa «Guardar clave», se guarda en las credenciales del equipo.

El prototipo no usa GPS real ni demuestra una reducción de tráfico. Los registros
creados al ejecutar la app se guardan en `datos/`.
