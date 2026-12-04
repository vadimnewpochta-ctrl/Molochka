"""Служба Windows для веб-приложения «Учёт поставок сырья».

Реализована на pywin32: процесс службы сам поднимает uvicorn, поэтому Windows
видит корректную службу (а не консольный процесс).

Установка (от имени администратора):
    C:\\moloko\\.venv\\Scripts\\python.exe deploy\\win_service.py --startup auto install
    Start-Service MilkSupply

Удаление:
    Stop-Service MilkSupply
    C:\\moloko\\.venv\\Scripts\\python.exe deploy\\win_service.py remove

Порт задаётся переменной окружения MILK_PORT (по умолчанию 8000).
"""
from __future__ import annotations

import os
import sys

# Рабочий каталог — корень проекта (uvicorn импортирует app.main)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import servicemanager  # noqa: E402
import win32event  # noqa: E402
import win32service  # noqa: E402
import win32serviceutil  # noqa: E402
import uvicorn  # noqa: E402


class MilkSupplyService(win32serviceutil.ServiceFramework):
    """Служба «Учёт поставок сырья»."""

    _svc_name_ = "MilkSupply"
    _svc_display_name_ = "Учёт поставок сырья (Сморгонские молочные продукты)"
    _svc_description_ = (
        "Оперативный учёт приёмки молока-сырья: приёмка, лабораторный контроль, "
        "расчёты, взаиморасчёты, прослеживаемость и отчётность."
    )

    def __init__(self, args):
        super().__init__(args)
        self.hWaitStop = win32event.CreateEvent(None, 0, 0, None)
        self.server: uvicorn.Server | None = None

    def SvcStop(self) -> None:
        """Остановка: просим uvicorn корректно завершиться."""
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        if self.server is not None:
            self.server.should_exit = True
        win32event.SetEvent(self.hWaitStop)

    def SvcDoRun(self) -> None:
        """Запуск HTTP-сервера внутри процесса службы."""
        servicemanager.LogInfoMsg("MilkSupply: запуск приложения")
        port = int(os.environ.get("MILK_PORT", "8000"))

        config = uvicorn.Config(
            "app.main:app",
            host="0.0.0.0",
            port=port,
            log_level=os.environ.get("LOG_LEVEL", "info").lower(),
            access_log=True,
        )
        self.server = uvicorn.Server(config)

        try:
            self.server.run()
        except Exception:  # noqa: BLE001 — фиксируем в журнале службы
            servicemanager.LogErrorMsg(f"MilkSupply: сбой приложения\n{sys.exc_info()}")
            raise
        finally:
            servicemanager.LogInfoMsg("MilkSupply: приложение остановлено")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        # Запуск как службы (SCM)
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(MilkSupplyService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        win32serviceutil.HandleCommandLine(MilkSupplyService)
