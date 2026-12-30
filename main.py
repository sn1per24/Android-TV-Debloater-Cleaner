#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Android & TV Debloater Cleaner
Десктопная утилита для очистки Android-смартфонов и Android TV от мусора, рекламы и телеметрии.
"""

import os
import sys
import json
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import customtkinter as ctk

# ---------------------------------------------------------------------------
# Константы
# ---------------------------------------------------------------------------
APP_TITLE = "Android & TV Debloater Cleaner"
APP_VERSION = "1.0.0"


def _find_adb():
    """Поиск adb.exe: внутри _MEIPASS, рядом с .exe, затем в PATH."""
    candidates = []

    # 1. Внутри однофайльного бандла PyInstaller (_MEIPASS)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "platform-tools", "adb.exe"))

    # 2. Рядом с .exe (автономная работа)
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
    else:
        exe_dir = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(exe_dir, "platform-tools", "adb.exe"))

    # 3. Рядом с main.py (режим разработки)
    candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "platform-tools", "adb.exe"))

    # 4. Имя утилиты в PATH
    candidates += ["adb.exe", "adb"]

    for p in candidates:
        if p and os.path.isfile(p):
            return p

    # Поиск по PATH
    for d in os.environ.get("PATH", "").split(os.pathsep):
        for name in ("adb.exe", "adb"):
            fp = os.path.join(d, name)
            if os.path.isfile(fp):
                return fp

    return "adb"


ADB_PATHS = [_find_adb()]


def _resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    p = os.path.join(base, name)
    if os.path.isfile(p):
        return p
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)


PACKAGES_JSON = _resource_path("packages.json")
HISTORY_JSON = os.path.join(
    os.path.dirname(sys.executable if getattr(sys, "frozen", False) else __file__), "history.json"
)

CRITICAL_BLACKLIST = [
    "android",
    "com.android.systemui",
    "com.android.settings",
    "com.android.packageinstaller",
    "com.google.android.gms",
    "com.google.android.gsf",
    "com.android.bluetooth",
    "com.android.wifi",
    "com.android.inputdevices",
    "com.android.display",
    "com.android.media",
    "com.android.storage",
    "com.android.networkstack",
]

# ---------------------------------------------------------------------------
# ADB хелпер
# ---------------------------------------------------------------------------
class AdbManager:
    def __init__(self, adb_path=None):
        self.adb_path = self._resolve_adb(adb_path)

    def _resolve_adb(self, adb_path=None):
        if adb_path and os.path.isfile(adb_path):
            return adb_path
        for p in ADB_PATHS:
            if p and os.path.isfile(p):
                return p
        return "adb"

    def run(self, args, timeout=30):
        """Выполнить adb команду, вернуть (stdout, returncode)."""
        full = [self.adb_path] + args
        try:
            result = subprocess.run(
                full,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            return result.stdout.strip(), result.returncode
        except subprocess.TimeoutExpired:
            return "", -1
        except FileNotFoundError:
            return f"ADB не найден по пути: {self.adb_path}", -1

    def devices(self):
        out, _ = self.run(["devices"])
        devs = []
        for line in out.splitlines():
            line = line.strip()
            if "\tdevice" in line:
                devs.append(line.split("\t")[0])
        return devs

    def connect(self, host):
        out, rc = self.run(["connect", host])
        return out, rc

    def pair(self, host, code):
        out, rc = self.run(["pair", host, code])
        return out, rc

    def shell(self, cmd, timeout=30):
        out, rc = self.run(["shell", cmd], timeout=timeout)
        return out, rc

    def install(self, apk_path):
        out, rc = self.run(["install", "-r", apk_path])
        return out, rc

    def uninstall(self, package):
        out, rc = self.run(["shell", f"pm uninstall -k --user 0 {package}"])
        return out, rc

    def install_existing(self, package):
        out, rc = self.run(["shell", f"cmd package install-existing {package}"])
        return out, rc

    def list_packages(self, third_party=False):
        args = ["shell", "pm list packages"]
        if third_party:
            args.append("-3")
        out, _ = self.run(args)
        pkgs = []
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("package:"):
                pkgs.append(line.replace("package:", ""))
        return pkgs

    def get_prop(self, prop):
        out, _ = self.shell(f"getprop {prop}")
        return out.strip()

    def get_device_info(self):
        model = self.get_prop("ro.product.model")
        android = self.get_prop("ro.build.version.release")
        return model, android

    @staticmethod
    def _parse_size(token):
        token = token.strip().replace(",", ".").upper()
        mult = 1
        suffix = ""
        if token.endswith(("T", "G", "M", "K")):
            suffix = token[-1]
            token = token[:-1]
        if suffix == "T":
            mult = 1024 ** 4
        elif suffix == "G":
            mult = 1024 ** 3
        elif suffix == "M":
            mult = 1024 ** 2
        elif suffix == "K":
            mult = 1024
        try:
            return float(token) * mult
        except ValueError:
            return 0

    def get_memory(self):
        out, _ = self.shell("cat /proc/meminfo")
        mem_total = mem_avail = 0
        for line in out.splitlines():
            if "MemTotal" in line:
                mem_total = int(line.split(":")[1].strip().replace("kB", "").replace("KB", "").strip())
            elif "MemAvailable" in line:
                mem_avail = int(line.split(":")[1].strip().replace("kB", "").replace("KB", "").strip())
        return mem_total, mem_avail

    def get_storage(self):
        out, _ = self.shell("df /data")
        for line in out.splitlines():
            if "/data" in line and not line.lower().startswith("filesystem"):
                parts = line.split()
                if len(parts) >= 4:
                    try:
                        total = self._parse_size(parts[1])
                        used = self._parse_size(parts[2])
                        avail = self._parse_size(parts[3])
                        if total > 0:
                            return int(total), int(used), int(avail)
                    except ValueError:
                        pass
        return 0, 0, 0

    def disable_user(self, package):
        out, rc = self.run(["shell", f"pm disable-user --user 0 {package}"])
        return out, rc

    def trim_caches(self):
        out, _ = self.shell("pm trim-caches 999999999G")
        return out

    def set_animation_scale(self, scale=0.5):
        self.shell(f"settings put global window_animation_scale {scale}")
        self.shell(f"settings put global transition_animation_scale {scale}")
        self.shell(f"settings put global animator_duration_scale {scale}")

    def set_private_dns(self, enable=True):
        if enable:
            self.shell("settings put global private_dns_mode hostname")
            self.shell("settings put global private_dns_specifier dns.adguard-dns.com")
        else:
            self.shell("settings put global private_dns_mode off")

    def disable_sync_stats(self):
        self.shell("settings put global send_action_app_error 0")
        self.shell("settings put secure usage_stats_enabled 0")

    def ping(self, host="ya.ru", count=2):
        out, _ = self.shell(f"ping -c {count} {host}")
        return out


# ---------------------------------------------------------------------------
# База пакетов
# ---------------------------------------------------------------------------
class PackageDB:
    def __init__(self, path=PACKAGES_JSON):
        self.path = path
        self.data = self._load()

    def _load(self):
        if os.path.isfile(self.path):
            with open(self.path, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def all_packages(self):
        result = []
        for category, items in self.data.items():
            for item in items:
                result.append(item)
        return result

    def find_by_package(self, package_name):
        for item in self.all_packages():
            if item["package"] == package_name:
                return item
        return None


# ---------------------------------------------------------------------------
# История удалений (хранится рядом с .exe, а не во временной папке _MEIPASS)
# ---------------------------------------------------------------------------
class History:
    def __init__(self, path=HISTORY_JSON):
        self.path = path
        self.entries = self._load()

    def _load(self):
        if os.path.isfile(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return []
        return []

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.entries, f, ensure_ascii=False, indent=2)

    def add(self, package, action="uninstall"):
        self.entries.append({"package": package, "action": action})
        self.save()

    def remove(self, package):
        self.entries = [e for e in self.entries if e.get("package") != package]
        self.save()

    def get_uninstalled(self):
        return [e for e in self.entries if e.get("action") == "uninstall"]


class ToolTip:
    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.tip = None
        widget.bind("<Enter>", self.show)
        widget.bind("<Leave>", self.hide)

    def show(self, event=None):
        if self.tip:
            return
        x = self.widget.winfo_rootx() + 20
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 5
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry(f"+{x}+{y}")
        lbl = tk.Label(
            self.tip,
            text=self.text,
            background="#ffffe0",
            relief="solid",
            borderwidth=1,
            font=("Segoe UI", 9),
            justify="left",
            wraplength=300,
        )
        lbl.pack()

    def hide(self, event=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None


# ---------------------------------------------------------------------------
# Основное приложение
# ---------------------------------------------------------------------------
class DebloaterApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title(APP_TITLE)
        self.geometry("1100x700")
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        icon_path = self._get_icon_path()
        if icon_path and os.path.isfile(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

        self.adb = AdbManager()
        self.db = PackageDB()
        self.history = History()
        self.connected_device = None
        self.device_info = {}
        self.scan_results = {}
        self.package_vars = {}
        self.all_app_vars = []
        self.tooltips = []

        self._build_ui()
        self._refresh_devices()
        self.after(500, lambda: messagebox.showwarning(
            "Внимание", "Системные файлы защищены. Удалённые приложения можно вернуть кнопкой «Вернуть удалённое»."
        ))

    def _get_icon_path(self):
        if getattr(sys, "_MEIPASS", None):
            return os.path.join(sys._MEIPASS, "app_icon.ico")
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_icon.ico")

    def _tooltip(self, widget, text):
        tip = ToolTip(widget, text)
        self.tooltips.append(tip)
        return tip

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Заголовок
        header = ctk.CTkFrame(self, height=60, corner_radius=0)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)
        header.grid_columnconfigure(1, weight=1)

        title = ctk.CTkLabel(
            header,
            text=f"{APP_TITLE} v{APP_VERSION}",
            font=ctk.CTkFont(size=20, weight="bold"),
        )
        title.grid(row=0, column=0, padx=20, pady=15, sticky="w")

        self.adb_path_label = ctk.CTkLabel(
            header,
            text=f"ADB: {self.adb.adb_path}",
            font=ctk.CTkFont(size=11),
            text_color="gray",
        )
        self.adb_path_label.grid(row=0, column=1, padx=20, pady=15, sticky="e")

        # Пошаговая панель-подсказка
        steps = ctk.CTkFrame(self, height=40, corner_radius=0, fg_color="#1f3864")
        steps.grid(row=1, column=0, sticky="ew")
        steps.grid_propagate(False)
        ctk.CTkLabel(
            steps,
            text="Шаг 1: Подключите ТВ или телефон  →  Шаг 2: Нажмите «Найти мусор»  →  Шаг 3: Нажмите «Удалить»",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).pack(pady=8)

        # Основной контейнер с вкладками
        self.tabview = ctk.CTkTabview(self)
        self.tabview.grid(row=2, column=0, padx=10, pady=10, sticky="nsew")

        self.tab_connect = self.tabview.add("Подключение")
        self.tab_scan = self.tabview.add("Сканер мусора")
        self.tab_all = self.tabview.add("Все приложения")
        self.tab_actions = self.tabview.add("Действия")
        self.tab_history = self.tabview.add("История")

        self._build_connect_tab()
        self._build_scan_tab()
        self._build_all_tab()
        self._build_actions_tab()
        self._build_history_tab()

        # Статус-бар
        self.status_var = ctk.StringVar(value="Готов к работе")
        status = ctk.CTkLabel(
            self, textvariable=self.status_var, font=ctk.CTkFont(size=12),
            anchor="w", height=25
        )
        status.grid(row=3, column=0, sticky="ew", padx=10, pady=(0, 5))

    # ------------------------------------------------------------------
    # Вкладка подключения
    # ------------------------------------------------------------------
    def _build_connect_tab(self):
        tab = self.tab_connect
        tab.grid_columnconfigure(1, weight=1)

        # Поиск устройств
        ctk.CTkLabel(tab, text="Устройства по USB:", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, padx=15, pady=(20, 5), sticky="w"
        )

        btn_frame = ctk.CTkFrame(tab)
        btn_frame.grid(row=1, column=0, columnspan=2, padx=15, pady=5, sticky="ew")

        self.btn_refresh = ctk.CTkButton(
            btn_frame, text="Обновить устройства", command=self._refresh_devices
        )
        self.btn_refresh.pack(side="left", padx=5, pady=10)
        self._tooltip(self.btn_refresh, "Обновить список подключённых устройств (USB и Wi-Fi)")

        self.device_combo = ctk.CTkComboBox(tab, values=[], command=self._on_device_select)
        self.device_combo.grid(row=2, column=0, columnspan=2, padx=15, pady=5, sticky="ew")

        # Информация об устройстве
        info_frame = ctk.CTkFrame(tab)
        info_frame.grid(row=3, column=0, columnspan=2, padx=15, pady=15, sticky="ew")
        info_frame.grid_columnconfigure(1, weight=1)

        self.lbl_model = ctk.CTkLabel(info_frame, text="Модель: --", anchor="w")
        self.lbl_model.grid(row=0, column=0, columnspan=2, padx=15, pady=5, sticky="w")
        self.lbl_android = ctk.CTkLabel(info_frame, text="Android: --", anchor="w")
        self.lbl_android.grid(row=1, column=0, columnspan=2, padx=15, pady=5, sticky="w")
        self.lbl_ram = ctk.CTkLabel(info_frame, text="RAM: --", anchor="w")
        self.lbl_ram.grid(row=2, column=0, padx=15, pady=5, sticky="w")
        self.lbl_storage = ctk.CTkLabel(info_frame, text="Диск: --", anchor="w")
        self.lbl_storage.grid(row=2, column=1, padx=15, pady=5, sticky="e")

        # Подключение по Wi-Fi
        wifi_frame = ctk.CTkFrame(tab)
        wifi_frame.grid(row=4, column=0, columnspan=2, padx=15, pady=15, sticky="ew")
        wifi_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(wifi_frame, text="Wi-Fi подключение (IP:порт):", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, columnspan=2, padx=15, pady=(15, 5), sticky="w"
        )

        self.entry_wifi = ctk.CTkEntry(wifi_frame, placeholder_text="192.168.10.23:5555")
        self.entry_wifi.insert(0, "192.168.10.23:5555")
        self.entry_wifi.grid(row=1, column=0, padx=15, pady=5, sticky="ew")

        self.btn_connect_wifi = ctk.CTkButton(
            wifi_frame, text="Подключить по Wi-Fi", command=self._connect_wifi
        )
        self.btn_connect_wifi.grid(row=1, column=1, padx=15, pady=5)
        self._tooltip(self.btn_connect_wifi, "adb connect <IP:порт> — подключение по сети (по умолчанию 192.168.10.23:5555)")

        # Paring Android 11+
        pair_frame = ctk.CTkFrame(tab)
        pair_frame.grid(row=5, column=0, columnspan=2, padx=15, pady=15, sticky="ew")
        pair_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(pair_frame, text="Сопряжение Android 11+ (adb pair):", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, columnspan=2, padx=15, pady=(15, 5), sticky="w"
        )

        self.entry_pair_host = ctk.CTkEntry(pair_frame, placeholder_text="IP:порт")
        self.entry_pair_host.grid(row=1, column=0, padx=15, pady=5, sticky="ew")

        self.entry_pair_code = ctk.CTkEntry(pair_frame, placeholder_text="6-значный код")
        self.entry_pair_code.grid(row=1, column=1, padx=15, pady=5)

        self.btn_pair = ctk.CTkButton(
            pair_frame, text="Сопрячь (Pair)", command=self._pair_device
        )
        self.btn_pair.grid(row=2, column=0, columnspan=2, padx=15, pady=10)
        self._tooltip(self.btn_pair, "adb pair <IP:порт> <код> — первичное сопряжение на Android 11 и новее")

        # Лог подключения
        self.log_connect = ctk.CTkTextbox(tab, height=120)
        self.log_connect.grid(row=6, column=0, columnspan=2, padx=15, pady=15, sticky="nsew")
        tab.grid_rowconfigure(6, weight=1)

    def _log_connect(self, text):
        self.log_connect.insert("end", text + "\n")
        self.log_connect.see("end")

    # ------------------------------------------------------------------
    # Вкладка сканера мусора
    # ------------------------------------------------------------------
    def _build_scan_tab(self):
        tab = self.tab_scan
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        btn_frame = ctk.CTkFrame(tab)
        btn_frame.grid(row=0, column=0, padx=15, pady=15, sticky="ew")

        self.btn_scan = ctk.CTkButton(
            btn_frame, text="🔍 Найти весь мусор", command=self._start_scan, fg_color="#ff6b35", hover_color="#e55a2b", height=45, font=ctk.CTkFont(size=14, weight="bold")
        )
        self.btn_scan.pack(side="left", padx=5, pady=10)
        self._tooltip(self.btn_scan, "Сравнить установленные пакеты с базой packages.json и показать найденный мусор")

        self.btn_select_all_safe = ctk.CTkButton(
            btn_frame, text="Выделить безопасные", command=self._select_all_safe
        )
        self.btn_select_all_safe.pack(side="left", padx=5, pady=10)
        self._tooltip(self.btn_select_all_safe, "Отметить только пакеты с пометкой «Безопасно»")

        self.btn_uninstall_selected = ctk.CTkButton(
            btn_frame, text="🗑️ Удалить выбранное", command=self._uninstall_selected, fg_color="#d32f2f", hover_color="#b71c1c", height=45, font=ctk.CTkFont(size=14, weight="bold")
        )
        self.btn_uninstall_selected.pack(side="left", padx=5, pady=10)
        self._tooltip(self.btn_uninstall_selected, "pm uninstall -k --user 0 для выбранных пакетов (kritische пакеты защищены чёрным списком)")

        self.lbl_scan_info = ctk.CTkLabel(btn_frame, text="", font=ctk.CTkFont(size=11), text_color="gray")
        self.lbl_scan_info.pack(side="right", padx=15, pady=10)

        # Скроллируемый список результатов сканирования
        self.scroll_scan = ctk.CTkScrollableFrame(tab, label_text="Найденный мусор")
        self.scroll_scan.grid(row=1, column=0, padx=15, pady=(0, 10), sticky="nsew")
        tab.grid_rowconfigure(1, weight=1)

    # ------------------------------------------------------------------
    # Вкладка все приложения
    # ------------------------------------------------------------------
    def _build_all_tab(self):
        tab = self.tab_all
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        filter_frame = ctk.CTkFrame(tab)
        filter_frame.grid(row=0, column=0, padx=15, pady=10, sticky="ew")
        filter_frame.grid_columnconfigure(2, weight=1)

        self.combo_filter = ctk.CTkComboBox(
            filter_frame,
            values=["Все", "Системные", "Сторонние", "Отключённые"],
            command=lambda _: self._refresh_all_apps(),
        )
        self.combo_filter.set("Все")
        self.combo_filter.pack(side="left", padx=5, pady=10)
        self._tooltip(self.combo_filter, "Фильтр: все / только системные / только сторонние / только отключённые")

        self.entry_search = ctk.CTkEntry(filter_frame, placeholder_text="Поиск пакета...")
        self.entry_search.pack(side="left", padx=5, pady=10, fill="x", expand=True)
        self.entry_search.bind("<KeyRelease>", lambda _: self._refresh_all_apps())

        self.btn_refresh_all = ctk.CTkButton(
            filter_frame, text="Обновить", command=self._refresh_all_apps, width=100
        )
        self.btn_refresh_all.pack(side="right", padx=5, pady=10)
        self._tooltip(self.btn_refresh_all, "Перезагрузить список установленных пакетов с устройства")

        self.scroll_all = ctk.CTkScrollableFrame(tab, label_text="Список пакетов")
        self.scroll_all.grid(row=1, column=0, padx=15, pady=(0, 10), sticky="nsew")
        tab.grid_rowconfigure(1, weight=1)

        btn_actions = ctk.CTkFrame(tab)
        btn_actions.grid(row=2, column=0, padx=15, pady=10, sticky="ew")

        self.btn_uninstall_all_tab = ctk.CTkButton(
            btn_actions, text="Удалить выбранное", command=self._uninstall_selected_from_all,
            fg_color="#d32f2f", hover_color="#b71c1c"
        )
        self.btn_uninstall_all_tab.pack(side="left", padx=5, pady=10)
        self._tooltip(self.btn_uninstall_all_tab, "Удалить выбранные пакеты (чёрный список системных пакетов действует)")

        self.btn_restore_all_tab = ctk.CTkButton(
            btn_actions, text="Восстановить выбранное", command=self._restore_selected_from_all
        )
        self.btn_restore_all_tab.pack(side="left", padx=5, pady=10)
        self._tooltip(self.btn_restore_all_tab, "cmd package install-existing — вернуть ранее удалённые/отключённые приложения")

    # ------------------------------------------------------------------
    # Вкладка действия
    # ------------------------------------------------------------------
    def _build_actions_tab(self):
        tab = self.tab_actions
        tab.grid_columnconfigure(0, weight=1)

        opt_frame = ctk.CTkFrame(tab)
        opt_frame.grid(row=0, column=0, padx=15, pady=20, sticky="ew")

        self.btn_speed = ctk.CTkButton(
            opt_frame, text="⚡ Ускорить и убрать рекламу", command=self._speed_up_system, height=45, font=ctk.CTkFont(size=14, weight="bold")
        )
        self.btn_speed.pack(side="left", padx=5, pady=15)
        self._tooltip(self.btn_speed, "Установить коэффициенты анимации window/transition/animator на 0.5x")

        self.btn_dns = ctk.CTkButton(
            opt_frame, text="Включить AdGuard DNS", command=self._toggle_dns
        )
        self.btn_dns.pack(side="left", padx=5, pady=15)
        self._tooltip(self.btn_dns, "Включить/выключить AdGuard DNS (dns.adguard-dns.com)")

        self.btn_trim = ctk.CTkButton(
            opt_frame, text="Очистить кэш (trim-caches)", command=self._trim_caches
        )
        self.btn_trim.pack(side="left", padx=5, pady=15)
        self._tooltip(self.btn_trim, "Очистить кэш всех приложений через pm trim-caches")

        self.btn_disable_sync = ctk.CTkButton(
            opt_frame, text="Отключить синхронизацию и статистику", command=self._disable_sync_stats
        )
        self.btn_disable_sync.pack(side="left", padx=5, pady=15)
        self._tooltip(self.btn_disable_sync, "Выключить отправку отчётов об ошибках и сбор статистики использования")

        self.lbl_actions_info = ctk.CTkLabel(tab, text="", font=ctk.CTkFont(size=11), text_color="gray")
        self.lbl_actions_info.grid(row=1, column=0, padx=15, pady=10, sticky="w")

        # Ручная команда
        cmd_frame = ctk.CTkFrame(tab)
        cmd_frame.grid(row=2, column=0, padx=15, pady=20, sticky="ew")
        cmd_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(cmd_frame, text="Ручная adb shell команда:").pack(side="left", padx=5, pady=10)
        self.entry_cmd = ctk.CTkEntry(cmd_frame, placeholder_text="pm list packages -3")
        self.entry_cmd.pack(side="left", padx=5, pady=10, fill="x", expand=True)
        self.btn_cmd = ctk.CTkButton(cmd_frame, text="Выполнить", width=100, command=self._run_cmd)
        self.btn_cmd.pack(side="left", padx=5, pady=10)
        self._tooltip(self.btn_cmd, "Выполнить произвольную команду adb shell <команда>")

        self.lbl_cmd_result = ctk.CTkLabel(tab, text="", font=ctk.CTkFont(size=11), text_color="gray", wraplength=1000)
        self.lbl_cmd_result.grid(row=3, column=0, padx=15, pady=10, sticky="w")

    # ------------------------------------------------------------------
    # Вкладка истории
    # ------------------------------------------------------------------
    def _build_history_tab(self):
        tab = self.tab_history
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        btn_frame = ctk.CTkFrame(tab)
        btn_frame.grid(row=0, column=0, padx=15, pady=10, sticky="ew")

        self.btn_restore_hist = ctk.CTkButton(
            btn_frame, text="Восстановить выбранное из истории", command=self._restore_from_history
        )
        self.btn_restore_hist.pack(side="left", padx=5, pady=10)
        self._tooltip(self.btn_restore_hist, "Восстановить все пакеты из истории удалений (cmd package install-existing)")

        self.btn_clear_hist = ctk.CTkButton(
            btn_frame, text="Очистить историю", command=self._clear_history, fg_color="#d32f2f", hover_color="#b71c1c"
        )
        self.btn_clear_hist.pack(side="left", padx=5, pady=10)
        self._tooltip(self.btn_clear_hist, "Очистить файл history.json рядом с程序/EXE")

        self.scroll_hist = ctk.CTkScrollableFrame(tab, label_text="История удалений")
        self.scroll_hist.grid(row=1, column=0, padx=15, pady=(0, 10), sticky="nsew")
        tab.grid_rowconfigure(1, weight=1)
        self._refresh_history()

    # ------------------------------------------------------------------
    # Логика подключения
    # ------------------------------------------------------------------
    def _refresh_devices(self):
        self.status_var.set("Поиск устройств...")
        self.btn_refresh.configure(state="disabled")
        threading.Thread(target=self._refresh_devices_thread, daemon=True).start()

    def _refresh_devices_thread(self):
        devs = self.adb.devices()

        def update_ui():
            self.device_combo.configure(values=devs if devs else ["Нет устройств"])
            if devs:
                self.device_combo.set(devs[0])
                self._on_device_select(devs[0])
            else:
                self.device_combo.set("Нет устройств")
                self._clear_device_info()
            self.btn_refresh.configure(state="normal")
            self.status_var.set(f"Найдено устройств: {len(devs)}")

        self.after(0, update_ui)

    def _on_device_select(self, device_id):
        if not device_id or device_id == "Нет устройств":
            return
        self.connected_device = device_id
        self.status_var.set(f"Устройство: {device_id}")
        threading.Thread(target=self._load_device_info, args=(device_id,), daemon=True).start()

    def _load_device_info(self, device_id):
        model, android = self.adb.get_device_info()
        mem_total, mem_avail = self.adb.get_memory()
        stor_total, stor_used, stor_avail = self.adb.get_storage()

        self.device_info = {
            "id": device_id,
            "model": model or "Неизвестно",
            "android": android or "Неизвестно",
            "ram_total": mem_total,
            "ram_avail": mem_avail,
            "storage_total": stor_total,
            "storage_avail": stor_avail,
        }

        self.after(0, self._update_device_info_ui)

    def _update_device_info_ui(self):
        info = self.device_info
        ram_gb_total = info["ram_total"] / 1024 / 1024
        ram_gb_avail = info["ram_avail"] / 1024 / 1024
        stor_gb_total = info["storage_total"] / 1024 / 1024 / 1024
        stor_gb_avail = info["storage_avail"] / 1024 / 1024 / 1024

        self.lbl_model.configure(text=f"Модель: {info['model']}")
        self.lbl_android.configure(text=f"Android: {info['android']}")
        self.lbl_ram.configure(text=f"RAM: {ram_gb_avail:.1f} ГБ свободно из {ram_gb_total:.1f} ГБ")
        self.lbl_storage.configure(text=f"Диск: {stor_gb_avail:.1f} ГБ свободно из {stor_gb_total:.1f} ГБ")

    def _clear_device_info(self):
        self.lbl_model.configure(text="Модель: --")
        self.lbl_android.configure(text="Android: --")
        self.lbl_ram.configure(text="RAM: --")
        self.lbl_storage.configure(text="Диск: --")

    def _connect_wifi(self):
        host = self.entry_wifi.get().strip()
        if not host:
            messagebox.showwarning("Внимание", "Введите IP:порт")
            return
        self.status_var.set(f"Подключение к {host}...")
        threading.Thread(target=self._connect_wifi_thread, args=(host,), daemon=True).start()

    def _connect_wifi_thread(self, host):
        out, rc = self.adb.connect(host)
        self.after(0, lambda: self._log_connect(f"connect {host}: {out}"))
        if rc == 0:
            self.after(0, lambda: messagebox.showinfo("Успех", f"Подключено к {host}"))
            self.after(0, self._refresh_devices)
        else:
            self.after(0, lambda: messagebox.showerror("Ошибка", f"Не удалось подключиться:\n{out}"))
        self.after(0, lambda: self.status_var.set("Готов"))

    def _pair_device(self):
        host = self.entry_pair_host.get().strip()
        code = self.entry_pair_code.get().strip()
        if not host or not code:
            messagebox.showwarning("Внимание", "Введите IP:порт и 6-значный код")
            return
        threading.Thread(target=self._pair_device_thread, args=(host, code), daemon=True).start()

    def _pair_device_thread(self, host, code):
        out, rc = self.adb.pair(host, code)
        self.after(0, lambda: self._log_connect(f"pair {host} {code}: {out}"))
        if rc == 0:
            self.after(0, lambda: messagebox.showinfo("Успех", "Сопряжение выполнено. Теперь подключитесь по Wi-Fi."))
        else:
            self.after(0, lambda: messagebox.showerror("Ошибка", f"Сопряжение не удалось:\n{out}"))

    # ------------------------------------------------------------------
    # Сканирование мусора
    # ------------------------------------------------------------------
    def _start_scan(self):
        if not self.connected_device:
            messagebox.showwarning("Внимание", "Сначала подключите устройство")
            return
        self.btn_scan.configure(state="disabled")
        self.lbl_scan_info.configure(text="Сканирование...")
        threading.Thread(target=self._scan_thread, daemon=True).start()

    def _scan_thread(self):
        installed = self.adb.list_packages()
        third_party = self.adb.list_packages(third_party=True)

        found = []
        for pkg in installed:
            db_item = self.db.find_by_package(pkg)
            if db_item:
                found.append({
                    "package": pkg,
                    "name": db_item["name"],
                    "description": db_item["description"],
                    "safety": db_item["safety"],
                    "category": db_item["category"],
                    "installed": True,
                    "third_party": pkg in third_party,
                })

        self.scan_results = {item["package"]: item for item in found}
        self.after(0, self._render_scan_results)

    def _render_scan_results(self):
        for widget in self.scroll_scan.winfo_children():
            widget.destroy()

        self.package_vars = {}
        safe_count = 0
        for pkg, item in self.scan_results.items():
            var = ctk.BooleanVar(value=(item["safety"] == "Безопасно"))
            self.package_vars[pkg] = var
            if item["safety"] == "Безопасно":
                safe_count += 1

            row = ctk.CTkFrame(self.scroll_scan)
            row.pack(fill="x", padx=5, pady=3)

            cb = ctk.CTkCheckBox(row, text="", variable=var, width=20)
            cb.pack(side="left", padx=(5, 0))

            info_frame = ctk.CTkFrame(row, fg_color="transparent")
            info_frame.pack(side="left", fill="x", expand=True, padx=5)

            name_lbl = ctk.CTkLabel(
                info_frame, text=f"{item['name']} ({item['package']})",
                font=ctk.CTkFont(weight="bold"), anchor="w"
            )
            name_lbl.pack(fill="x")

            desc_lbl = ctk.CTkLabel(
                info_frame, text=item["description"], anchor="w",
                font=ctk.CTkFont(size=11), text_color="gray"
            )
            desc_lbl.pack(fill="x")

            safety_color = "green" if item["safety"] == "Безопасно" else "orange"
            safety_lbl = ctk.CTkLabel(
                info_frame, text=f"[{item['safety']}] • {item['category']}",
                anchor="w", font=ctk.CTkFont(size=10), text_color=safety_color
            )
            safety_lbl.pack(fill="x")

        self.lbl_scan_info.configure(text=f"Найдено: {len(self.scan_results)} (безопасно: {safe_count})")
        self.btn_scan.configure(state="normal")
        self.status_var.set(f"Сканирование завершено: {len(self.scan_results)} пакетов")

    def _select_all_safe(self):
        for pkg, var in self.package_vars.items():
            if self.scan_results[pkg]["safety"] == "Безопасно":
                var.set(True)
            else:
                var.set(False)

    def _get_selected_packages(self):
        return [pkg for pkg, var in self.package_vars.items() if var.get()]

    # ------------------------------------------------------------------
    # Удаление / восстановление
    # ------------------------------------------------------------------
    def _is_critical(self, package):
        for crit in CRITICAL_BLACKLIST:
            if package == crit or package.startswith(crit + ".") or package.startswith(crit):
                return True
        return False

    def _uninstall_selected(self):
        selected = self._get_selected_packages()
        if not selected:
            messagebox.showwarning("Внимание", "Ничего не выбрано")
            return

        blocked = [p for p in selected if self._is_critical(p)]
        if blocked:
            names = "\n".join(blocked)
            messagebox.showwarning(
                "Защита системы",
                f"Следующие пакеты находятся в чёрном списке и не могут быть удалены:\n{names}"
            )
            selected = [p for p in selected if p not in blocked]

        if not selected:
            return

        confirm = messagebox.askyesno(
            "Подтверждение удаления",
            f"Будут отключены {len(selected)} приложений:\n" + "\n".join(selected) + "\n\nСистемные файлы защищены. Вернуть можно кнопкой «Вернуть удалённое». Продолжить?"
        )
        if not confirm:
            return

        threading.Thread(target=self._uninstall_thread, args=(selected,), daemon=True).start()

    def _uninstall_thread(self, packages):
        success = []
        failed = []
        for pkg in packages:
            out, rc = self.adb.uninstall(pkg)
            if rc == 0:
                success.append(pkg)
                self.history.add(pkg, "uninstall")
            else:
                failed.append((pkg, out))

        self.after(0, lambda: self._uninstall_finished(success, failed))

    def _uninstall_finished(self, success, failed):
        msg = ""
        if success:
            msg += f"Успешно удалено: {len(success)}\n" + "\n".join(success) + "\n\n"
        if failed:
            msg += f"Ошибки: {len(failed)}\n" + "\n".join(f"{p}: {e}" for p, e in failed)
        messagebox.showinfo("Результат удаления", msg)
        self._refresh_all_apps()
        self._refresh_history()

    def _restore_selected_from_all(self):
        selected = [v.package for v in self.all_app_vars if v.get()]
        if not selected:
            messagebox.showwarning("Внимание", "Ничего не выбрано")
            return
        threading.Thread(target=self._restore_thread, args=(selected,), daemon=True).start()

    def _uninstall_selected_from_all(self):
        selected = [v.package for v in self.all_app_vars if v.get()]
        if not selected:
            messagebox.showwarning("Внимание", "Ничего не выбрано")
            return

        blocked = [p for p in selected if self._is_critical(p)]
        if blocked:
            messagebox.showwarning("Защита системы", f"Нельзя удалить критические пакеты:\n" + "\n".join(blocked))
            selected = [p for p in selected if p not in blocked]

        if not selected:
            return

        if not messagebox.askyesno("Подтверждение", f"Удалить {len(selected)} пакет(ов)?"):
            return

        threading.Thread(target=self._uninstall_thread, args=(selected,), daemon=True).start()

    # ------------------------------------------------------------------
    # Все приложения
    # ------------------------------------------------------------------
    def _refresh_all_apps(self):
        for widget in self.scroll_all.winfo_children():
            widget.destroy()

        if not self.connected_device:
            return

        filter_val = self.combo_filter.get()
        search = self.entry_search.get().lower()

        installed = self.adb.list_packages()
        third_party = set(self.adb.list_packages(third_party=True))

        # Определяем отключённые пакеты (история)
        disabled_set = set(e["package"] for e in self.history.get_uninstalled())

        for pkg in installed:
            if search and search not in pkg.lower():
                continue

            is_system = pkg not in third_party
            if filter_val == "Системные" and not is_system:
                continue
            if filter_val == "Сторонние" and is_system:
                continue
            if filter_val == "Отключённые" and pkg not in disabled_set:
                continue

            var = ctk.BooleanVar()
            row = ctk.CTkFrame(self.scroll_all)
            row.pack(fill="x", padx=5, pady=2)

            cb = ctk.CTkCheckBox(row, text="", variable=var, width=20)
            cb.pack(side="left", padx=(5, 0))

            db_item = self.db.find_by_package(pkg)
            name = db_item["name"] if db_item else pkg
            critical = self._is_critical(pkg)

            txt = f"{name} ({pkg})"
            if critical:
                txt += "  [КРИТИЧНЫЙ]"
            if pkg in disabled_set:
                txt += "  [ОТКЛЮЧЕН]"

            lbl = ctk.CTkLabel(row, text=txt, anchor="w")
            lbl.pack(side="left", padx=5, fill="x", expand=True)

            var.package = pkg
            var.row_widget = row
            setattr(row, "var", var)

        # Сохраняем ссылки на чекбоксы для удаления
        self.all_app_vars = []
        for child in self.scroll_all.winfo_children():
            if hasattr(child, "var"):
                self.all_app_vars.append(child.var)

    # ------------------------------------------------------------------
    # Восстановление
    # ------------------------------------------------------------------
    def _restore_thread(self, packages):
        results = []
        for pkg in packages:
            out, rc = self.adb.install_existing(pkg)
            results.append((pkg, rc == 0, out))
        self.after(0, lambda: self._restore_finished(results))

    def _restore_finished(self, results):
        msg = ""
        for pkg, ok, out in results:
            status = "OK" if ok else "ОШИБКА"
            msg += f"{status}: {pkg}\n"
        messagebox.showinfo("Восстановление", msg)
        self._refresh_all_apps()
        self._refresh_history()

    def _restore_from_history(self):
        uninstalled = self.history.get_uninstalled()
        if not uninstalled:
            messagebox.showinfo("История", "Нет удалённых пакетов для восстановления")
            return

        packages = [e["package"] for e in uninstalled]
        if not messagebox.askyesno("Восстановление", f"Восстановить {len(packages)} пакет(ов) из истории?"):
            return

        threading.Thread(target=self._restore_thread, args=(packages,), daemon=True).start()

    def _clear_history(self):
        if messagebox.askyesno("Очистка", "Очистить всю историю удалений?"):
            self.history.entries = []
            self.history.save()
            self._refresh_history()

    def _refresh_history(self):
        for widget in self.scroll_hist.winfo_children():
            widget.destroy()

        for entry in self.history.get_uninstalled():
            row = ctk.CTkFrame(self.scroll_hist)
            row.pack(fill="x", padx=5, pady=2)
            ctk.CTkLabel(row, text=entry["package"], anchor="w").pack(side="left", padx=5, fill="x", expand=True)
            ctk.CTkLabel(row, text="удалён", font=ctk.CTkFont(size=10), text_color="gray").pack(side="right", padx=5)

    # ------------------------------------------------------------------
    # Действия одним кликом
    # ------------------------------------------------------------------
    def _speed_up_system(self):
        if not self.connected_device:
            messagebox.showwarning("Внимание", "Подключите устройство")
            return
        threading.Thread(target=lambda: (self.adb.set_animation_scale(0.5), self.after(0, lambda: (self.lbl_actions_info.configure(text="Анимации установлены на 0.5x"), self.status_var.set("Система ускорена")))), daemon=True).start()

    def _toggle_dns(self):
        if not self.connected_device:
            messagebox.showwarning("Внимание", "Подключите устройство")
            return
        # Проверяем текущий режим
        out, _ = self.adb.run(["shell", "settings get global private_dns_mode"])
        if "hostname" in out:
            self.adb.set_private_dns(False)
            self.btn_dns.configure(text="Включить AdGuard DNS")
            self.lbl_actions_info.configure(text="AdGuard DNS выключен")
        else:
            self.adb.set_private_dns(True)
            self.btn_dns.configure(text="Выключить AdGuard DNS")
            self.lbl_actions_info.configure(text="AdGuard DNS включён (dns.adguard-dns.com)")

    def _trim_caches(self):
        if not self.connected_device:
            messagebox.showwarning("Внимание", "Подключите устройство")
            return
        self.adb.trim_caches()
        self.lbl_actions_info.configure(text="Кэш очищен")
        self.status_var.set("Кэш очищен")

    def _disable_sync_stats(self):
        if not self.connected_device:
            messagebox.showwarning("Внимание", "Подключите устройство")
            return
        self.adb.disable_sync_stats()
        self.lbl_actions_info.configure(text="Синхронизация и сбор статистики отключены")
        self.status_var.set("Телеметрия отключена")

    def _run_cmd(self):
        cmd = self.entry_cmd.get().strip()
        if not cmd:
            return
        if not self.connected_device:
            messagebox.showwarning("Внимание", "Подключите устройство")
            return
        threading.Thread(target=self._run_cmd_thread, args=(cmd,), daemon=True).start()

    def _run_cmd_thread(self, cmd):
        out, rc = self.adb.shell(cmd)
        self.after(0, lambda: self.lbl_cmd_result.configure(text=f"Результат (rc={rc}):\n{out}"))


# ---------------------------------------------------------------------------
# Точка входа
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    app = DebloaterApp()
    app.mainloop()
