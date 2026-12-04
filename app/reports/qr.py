"""QR-коды для партий и актов приёмки (SVG для печати, PNG для 1С/мобильных приложений)."""
from __future__ import annotations

import io
import json
from typing import Any

import qrcode
import qrcode.image.svg

from app.config import settings


def qr_payload(batch, acceptance=None, base_url: str | None = None) -> dict[str, Any]:
    """Содержимое QR-кода: ключевые реквизиты партии и ссылка на карточку."""
    payload: dict[str, Any] = {
        "type": "raw_batch",
        "id": batch.id,
        "batch_no": batch.batch_no,
        "supplier_id": batch.supplier_id,
        "arrival": batch.arrival_datetime.isoformat(),
        "machine_number": batch.machine_number,
        "grade": batch.grade,
    }
    if acceptance is not None:
        payload.update({"acceptance": acceptance.doc_number, "amount": float(acceptance.total_amount) if acceptance.total_amount is not None else None})
    if base_url or settings.base_url:
        payload["url"] = f"{(base_url or settings.base_url).rstrip('/')}/ui/batches/{batch.id}"
    return payload


def qr_svg(payload: str) -> str:
    factory = qrcode.image.svg.SvgPathImage
    img = qrcode.make(payload, image_factory=factory, box_size=20, border=2)
    buffer = io.BytesIO()
    img.save(buffer)
    return buffer.getvalue().decode("utf-8")


def qr_png(payload: str) -> bytes:
    img = qrcode.make(payload, box_size=10, border=2)
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


def payload_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


__all__ = ["qr_payload", "qr_svg", "qr_png", "payload_json"]
