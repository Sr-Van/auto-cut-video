import sys

from PySide6.QtWidgets import QApplication

from core.captions.fonts import register_bundled_fonts
from gui.main_window import MainWindow
from gui.theme import APP_NAME, app_icon, apply_theme


def _set_windows_app_id():
    """Faz a taskbar do Windows usar o ícone do app em vez do ícone do python.exe."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CaniCortes.App")
    except (AttributeError, OSError):
        pass


def main():
    _set_windows_app_id()
    app = QApplication(sys.argv)
    # As QSettings usam nomes explícitos ("AutoCortesBR"), então trocar o nome
    # exibido não mexe nas configurações já salvas.
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setWindowIcon(app_icon())
    register_bundled_fonts()
    apply_theme(app)
    app.setProperty("theme_applied", True)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
