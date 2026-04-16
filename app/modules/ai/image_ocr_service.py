import logging

from rapidocr_onnxruntime import RapidOCR

from app.core.config import settings


logger = logging.getLogger("proofdesk.feishu")


class ImageOCRService:
    _engine: RapidOCR | None = None

    def extract_text(self, image_bytes: bytes, mime_type: str = "image/png") -> str:
        if not settings.image_ocr_enabled or not image_bytes:
            return ""
        del mime_type
        try:
            engine = self._get_engine()
            result, _ = engine(image_bytes[: settings.image_ocr_max_bytes])
            if not result:
                return ""
            texts = [str(item[1]).strip() for item in result if len(item) > 1 and str(item[1]).strip()]
            return "\n".join(texts).strip()
        except Exception as exc:
            logger.warning("image ocr failed error=%r", exc)
            return ""

    @classmethod
    def _get_engine(cls) -> RapidOCR:
        if cls._engine is None:
            cls._engine = RapidOCR()
        return cls._engine
