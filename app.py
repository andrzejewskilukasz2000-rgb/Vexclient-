import os
import queue
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import __version__, game, modrinth
from .auth import Account
from .config import Config, total_ram_gb

BG = "#0b0c10"
PANEL = "#14161c"
CARD = "#1c1f27"
ACCENT = "#7c5cff"
HOVER = "#6848ee"
MUTED = "#9aa0ae"
LOADERS = {"Fabric": "fabric", "Vanilla": "vanilla"}


def label(parent, text="", size=14, bold=False, color="#ffffff", **kwargs):
    font = ctk.CTkFont("Segoe UI", size, "bold" if bold else "normal")
    return ctk.CTkLabel(parent, text=text, font=font, text_color=color, anchor="w", **kwargs)


def button(parent, text, action, primary=True, **kwargs):
    return ctk.CTkButton(
        parent,
        text=text,
        command=action,
        fg_color=ACCENT if primary else CARD,
        hover_color=HOVER if primary else "#2a2e39",
        corner_radius=8,
        **kwargs,
    )


def card(parent):
    frame = ctk.CTkFrame(parent, fg_color=PANEL, corner_radius=12)
    frame.pack(fill="x", pady=(0, 12))
    return frame


class VexApp(ctk.CTk):
    def __init__(self, online: bool = True):
        ctk.set_appearance_mode("dark")
        super().__init__(fg_color=BG)
        self.title("Vex Client")
        self.geometry("1020x680")
        self.minsize(900, 600)
        if getattr(sys, "frozen", False):
            self.iconbitmap(sys.executable)

        self.config_data = Config()
        self.account = Account()
        self.events: queue.Queue = queue.Queue()
        self.online = online
        self.progress = {"text": "Gotowy", "value": 0, "max": 0}
        self.login_cancel: threading.Event | None = None
        self.game_busy = False
        self.mods_busy = False
        self.selected: dict[str, str] = {}
        self.search_id = 0
        self.version_id = 0
        self.search_offset = 0
        self.last_query = ""

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.sidebar = ctk.CTkFrame(self, width=200, fg_color=PANEL, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.pack_propagate(False)
        label(self.sidebar, "VEX CLIENT", 22, True, ACCENT).pack(padx=20, pady=(26, 28), fill="x")
        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew", padx=24, pady=22)

        self.pages: dict[str, ctk.CTkFrame] = {}
        self.nav: dict[str, ctk.CTkButton] = {}
        for name, builder in (
            ("Graj", self.build_play),
            ("Mody", self.build_mods),
            ("Optymalizacja", self.build_performance),
            ("Ustawienia", self.build_settings),
        ):
            page = ctk.CTkFrame(self.content, fg_color="transparent")
            self.pages[name] = page
            text = "Mody (Modrinth)" if name == "Mody" else name
            nav = button(self.sidebar, text, lambda n=name: self.show_page(n), False, height=40)
            nav.configure(anchor="w")
            nav.pack(fill="x", padx=12, pady=4)
            self.nav[name] = nav
            builder(page)
        label(self.sidebar, f"v{__version__}", 11, color=MUTED).pack(
            side="bottom", fill="x", padx=20, pady=14
        )

        self.refresh_account()
        self.show_page("Graj")
        self.after(80, self.poll)
        if online:
            self.load_versions()
            self.start_search()

    # Wątki robocze nigdy nie dotykają widżetów: wyniki wracają przez kolejkę.
    def run_task(self, work, success, failure=None):
        def runner():
            try:
                result = work()
            except Exception as error:
                self.events.put((failure or self.show_error, error))
            else:
                self.events.put((success, result))

        threading.Thread(target=runner, daemon=True).start()

    def poll(self):
        while True:
            try:
                callback, value = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                callback(value)
            except Exception as error:
                self.show_error(error)
        self.status.configure(text=self.progress["text"][:110])
        maximum = self.progress["max"]
        self.bar.set(min(1, self.progress["value"] / maximum) if maximum else 0)
        self.after(80, self.poll)

    def show_error(self, error):
        messagebox.showerror("Vex Client", str(error) or type(error).__name__, parent=self)

    def show_page(self, name):
        for key, page in self.pages.items():
            page.pack_forget()
            self.nav[key].configure(fg_color=ACCENT if key == name else "transparent")
        self.pages[name].pack(fill="both", expand=True)
        if name == "Mody":
            self.refresh_installed()

    def open_folder(self, path: Path):
        path.mkdir(parents=True, exist_ok=True)
        os.startfile(path)

    # --- Graj ---
    def build_play(self, page):
        label(page, "Graj", 28, True).pack(fill="x", pady=(0, 16))
        box = card(page)
        self.account_label = label(box, size=16, bold=True)
        self.account_label.pack(side="left", padx=18, pady=18)
        self.account_button = button(box, "", self.toggle_account, width=190)
        self.account_button.pack(side="right", padx=18)

        box = card(page)
        label(box, "Wersja Minecrafta", 13, color=MUTED).pack(fill="x", padx=18, pady=(14, 4))
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(0, 18))
        self.version_menu = ctk.CTkComboBox(
            row,
            values=[self.config_data["version"]],
            command=self.change_version,
            state="readonly",
            width=200,
            button_color=ACCENT,
        )
        self.version_menu.set(self.config_data["version"])
        self.version_menu.pack(side="left")
        self.loader_switch = ctk.CTkSegmentedButton(
            row, values=list(LOADERS), command=self.change_loader, selected_color=ACCENT
        )
        self.loader_switch.set("Fabric" if self.config_data["loader"] == "fabric" else "Vanilla")
        self.loader_switch.pack(side="left", padx=12)
        button(
            row,
            "Folder gry",
            lambda: self.open_folder(self.config_data.instance_dir()),
            False,
        ).pack(side="right")

        bottom = ctk.CTkFrame(page, fg_color="transparent")
        bottom.pack(side="bottom", fill="x")
        self.status = label(bottom, "Gotowy", 13, color=MUTED)
        self.status.pack(fill="x")
        self.bar = ctk.CTkProgressBar(bottom, progress_color=ACCENT, height=8)
        self.bar.set(0)
        self.bar.pack(fill="x", pady=(6, 14))
        self.play_button = button(bottom, "GRAJ", self.play, height=58)
        self.play_button.configure(font=ctk.CTkFont("Segoe UI", 20, "bold"))
        self.play_button.pack(fill="x")

    def refresh_account(self):
        name = self.account.name
        self.account_label.configure(text=name or "Nie zalogowano")
        text = "Wyloguj" if name else "Zaloguj przez Microsoft"
        self.account_button.configure(text=text)

    def toggle_account(self):
        if self.login_cancel:
            self.login_cancel.set()
            return
        if self.game_busy:
            self.show_error("Najpierw zamknij grę.")
            return
        if self.account.name:
            self.account.logout()
            self.refresh_account()
            return
        cancel = self.login_cancel = threading.Event()
        client_id = self.config_data["client_id"]
        self.account_label.configure(text="Dokończ logowanie w przeglądarce…")
        self.account_button.configure(text="Anuluj")

        def finish(error=None):
            self.login_cancel = None
            self.refresh_account()
            if error and not cancel.is_set():
                self.show_error(error)

        self.run_task(
            lambda: self.account.login(client_id, cancel), lambda _: finish(), finish
        )

    def load_versions(self):
        self.version_id += 1
        request, loader = self.version_id, self.config_data["loader"]

        def done(versions):
            if request != self.version_id:
                return
            self.version_menu.configure(values=versions)
            if versions and self.config_data["version"] not in versions:
                self.change_version(versions[0])

        def failed(error):
            if request == self.version_id:
                self.progress["text"] = f"Nie pobrano listy wersji: {error}"

        self.run_task(lambda: game.list_versions(loader), done, failed)

    def change_loader(self, value):
        self.config_data.save(loader=LOADERS[value])
        self.load_versions()

    def change_version(self, value):
        self.version_menu.set(value)
        self.config_data.save(version=value)
        self.selected.clear()
        self.update_selection()
        self.refresh_installed()
        if self.online:
            self.start_search()

    def play(self):
        if self.game_busy:
            return
        if self.mods_busy:
            self.show_error("Poczekaj na zakończenie pobierania modów.")
            return
        if not self.account.name:
            self.show_error("Najpierw zaloguj się kontem Microsoft.")
            return
        config = dict(self.config_data)
        instance = self.config_data.instance_dir()
        self.game_busy = True
        self.play_button.configure(state="disabled", text="PRZYGOTOWYWANIE…")
        callbacks = {
            "setStatus": lambda text: self.progress.update(text=str(text)),
            "setProgress": lambda value: self.progress.update(value=value),
            "setMax": lambda value: self.progress.update(max=value, value=0),
        }

        def work():
            self.progress["text"] = "Sprawdzanie konta…"
            session = self.account.session(config["client_id"])
            return game.launch(config, instance, session, callbacks)

        def started(process):
            if self.config_data["graphics_pending"] == config["graphics_pending"]:
                self.config_data.save(graphics_pending="")
            self.progress.update(text="Gra uruchomiona", value=0, max=0)
            self.play_button.configure(text="GRA URUCHOMIONA")
            if self.config_data["minimize_on_play"]:
                self.iconify()
            self.run_task(process.wait, self.game_closed)

        def failed(error):
            self.reset_play("Nie udało się uruchomić gry")
            self.show_error(error)

        self.run_task(work, started, failed)

    def reset_play(self, text):
        self.game_busy = False
        self.progress.update(text=text, value=0, max=0)
        self.play_button.configure(state="normal", text="GRAJ")

    def game_closed(self, code):
        self.reset_play("Gotowy" if code == 0 else f"Gra zakończyła się kodem {code}")
        self.deiconify()
        if code:
            self.show_error(f"Gra zakończyła się kodem {code}.\nLog: {game.LOG_FILE}")

    # --- Mody ---
    def build_mods(self, page):
        label(page, "Mody (Modrinth)", 28, True).pack(fill="x")
        self.mods_info = label(page, size=13, color=MUTED)
        self.mods_info.pack(fill="x", pady=(0, 8))
        tabs = ctk.CTkTabview(page, fg_color=PANEL, segmented_button_selected_color=ACCENT)
        tabs.pack(fill="both", expand=True)
        browse, local = tabs.add("Przeglądaj"), tabs.add("Zainstalowane")

        row = ctk.CTkFrame(browse, fg_color="transparent")
        row.pack(fill="x", pady=(0, 8))
        self.search_entry = ctk.CTkEntry(row, placeholder_text="Szukaj modów…", height=36)
        self.search_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.search_entry.bind("<Return>", lambda _: self.start_search())
        button(row, "Szukaj", self.start_search, width=100, height=36).pack(side="right")
        self.results = ctk.CTkScrollableFrame(browse, fg_color="transparent")
        self.results.pack(fill="both", expand=True)
        row = ctk.CTkFrame(browse, fg_color="transparent")
        row.pack(fill="x", pady=(8, 0))
        self.more_button = button(row, "Wczytaj więcej", self.load_more, False)
        self.more_button.configure(state="disabled")
        self.more_button.pack(side="left")
        self.download_button = button(row, "", self.download_selected, width=210)
        self.download_button.pack(side="right")
        self.mod_status = label(row, size=12, color=MUTED)
        self.mod_status.pack(side="left", padx=12)

        row = ctk.CTkFrame(local, fg_color="transparent")
        row.pack(fill="x", pady=(0, 8))
        button(row, "Odśwież", self.refresh_installed, False).pack(side="left")
        button(
            row, "Folder mods", lambda: self.open_folder(self.config_data.mods_dir()), False
        ).pack(side="right")
        self.installed_list = ctk.CTkScrollableFrame(local, fg_color="transparent")
        self.installed_list.pack(fill="both", expand=True)
        self.update_selection()

    def update_selection(self):
        count = len(self.selected)
        ready = count and not self.mods_busy
        self.download_button.configure(
            text=f"Pobierz zaznaczone ({count})", state="normal" if ready else "disabled"
        )

    def start_search(self):
        self.last_query = self.search_entry.get().strip()
        self.search_offset = 0
        self.fetch_results()

    def load_more(self):
        self.fetch_results()

    def fetch_results(self):
        self.search_id += 1
        request, offset = self.search_id, self.search_offset
        query, version = self.last_query, self.config_data["version"]
        self.more_button.configure(state="disabled")
        self.mod_status.configure(text="Wyszukiwanie…")

        def done(result):
            if request != self.search_id:
                return
            hits, total = result
            if offset == 0:
                for child in self.results.winfo_children():
                    child.destroy()
            for hit in hits:
                self.add_result(hit)
            self.search_offset = offset + len(hits)
            more = hits and self.search_offset < total
            self.more_button.configure(state="normal" if more else "disabled")
            self.mod_status.configure(text=f"Znaleziono: {total}")

        def failed(error):
            if request == self.search_id:
                self.mod_status.configure(text="Błąd połączenia z Modrinth")
                self.show_error(error)

        self.run_task(lambda: modrinth.search(query, version, offset), done, failed)

    def add_result(self, hit):
        project, title = hit["project_id"], hit["title"]
        row = ctk.CTkFrame(self.results, fg_color=CARD, corner_radius=8)
        row.pack(fill="x", pady=4, padx=2)
        variable = ctk.BooleanVar(value=project in self.selected)

        def toggle():
            if variable.get():
                self.selected[project] = title
            else:
                self.selected.pop(project, None)
            self.update_selection()

        ctk.CTkCheckBox(
            row, text="", width=28, variable=variable, command=toggle, fg_color=ACCENT
        ).pack(side="left", padx=(12, 4))
        text = ctk.CTkFrame(row, fg_color="transparent")
        text.pack(side="left", fill="x", expand=True, pady=8)
        downloads = f"{hit['downloads']:,}".replace(",", " ")
        label(text, title, 14, True).pack(fill="x")
        label(text, f"{hit['author']}  •  {downloads} pobrań", 11, color=MUTED).pack(fill="x")
        label(text, hit["description"][:180], 12, wraplength=600, justify="left").pack(fill="x")

    def download_selected(self):
        self.install_projects(dict(self.selected))

    def install_projects(self, projects):
        if self.mods_busy or not projects:
            return
        if self.game_busy:
            self.show_error("Zamknij grę przed instalacją modów.")
            return
        version, folder = self.config_data["version"], self.config_data.mods_dir()
        self.mods_busy = True
        self.pack_button.configure(state="disabled")
        self.update_selection()

        def status(text):
            self.events.put((lambda value: self.mod_status.configure(text=value), text))

        def finish():
            self.mods_busy = False
            self.pack_button.configure(state="normal")
            self.update_selection()
            self.refresh_installed()

        def done(result):
            completed, errors = result
            for project in projects:
                self.selected.pop(project, None)
            finish()
            self.mod_status.configure(text=f"Gotowe: {len(completed)}, błędy: {len(errors)}")
            if self.last_query or self.search_offset:
                self.start_search()
            if errors:
                self.show_error("Nie pobrano:\n" + "\n".join(errors))
            else:
                messagebox.showinfo(
                    "Vex Client", "Zainstalowano:\n" + "\n".join(completed), parent=self
                )

        def failed(error):
            finish()
            self.show_error(error)

        self.run_task(
            lambda: modrinth.install_mods(projects, version, folder, status), done, failed
        )

    def refresh_installed(self):
        version = self.config_data["version"]
        self.mods_info.configure(text=f"Fabric {version} • mody działają po wybraniu Fabric")
        for child in self.installed_list.winfo_children():
            child.destroy()
        try:
            mods = modrinth.installed(self.config_data.mods_dir())
        except OSError as error:
            self.show_error(error)
            return
        if not mods:
            label(self.installed_list, "Brak modów dla tej wersji.", color=MUTED).pack(pady=20)
        for mod in mods:
            self.add_installed(mod)

    def add_installed(self, mod):
        row = ctk.CTkFrame(self.installed_list, fg_color=CARD, corner_radius=8)
        row.pack(fill="x", pady=4, padx=2)
        label(row, mod["title"], 14, True).pack(side="left", padx=14, pady=12)
        state = ctk.BooleanVar(value=mod["enabled"])

        def locked():
            if self.game_busy or self.mods_busy:
                self.show_error("Najpierw zamknij grę lub poczekaj na koniec pobierania.")
                return True
            return False

        def toggle():
            if locked():
                state.set(mod["enabled"])
                return
            try:
                mod["path"] = modrinth.set_enabled(mod["path"], state.get())
                mod["enabled"] = state.get()
            except (OSError, modrinth.ModError) as error:
                state.set(mod["enabled"])
                self.show_error(error)

        def delete():
            if locked() or not messagebox.askyesno(
                "Vex Client", f"Usunąć {mod['title']}?", parent=self
            ):
                return
            try:
                modrinth.remove(mod["path"])
            except OSError as error:
                self.show_error(error)
            self.refresh_installed()

        button(row, "Usuń", delete, False, width=70).pack(side="right", padx=12)
        ctk.CTkSwitch(
            row, text="Włączony", variable=state, command=toggle, progress_color=ACCENT
        ).pack(side="right")

    # --- Optymalizacja ---
    def build_performance(self, page):
        label(page, "Optymalizacja", 28, True).pack(fill="x", pady=(0, 16))
        total = total_ram_gb()
        self.max_ram = max(2, min(32, total - 2))
        if not 1 <= self.config_data["ram_gb"] <= self.max_ram:
            self.config_data.save(ram_gb=min(4, self.max_ram))

        box = card(page)
        label(box, "Profil wydajności", 16, True).pack(fill="x", padx=18, pady=(14, 2))
        label(
            box,
            "Ustawia RAM, flagi JVM i grafikę w grze (przy następnym uruchomieniu).",
            12,
            color=MUTED,
        ).pack(fill="x", padx=18)
        self.profile_switch = ctk.CTkSegmentedButton(
            box, values=list(game.PROFILES), command=self.apply_profile, selected_color=ACCENT
        )
        self.profile_switch.pack(fill="x", padx=18, pady=(8, 16))
        if self.config_data["profile"] in game.PROFILES:
            self.profile_switch.set(self.config_data["profile"])

        box = card(page)
        self.ram_label = label(box, size=16, bold=True)
        self.ram_label.pack(fill="x", padx=18, pady=(14, 4))
        self.ram_slider = ctk.CTkSlider(
            box,
            from_=1,
            to=self.max_ram,
            number_of_steps=self.max_ram - 1,
            command=self.preview_ram,
            button_color=ACCENT,
            progress_color=ACCENT,
        )
        self.ram_slider.pack(fill="x", padx=18)
        self.ram_slider.bind("<ButtonRelease-1>", lambda _: self.save_ram())
        label(box, f"Pamięć komputera: {total} GB", 12, color=MUTED).pack(
            fill="x", padx=18, pady=(4, 14)
        )
        self.ram_slider.set(self.config_data["ram_gb"])
        self.preview_ram(self.config_data["ram_gb"])

        box = card(page)
        label(box, "Flagi JVM", 16, True).pack(fill="x", padx=18, pady=(14, 6))
        self.jvm_switch = ctk.CTkSegmentedButton(
            box,
            values=list(game.JVM_PRESETS),
            command=lambda value: self.config_data.save(jvm_preset=value),
            selected_color=ACCENT,
        )
        self.jvm_switch.set(self.config_data["jvm_preset"])
        self.jvm_switch.pack(fill="x", padx=18, pady=(0, 16))

        box = card(page)
        label(box, "Pakiet modów FPS", 16, True).pack(fill="x", padx=18, pady=(14, 2))
        label(box, ", ".join(modrinth.FPS_PACK.values()), 12, color=MUTED).pack(fill="x", padx=18)
        self.pack_button = button(
            box, "Zainstaluj pakiet", lambda: self.install_projects(dict(modrinth.FPS_PACK))
        )
        self.pack_button.pack(anchor="w", padx=18, pady=(8, 16))

    def preview_ram(self, value):
        self.ram_label.configure(text=f"Przydział RAM: {round(value)} GB")

    def save_ram(self):
        self.config_data.save(ram_gb=round(self.ram_slider.get()))

    def apply_profile(self, name):
        profile = game.PROFILES[name]
        ram = min(profile["ram"], self.max_ram, max(2, total_ram_gb() // 2))
        self.config_data.save(
            profile=name, ram_gb=ram, jvm_preset=profile["jvm"], graphics_pending=name
        )
        self.ram_slider.set(ram)
        self.preview_ram(ram)
        self.jvm_switch.set(profile["jvm"])

    # --- Ustawienia ---
    def build_settings(self, page):
        label(page, "Ustawienia", 28, True).pack(fill="x", pady=(0, 12))
        box = ctk.CTkScrollableFrame(page, fg_color=PANEL, corner_radius=12)
        box.pack(fill="both", expand=True)
        self.fields: dict[str, ctk.CTkEntry] = {}
        for key, title, picker in (
            ("game_dir", "Folder danych gry", "folder"),
            ("client_id", "Client ID aplikacji Azure (puste = wbudowany)", None),
            ("java_path", "Własna Java (puste = pobierana automatycznie)", "file"),
            ("extra_jvm", "Dodatkowe argumenty JVM", None),
            ("width", "Szerokość okna gry", None),
            ("height", "Wysokość okna gry", None),
        ):
            label(box, title, 13, color=MUTED).pack(fill="x", padx=12, pady=(10, 2))
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(fill="x", padx=12)
            entry = ctk.CTkEntry(row, height=34)
            entry.insert(0, str(self.config_data[key]))
            entry.pack(side="left", fill="x", expand=True)
            self.fields[key] = entry
            if picker:
                button(
                    row, "Wybierz", lambda k=key, p=picker: self.pick_path(k, p), False, width=90
                ).pack(side="right", padx=(8, 0))
        self.minimize = ctk.CTkSwitch(
            box, text="Minimalizuj launcher podczas gry", progress_color=ACCENT
        )
        if self.config_data["minimize_on_play"]:
            self.minimize.select()
        self.minimize.pack(anchor="w", padx=12, pady=16)
        button(page, "Zapisz ustawienia", self.save_settings, height=40).pack(
            anchor="e", pady=(12, 0)
        )

    def pick_path(self, key, kind):
        if kind == "folder":
            path = filedialog.askdirectory(parent=self)
        else:
            path = filedialog.askopenfilename(
                parent=self, filetypes=[("Java", "java.exe javaw.exe")]
            )
        if path:
            self.fields[key].delete(0, "end")
            self.fields[key].insert(0, str(Path(path)))

    def save_settings(self):
        if self.game_busy or self.mods_busy:
            self.show_error("Zamknij grę lub poczekaj na koniec pobierania.")
            return
        values = {key: entry.get().strip() for key, entry in self.fields.items()}
        try:
            values["width"], values["height"] = int(values["width"]), int(values["height"])
            if min(values["width"], values["height"]) < 200:
                raise ValueError
        except ValueError:
            self.show_error("Rozdzielczość musi być liczbą całkowitą, co najmniej 200.")
            return
        if not Path(values["game_dir"]).is_absolute():
            self.show_error("Podaj pełną ścieżkę do folderu gry.")
            return
        try:
            Path(values["game_dir"]).mkdir(parents=True, exist_ok=True)
            game.jvm_arguments({**self.config_data, "extra_jvm": values["extra_jvm"]})
            self.config_data.save(**values, minimize_on_play=bool(self.minimize.get()))
        except (OSError, ValueError) as error:
            self.show_error(error)
            return
        messagebox.showinfo("Vex Client", "Ustawienia zapisane.", parent=self)
