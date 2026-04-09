import html
import re
import zipfile
from pathlib import Path
from zipfile import ZIP_DEFLATED

from docx2pdf import convert

from app.core.config import settings
from app.core.exception import BizException


PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([^{}\r\n]+?)\s*\}\}")
SUPPORTED_XML_PREFIXES = ("word/document", "word/header", "word/footer")


class DocumentService:
    def scan_template_fields(self, template_path: Path) -> list[str]:
        placeholders: set[str] = set()
        with zipfile.ZipFile(template_path, "r") as zf:
            for item in zf.infolist():
                if item.filename.endswith(".xml") and item.filename.startswith(SUPPORTED_XML_PREFIXES):
                    content = zf.read(item.filename).decode("utf-8")
                    visible_text = self._xml_to_visible_text(content)
                    placeholders.update(PLACEHOLDER_PATTERN.findall(visible_text))
        return sorted(placeholders)

    def preview_template_text(self, template_path: Path, max_length: int = 600) -> str:
        with zipfile.ZipFile(template_path, "r") as zf:
            try:
                raw_xml = zf.read("word/document.xml").decode("utf-8")
            except KeyError:
                return "无法读取模板正文"

        text = self._xml_to_visible_text(raw_xml)
        if not text:
            return "模板正文为空"
        if len(text) > max_length:
            return text[:max_length] + "..."
        return text

    def generate_from_template(self, template_path: Path, application_no: str, data: dict) -> dict:
        required_fields = self.scan_template_fields(template_path)
        missing = [field for field in required_fields if not data.get(field)]
        if missing:
            raise BizException(f"模板缺少必要字段: {', '.join(missing)}", error_code="DOCUMENT_MISSING_FIELDS")

        generated_dir = settings.generated_storage_path / application_no
        generated_dir.mkdir(parents=True, exist_ok=True)
        word_path = generated_dir / f"{application_no}.docx"
        pdf_path = generated_dir / f"{application_no}.pdf"
        zip_path = settings.export_storage_path / f"{application_no}.zip"

        self._replace_docx_content(template_path, word_path, data)
        self._convert_pdf(word_path, pdf_path)
        self._zip_files(zip_path, [word_path, pdf_path])
        return {"word_path": word_path, "pdf_path": pdf_path, "zip_path": zip_path}

    def _replace_docx_content(self, source_path: Path, output_path: Path, data: dict) -> None:
        with zipfile.ZipFile(source_path, "r") as src:
            with zipfile.ZipFile(output_path, "w", ZIP_DEFLATED) as dest:
                for item in src.infolist():
                    content = src.read(item.filename)
                    if item.filename.endswith(".xml") and item.filename.startswith(SUPPORTED_XML_PREFIXES):
                        text = content.decode("utf-8")
                        for key, value in data.items():
                            text = re.sub(r"\{\{\s*" + re.escape(key) + r"\s*\}\}", str(value), text)
                        content = text.encode("utf-8")
                    dest.writestr(item, content)

    def _convert_pdf(self, word_path: Path, pdf_path: Path) -> None:
        try:
            convert(str(word_path), str(pdf_path))
        except Exception as exc:
            raise BizException(f"PDF 转换失败，请确认服务器已安装 Word 环境: {exc}", error_code="PDF_CONVERT_FAILED") from exc

    def _zip_files(self, zip_path: Path, files: list[Path]) -> None:
        with zipfile.ZipFile(zip_path, "w", ZIP_DEFLATED) as zf:
            for file in files:
                zf.write(file, arcname=file.name)

    def _xml_to_visible_text(self, raw_xml: str) -> str:
        text = re.sub(r"</w:p>", "\n", raw_xml)
        text = re.sub(r"<w:br[^>]*/>", "\n", text)
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return text
