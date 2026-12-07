"""Entry point for HyperFetch DM."""

import sys
from PyQt6.QtWidgets import QApplication
from gui import MainWindow, STYLESHEET


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
