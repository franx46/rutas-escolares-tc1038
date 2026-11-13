"""Actividad Mi primera aplicación con IA. La clave solo vive en memoria."""
import queue
import threading
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText
import requests

URL = "https://openrouter.ai/api/v1/chat/completions"
MODELO = "nvidia/nemotron-3.5-lightning:free"


def consultar_openrouter(api_key, pregunta):
    """Envía la solicitud y devuelve el texto de la primera respuesta."""
    respuesta = requests.post(
        URL,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"model": MODELO, "messages": [{"role": "user", "content": pregunta}],
              "max_tokens": 1000},
        timeout=120,
    )
    respuesta.raise_for_status()
    texto = respuesta.json()["choices"][0]["message"]["content"]
    return texto or "(El modelo no devolvió texto)"


def open_win_ia(parent):
    win = tk.Toplevel(parent)
    win.title("Mi primera aplicación con IA")
    win.geometry("650x520")
    frm = ttk.Frame(win, padding=16)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text="API Key de OpenRouter:").pack(anchor="w")
    campo_clave = ttk.Entry(frm, show="*")
    campo_clave.pack(fill="x", pady=(4, 12))
    ttk.Label(frm, text="Escribe tu pregunta:").pack(anchor="w")
    campo_pregunta = ScrolledText(frm, height=4, wrap="word")
    campo_pregunta.pack(fill="x", pady=(4, 12))
    ttk.Label(frm, text="Respuesta de la IA:").pack(anchor="w")
    campo_respuesta = ScrolledText(frm, height=12, wrap="word", state="disabled")
    campo_respuesta.pack(fill="both", expand=True, pady=(4, 8))
    estado = ttk.Label(frm, text="Listo para preguntar")
    estado.pack(anchor="w")
    resultados = queue.Queue()

    def mostrar(texto):
        campo_respuesta.configure(state="normal")
        campo_respuesta.delete("1.0", "end")
        campo_respuesta.insert("end", texto)
        campo_respuesta.configure(state="disabled")

    def consultar(api_key, pregunta):
        try:
            resultados.put(("ok", consultar_openrouter(api_key, pregunta)))
        except requests.exceptions.Timeout:
            resultados.put(("error", "Se agotó el tiempo de espera."))
        except requests.exceptions.HTTPError as error:
            codigo = error.response.status_code if error.response is not None else "desconocido"
            resultados.put(("error", f"OpenRouter devolvió HTTP {codigo}."))
        except requests.exceptions.RequestException:
            resultados.put(("error", "No se pudo conectar. Revisa Internet e intenta de nuevo."))
        except (ValueError, KeyError, IndexError, TypeError):
            resultados.put(("error", "La respuesta no tiene el formato esperado."))

    def revisar_respuesta():
        if not win.winfo_exists():
            return
        try:
            tipo, texto = resultados.get_nowait()
        except queue.Empty:
            win.after(150, revisar_respuesta)
            return
        mostrar(texto)
        estado.configure(text="Consulta terminada" if tipo == "ok" else "Ocurrió un error")
        boton.configure(state="normal")

    def enviar():
        api_key = campo_clave.get().strip()
        pregunta = campo_pregunta.get("1.0", "end").strip()
        if not api_key or not pregunta:
            estado.configure(text="Escribe tu API Key y una pregunta.")
            return
        boton.configure(state="disabled")
        estado.configure(text="Consultando a la IA...")
        mostrar("")
        threading.Thread(target=consultar, args=(api_key, pregunta), daemon=True).start()
        revisar_respuesta()

    boton = ttk.Button(frm, text="Preguntar a la IA", command=enviar)
    boton.pack(pady=8)
    return win


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()
    open_win_ia(root)
    root.mainloop()
