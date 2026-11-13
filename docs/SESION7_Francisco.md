# Sesión 7 · Francisco

La consulta de Open-Meteo para León pide temperatura, probabilidad de
lluvia y humedad de hoy y mañana. Hay un filtro de 06:00 a 09:00 para ver las
horas de entrada a la escuela.

La gráfica de línea muestra la temperatura por hora, la de barras la probabilidad
de lluvia y la de dispersión compara temperatura con humedad. `fetch_data()`
consulta la API, `procesar_datos()` organiza el JSON, `filtrar_horas()` aplica el
filtro, `guardar_csv()` guarda los registros y `crear_figura()` dibuja las gráficas.

Estos datos sirven para prepararse para el traslado; no miden tráfico ni retrasos.
