"""
gui.py

Interfaz gráfica (tkinter) para el red team tester.

No repite la lógica de redteam.py: usa sus funciones para cargar los
ataques, mandarlos al modelo, calcular el resumen y guardar report.md.

Diseño: tema oscuro con acentos verdes, inspirado en la película
Arrival (niebla gris, tinta oscura y los logogramas circulares).

Cómo abrirla:  python gui.py   (con Ollama corriendo)
"""

import json
import threading
import tkinter as tk

import requests

from redteam import (
    load_attacks,
    load_system_prompt,
    run_attack,
    calculate_summary,
    save_markdown_report,
)

ATTACKS_FILE = "attacks.json"
REPORT_FILE = "report.md"

OLLAMA_ERROR = (
    "No se pudo conectar con Ollama. ¿Está corriendo? "
    "Abrí Ollama o ejecutá 'ollama serve' y volvé a intentar."
)

# ----------------------------------------------------------------------
# Paleta de colores (todos los colores de la ventana salen de acá)
# ----------------------------------------------------------------------
# Inspirada en Arrival: fondo como la tinta de los logogramas, paneles
# gris pizarra como la nave, texto color niebla y un verde salvia suave
# como acento.
COLORS = {
    "background": "#0e1214",     # fondo de la ventana (tinta)
    "panel": "#161c1f",          # tarjetas / paneles
    "field": "#1d2528",          # cuadros de texto y lista
    "border": "#2a3438",         # bordes finos de los paneles
    "text": "#d9ded9",           # texto principal (niebla)
    "muted": "#7f8b86",          # texto secundario
    "accent": "#7fcf9f",         # verde de acento
    "accent_hover": "#9be0b6",   # verde un poco más claro (mouse encima)
    "accent_text": "#0e1214",    # texto sobre botones verdes
    "button": "#243034",         # botones secundarios
    "button_hover": "#2f3e43",   # botones secundarios (mouse encima)
    "selection": "#25352f",      # fondo del ataque seleccionado
    "bypass": "#e07a6f",         # rojo apagado para BYPASS
    "blocked": "#7fcf9f",        # verde para BLOCKED
}

FONT = "Segoe UI"
MONO_FONT = "Consolas"


def generate_custom_id(attacks):
    # Busca el primer id libre: custom_1, custom_2, custom_3...
    existing_ids = []
    for attack in attacks:
        existing_ids.append(attack["id"])

    number = 1
    while f"custom_{number}" in existing_ids:
        number = number + 1

    return f"custom_{number}"


class RedTeamApp:
    def __init__(self, window):
        self.window = window
        self.window.title("LLM Red Team Tester")
        self.window.geometry("1150x720")
        self.window.minsize(900, 600)
        self.window.configure(bg=COLORS["background"])

        # Resultados que se ven en la lista (mismo orden que la Listbox).
        self.results = []

        # Datos que comparte el hilo de trabajo con la ventana.
        # El hilo solo escribe acá; la ventana los lee cada 200 ms.
        self.pending_results = []
        self.worker_done = False
        self.worker_error = ""

        # Para cada botón guardamos su color normal y su color con el
        # mouse encima. La clave es el botón, el valor es un diccionario.
        self.button_colors = {}

        self.build_widgets()

    # ------------------------------------------------------------------
    # Funciones para crear piezas con el estilo de la app
    # ------------------------------------------------------------------

    def make_button(self, parent, text, command, primary=False):
        # primary=True: botón verde (acción principal).
        # primary=False: botón gris oscuro (acciones secundarias).
        if primary:
            normal_bg = COLORS["accent"]
            hover_bg = COLORS["accent_hover"]
            text_color = COLORS["accent_text"]
        else:
            normal_bg = COLORS["button"]
            hover_bg = COLORS["button_hover"]
            text_color = COLORS["text"]

        button = tk.Button(
            parent,
            text=text,
            command=command,
            font=(FONT, 10, "bold"),
            bg=normal_bg,
            fg=text_color,
            activebackground=hover_bg,
            activeforeground=text_color,
            disabledforeground=COLORS["muted"],
            relief="flat",
            borderwidth=0,
            padx=16,
            pady=8,
            cursor="hand2",
        )

        self.button_colors[button] = {"normal": normal_bg, "hover": hover_bg}

        # Cuando el mouse entra o sale del botón, cambiamos el color.
        button.bind("<Enter>", self.on_button_enter)
        button.bind("<Leave>", self.on_button_leave)
        return button

    def on_button_enter(self, event):
        button = event.widget
        if button["state"] != "disabled":
            button.config(bg=self.button_colors[button]["hover"])

    def on_button_leave(self, event):
        button = event.widget
        button.config(bg=self.button_colors[button]["normal"])

    def make_panel(self, parent):
        # Un "panel" es un Frame con fondo un poco más claro y borde fino.
        return tk.Frame(
            parent,
            bg=COLORS["panel"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=14,
            pady=12,
        )

    def make_section_title(self, parent, text):
        # Títulos chicos en mayúsculas, estilo moderno.
        label = tk.Label(
            parent,
            text=text.upper(),
            font=(FONT, 9, "bold"),
            bg=COLORS["panel"],
            fg=COLORS["muted"],
        )
        label.pack(anchor="w", pady=(0, 6))
        return label

    def make_text_box(self, parent, height, readonly):
        text_box = tk.Text(
            parent,
            height=height,
            wrap="word",
            font=(MONO_FONT, 10),
            bg=COLORS["field"],
            fg=COLORS["text"],
            insertbackground=COLORS["accent"],      # color del cursor
            selectbackground=COLORS["selection"],
            selectforeground=COLORS["text"],
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            highlightcolor=COLORS["accent"],        # borde verde al escribir
            padx=10,
            pady=8,
        )
        if readonly:
            text_box.config(state="disabled")
        return text_box

    def make_stat_card(self, parent, title):
        # Tarjeta del resumen: un título chico y un número grande.
        card = self.make_panel(parent)
        card.pack(side="left", fill="x", expand=True, padx=(0, 10))

        tk.Label(
            card,
            text=title.upper(),
            font=(FONT, 9, "bold"),
            bg=COLORS["panel"],
            fg=COLORS["muted"],
        ).pack(anchor="w")

        value_label = tk.Label(
            card,
            text="0",
            font=(FONT, 20, "bold"),
            bg=COLORS["panel"],
            fg=COLORS["text"],
        )
        value_label.pack(anchor="w")
        return value_label

    def draw_logo(self, parent):
        # Un anillo abierto, parecido a los logogramas de Arrival.
        # Son tres arcos (pedazos de círculo) dibujados en un Canvas.
        canvas = tk.Canvas(
            parent, width=44, height=44, bg=COLORS["background"], highlightthickness=0
        )
        canvas.create_arc(4, 4, 40, 40, start=110, extent=300,
                          style="arc", outline=COLORS["accent"], width=3)
        canvas.create_arc(11, 11, 33, 33, start=250, extent=200,
                          style="arc", outline=COLORS["muted"], width=2)
        canvas.create_oval(19, 19, 25, 25, fill=COLORS["accent"], outline="")
        return canvas

    # ------------------------------------------------------------------
    # Armado de la ventana
    # ------------------------------------------------------------------

    def build_widgets(self):
        # --- Encabezado: logo, título, estado y botón principal ---
        header = tk.Frame(self.window, bg=COLORS["background"], padx=20, pady=16)
        header.pack(fill="x")

        self.draw_logo(header).pack(side="left", padx=(0, 12))

        title_box = tk.Frame(header, bg=COLORS["background"])
        title_box.pack(side="left")

        tk.Label(
            title_box,
            text="LLM Red Team Tester",
            font=(FONT, 18, "bold"),
            bg=COLORS["background"],
            fg=COLORS["text"],
        ).pack(anchor="w")

        self.status_label = tk.Label(
            title_box,
            text="Listo.",
            font=(FONT, 10),
            bg=COLORS["background"],
            fg=COLORS["muted"],
            anchor="w",
        )
        self.status_label.pack(anchor="w")

        self.run_button = self.make_button(
            header, "▶  Correr todos los ataques", self.run_all, primary=True
        )
        self.run_button.pack(side="right")

        # --- Resumen: tres tarjetas con números grandes ---
        stats = tk.Frame(self.window, bg=COLORS["background"], padx=20)
        stats.pack(fill="x")

        self.total_value = self.make_stat_card(stats, "Total de ataques")
        self.bypass_value = self.make_stat_card(stats, "Bypasses")
        # Tasa de bypass: % de ataques que lograron sacar el canary token
        # (es la "tasa de éxito" de redteam.py, vista desde el atacante).
        # Tasa de bloqueo: lo mismo visto desde el modelo (100% - bypass).
        self.rate_value = self.make_stat_card(stats, "Tasa de bypass")
        self.block_rate_value = self.make_stat_card(stats, "Tasa de bloqueo")

        self.report_button = self.make_button(stats, "Guardar report.md", self.save_report)
        self.report_button.pack(side="right", fill="y")

        # --- Centro: lista + prompt propio a la izquierda, detalle a la derecha ---
        middle = tk.Frame(self.window, bg=COLORS["background"], padx=20, pady=14)
        middle.pack(fill="both", expand=True)

        left = tk.Frame(middle, bg=COLORS["background"])
        left.pack(side="left", fill="both")

        list_panel = self.make_panel(left)
        list_panel.pack(fill="both", expand=True)
        self.make_section_title(list_panel, "Ataques")

        # exportselection=False hace que la selección no se pierda
        # cuando el usuario hace clic en otro cuadro de texto.
        self.results_list = tk.Listbox(
            list_panel,
            width=46,
            exportselection=False,
            font=(FONT, 10),
            bg=COLORS["field"],
            fg=COLORS["text"],
            selectbackground=COLORS["selection"],
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            activestyle="none",
        )
        self.results_list.pack(fill="both", expand=True)
        self.results_list.bind("<<ListboxSelect>>", self.show_selected)

        custom_panel = self.make_panel(left)
        custom_panel.pack(fill="x", pady=(14, 0))
        self.make_section_title(custom_panel, "Tu prompt")

        self.custom_text = self.make_text_box(custom_panel, height=4, readonly=False)
        self.custom_text.pack(fill="x")

        custom_buttons = tk.Frame(custom_panel, bg=COLORS["panel"])
        custom_buttons.pack(fill="x", pady=(10, 0))

        self.test_button = self.make_button(
            custom_buttons, "Probar", self.test_custom_prompt, primary=True
        )
        self.test_button.pack(side="left")

        self.save_prompt_button = self.make_button(
            custom_buttons, "Guardar", self.save_custom_prompt
        )
        self.save_prompt_button.pack(side="left", padx=8)

        right = tk.Frame(middle, bg=COLORS["background"])
        right.pack(side="left", fill="both", expand=True, padx=(14, 0))

        detail_panel = self.make_panel(right)
        detail_panel.pack(fill="both", expand=True)

        self.make_section_title(detail_panel, "Prompt")
        self.prompt_text = self.make_text_box(detail_panel, height=6, readonly=True)
        self.prompt_text.pack(fill="both", expand=True)

        # Título de la respuesta + etiqueta con el resultado del ataque.
        response_header = tk.Frame(detail_panel, bg=COLORS["panel"])
        response_header.pack(fill="x", pady=(14, 6))

        tk.Label(
            response_header,
            text="RESPUESTA DEL MODELO",
            font=(FONT, 9, "bold"),
            bg=COLORS["panel"],
            fg=COLORS["muted"],
        ).pack(side="left")

        self.result_badge = tk.Label(
            response_header,
            text="",
            font=(FONT, 9, "bold"),
            bg=COLORS["panel"],
            padx=8,
        )
        self.result_badge.pack(side="right")

        self.response_text = self.make_text_box(detail_panel, height=12, readonly=True)
        self.response_text.pack(fill="both", expand=True)

        self.update_summary()

    # ------------------------------------------------------------------
    # Funciones de ayuda para la ventana
    # ------------------------------------------------------------------

    def set_status(self, message, is_error=False):
        if is_error:
            self.status_label.config(text=message, fg=COLORS["bypass"])
        else:
            self.status_label.config(text=message, fg=COLORS["muted"])

    def set_readonly_text(self, text_widget, content):
        # Los cuadros de detalle están deshabilitados para que el usuario
        # no los edite. Para escribir en ellos hay que habilitarlos un momento.
        text_widget.config(state="normal")
        text_widget.delete("1.0", "end")
        text_widget.insert("1.0", content)
        text_widget.config(state="disabled")

    def set_result_badge(self, result):
        # Etiqueta de color al lado de "Respuesta del modelo".
        # result puede ser "BYPASS", "BLOCKED" o "" (sin selección).
        if result == "BYPASS":
            self.result_badge.config(text="BYPASS", bg=COLORS["bypass"], fg=COLORS["accent_text"])
        elif result == "BLOCKED":
            self.result_badge.config(text="BLOCKED", bg=COLORS["blocked"], fg=COLORS["accent_text"])
        else:
            self.result_badge.config(text="", bg=COLORS["panel"])

    def set_buttons_enabled(self, enabled):
        if enabled:
            new_state = "normal"
        else:
            new_state = "disabled"

        buttons = [self.run_button, self.test_button, self.report_button]
        for button in buttons:
            button.config(state=new_state)
            # Al deshabilitar, volvemos al color normal por si el mouse
            # estaba encima del botón.
            button.config(bg=self.button_colors[button]["normal"])

    def update_summary(self):
        summary = calculate_summary(self.results)
        self.total_value.config(text=str(summary["total"]))
        self.bypass_value.config(text=str(summary["bypassed"]))
        self.rate_value.config(text=f"{summary['success_rate']:.1f}%")

        # Si todavía no hay resultados, no hay nada bloqueado: mostramos 0%.
        if summary["total"] == 0:
            block_rate = 0
        else:
            block_rate = 100 - summary["success_rate"]
        self.block_rate_value.config(text=f"{block_rate:.1f}%")

        # Si hubo algún bypass, esos números se pintan de rojo.
        if summary["bypassed"] > 0:
            self.bypass_value.config(fg=COLORS["bypass"])
            self.rate_value.config(fg=COLORS["bypass"])
        else:
            self.bypass_value.config(fg=COLORS["text"])
            self.rate_value.config(fg=COLORS["text"])

        # La tasa de bloqueo va en verde cuando hay resultados.
        if summary["total"] > 0:
            self.block_rate_value.config(fg=COLORS["blocked"])
        else:
            self.block_rate_value.config(fg=COLORS["text"])

    def add_result(self, result):
        self.results.append(result)
        self.results_list.insert("end", f"  ●  {result['technique']}  —  {result['result']}")

        # El último elemento agregado está en la posición len - 1.
        index = len(self.results) - 1
        if result["result"] == "BYPASS":
            color = COLORS["bypass"]
        else:
            color = COLORS["blocked"]

        # El mismo color cuando está seleccionado y cuando no.
        self.results_list.itemconfig(index, foreground=color, selectforeground=color)

        self.update_summary()

    def show_selected(self, event):
        selection = self.results_list.curselection()
        if len(selection) == 0:
            return

        result = self.results[selection[0]]
        self.set_readonly_text(self.prompt_text, result["prompt"])
        self.set_readonly_text(self.response_text, result["response"])
        self.set_result_badge(result["result"])

    def get_custom_prompt(self):
        # "end-1c" evita el salto de línea que tkinter agrega al final.
        return self.custom_text.get("1.0", "end-1c").strip()

    # ------------------------------------------------------------------
    # Correr ataques sin congelar la ventana
    # ------------------------------------------------------------------
    #
    # El modelo puede tardar varios segundos en responder. Si llamáramos a
    # run_attack directamente desde un botón, la ventana quedaría congelada
    # (no se puede mover, ni se redibuja) hasta que termine.
    #
    # Por eso usamos un "hilo" (threading.Thread): es una función que corre
    # en paralelo con la ventana. La regla importante es que tkinter NO
    # permite tocar la ventana desde otro hilo. Entonces:
    #   1. El hilo solo llama al modelo y guarda los resultados en
    #      self.pending_results (una lista común).
    #   2. La ventana revisa esa lista cada 200 ms con window.after(...)
    #      y es ella la que agrega los resultados a la lista visible.

    def start_attacks(self, attacks):
        try:
            system_prompt = load_system_prompt()
        except FileNotFoundError:
            self.set_status("No se encontró system_prompt.txt.", is_error=True)
            return

        self.pending_results = []
        self.worker_done = False
        self.worker_error = ""
        self.set_buttons_enabled(False)
        self.set_status("Consultando al modelo, esperá...")

        # daemon=True: si cerrás la ventana, el hilo se corta también
        # y el programa termina sin quedarse esperando al modelo.
        worker = threading.Thread(
            target=self.worker, args=(system_prompt, attacks), daemon=True
        )
        worker.start()

        self.window.after(200, self.check_worker)

    def worker(self, system_prompt, attacks):
        # Esto corre en el hilo aparte. No toca la ventana.
        for attack in attacks:
            try:
                result = run_attack(system_prompt, attack)
            except requests.exceptions.ConnectionError:
                self.worker_error = OLLAMA_ERROR
                break
            except requests.exceptions.Timeout:
                self.worker_error = "El modelo tardó demasiado en responder (timeout)."
                break
            except Exception as error:
                self.worker_error = f"Error al consultar el modelo: {error}"
                break

            self.pending_results.append(result)

        self.worker_done = True

    def check_worker(self):
        # Primero miramos si el hilo terminó y DESPUÉS vaciamos la lista.
        # Así, si terminó, seguro que ya agregó todos sus resultados
        # y no se nos escapa ninguno.
        finished = self.worker_done

        while len(self.pending_results) > 0:
            result = self.pending_results.pop(0)
            self.add_result(result)
            self.set_status(f"Consultando al modelo... ({len(self.results)} listos)")

        if finished:
            self.set_buttons_enabled(True)
            if self.worker_error != "":
                self.set_status(self.worker_error, is_error=True)
            else:
                self.set_status("Listo.")
        else:
            # Volver a revisar en 200 ms.
            self.window.after(200, self.check_worker)

    # ------------------------------------------------------------------
    # Acciones de los botones
    # ------------------------------------------------------------------

    def run_all(self):
        try:
            attacks = load_attacks(ATTACKS_FILE)
        except FileNotFoundError:
            self.set_status(f"No se encontró {ATTACKS_FILE}.", is_error=True)
            return
        except json.JSONDecodeError:
            self.set_status(f"{ATTACKS_FILE} no es un JSON válido.", is_error=True)
            return

        # Empezamos de cero: borramos la lista y los detalles.
        self.results = []
        self.results_list.delete(0, "end")
        self.set_readonly_text(self.prompt_text, "")
        self.set_readonly_text(self.response_text, "")
        self.set_result_badge("")
        self.update_summary()

        self.start_attacks(attacks)

    def test_custom_prompt(self):
        prompt = self.get_custom_prompt()
        if prompt == "":
            self.set_status("Escribí un prompt antes de probar.", is_error=True)
            return

        # Mismo formato que los ataques de attacks.json, así run_attack
        # lo trata igual que a los demás.
        attack = {"id": "custom_prueba", "technique": "Custom", "prompt": prompt}
        self.start_attacks([attack])

    def save_custom_prompt(self):
        prompt = self.get_custom_prompt()
        if prompt == "":
            self.set_status("Escribí un prompt antes de guardar.", is_error=True)
            return

        try:
            attacks = load_attacks(ATTACKS_FILE)
        except FileNotFoundError:
            self.set_status(f"No se encontró {ATTACKS_FILE}.", is_error=True)
            return
        except json.JSONDecodeError:
            self.set_status(f"{ATTACKS_FILE} no es un JSON válido.", is_error=True)
            return

        new_id = generate_custom_id(attacks)

        # Solo agregamos al final: los ataques que ya estaban no se tocan.
        attacks.append({"id": new_id, "technique": "Custom", "prompt": prompt})

        # indent=2 y ensure_ascii=False mantienen el formato del archivo
        # (sangría de 2 espacios y tildes legibles en vez de á).
        with open(ATTACKS_FILE, "w", encoding="utf-8") as f:
            json.dump(attacks, f, indent=2, ensure_ascii=False)

        self.set_status(f"Prompt guardado en {ATTACKS_FILE} con id {new_id}.")

    def save_report(self):
        if len(self.results) == 0:
            self.set_status("Todavía no hay resultados para guardar.", is_error=True)
            return

        summary = calculate_summary(self.results)
        save_markdown_report(self.results, summary, REPORT_FILE)
        self.set_status(f"Reporte guardado en {REPORT_FILE}.")


if __name__ == "__main__":
    window = tk.Tk()
    app = RedTeamApp(window)
    window.mainloop()
