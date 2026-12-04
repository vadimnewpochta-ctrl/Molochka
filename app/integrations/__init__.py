"""Интеграции с внешними системами: 1С «ЮИ:Молокозавод», весовые счётчики, лаборатория, склад."""
from app.integrations import base, counters, lab, one_c, warehouse  # noqa: F401

__all__ = ["base", "counters", "lab", "one_c", "warehouse"]
