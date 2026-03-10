# gui/main_window.py
import tkinter as tk
from tkinter import ttk

from gui.certificate_tab import CertificateTab
from gui.companies_tab import CompaniesTab
from gui.main_tab import MainTab
from gui.theme import apply_app_theme, apply_text_widgets_theme
from send.gui.history_tab import HistoryTab
from send.gui.sender_window import SenderWindow


class MainWindow(tk.Tk):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg

        self.title("Trilha XML")
        self.minsize(960, 660)
        self._start_maximized()
        self.var_dark = tk.BooleanVar(value=False)
        apply_app_theme(self, dark=False)

        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        ttk.Checkbutton(
            top,
            text="Noturno",
            variable=self.var_dark,
            command=self._toggle_theme,
        ).pack(side="right")

        footer = ttk.Frame(self, padding=(10, 0, 10, 8))
        footer.pack(side="bottom", fill="x")
        ttk.Label(footer, text="Desenvolvido por Tiago Souza", style="Footer.TLabel").pack(side="right")

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)

        companies_tab = CompaniesTab(nb, self.cfg)
        main_tab = MainTab(nb, self.cfg)
        cert_tab = CertificateTab(nb, self.cfg)
        s1000_tab = ttk.Frame(nb, padding=12)
        sender_tab = SenderWindow(
            nb,
            self.cfg,
            cert_provider=cert_tab.get_certificate_inputs,
            s1000_parent=s1000_tab,
        )
        history_tab = HistoryTab(nb, self.cfg)

        nb.add(companies_tab, text="Empresas")
        nb.add(main_tab, text="Tratamento XML")
        nb.add(cert_tab, text="Certificado")
        nb.add(s1000_tab, text="S-1000")
        nb.add(sender_tab, text="Envios Esocial")
        nb.add(history_tab, text="Historico")
        apply_text_widgets_theme(self, dark=self.var_dark.get())

    def _start_maximized(self):
        try:
            self.state("zoomed")
        except tk.TclError:
            # Fallback for window managers that do not support "zoomed".
            self.geometry("1366x900")

    def _toggle_theme(self):
        apply_app_theme(self, dark=self.var_dark.get())
        apply_text_widgets_theme(self, dark=self.var_dark.get())
