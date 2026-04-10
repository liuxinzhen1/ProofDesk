import html
import re
import tempfile
import zipfile
from pathlib import Path
from zipfile import ZIP_DEFLATED

import fitz
from docx2pdf import convert
from PIL import Image, ImageDraw, ImageFont

from app.core.config import settings
from app.core.exception import BizException


PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([^{}\r\n]+?)\s*\}\}")
PLACEHOLDER_TOKEN_PATTERN = re.compile(r"(\{\{\s*[^{}\r\n]+?\s*\}\})")
SUPPORTED_XML_PREFIXES = ("word/document", "word/header", "word/footer")
PREVIEW_FONT_PATHS = [
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/simhei.ttf"),
    Path("C:/Windows/Fonts/simsun.ttc"),
]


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
        raw_xml = self._read_document_xml(template_path)
        text = self._xml_to_visible_text(raw_xml)
        if not text:
            return "模板正文为空"
        if len(text) > max_length:
            return text[:max_length] + "..."
        return text

    def render_template_preview_image(self, template_path: Path, output_path: Path, title: str = "模板预览") -> Path:
        try:
            return self._render_exact_preview_image(template_path, output_path)
        except Exception:
            return self._render_fallback_preview_image(template_path, output_path, title=title)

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

    def _read_document_xml(self, template_path: Path) -> str:
        with zipfile.ZipFile(template_path, "r") as zf:
            try:
                return zf.read("word/document.xml").decode("utf-8")
            except KeyError:
                raise BizException("无法读取模板正文", error_code="DOCUMENT_BODY_NOT_FOUND")

    def _render_exact_preview_image(self, template_path: Path, output_path: Path) -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="proofdesk_preview_") as temp_dir:
            pdf_path = Path(temp_dir) / f"{template_path.stem}.pdf"
            convert(str(template_path), str(pdf_path))
            if not pdf_path.exists():
                raise BizException("模板预览 PDF 生成失败", error_code="DOCUMENT_PREVIEW_PDF_FAILED")

            doc = fitz.open(pdf_path)
            try:
                if doc.page_count == 0:
                    raise BizException("模板预览 PDF 为空", error_code="DOCUMENT_PREVIEW_PDF_EMPTY")
                page = doc[0]
                zoom = 2.0
                matrix = fitz.Matrix(zoom, zoom)
                pix = page.get_pixmap(matrix=matrix, alpha=False)
                image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                draw = ImageDraw.Draw(image)
                font = self._load_font(22)

                for field in self.scan_template_fields(template_path):
                    placeholder = f"{{{{{field}}}}}"
                    rects = page.search_for(placeholder)
                    for rect in rects:
                        x0 = rect.x0 * zoom
                        y0 = rect.y0 * zoom
                        x1 = rect.x1 * zoom
                        y1 = rect.y1 * zoom
                        self._draw_placeholder_overlay(draw, font, field, x0, y0, x1, y1)

                image.save(output_path, format="PNG")
                return output_path
            finally:
                doc.close()

    def _xml_to_visible_text(self, raw_xml: str) -> str:
        text = re.sub(r"</w:p>", "\n", raw_xml)
        text = re.sub(r"<w:br[^>]*/>", "\n", text)
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return text

    def _render_fallback_preview_image(self, template_path: Path, output_path: Path, title: str) -> Path:
        raw_xml = self._read_document_xml(template_path)
        visible_text = self._xml_to_visible_text(raw_xml)
        if not visible_text:
            visible_text = "模板正文为空"

        canvas_width = 1280
        canvas_height = 1760
        body_margin_x = 92
        body_margin_top = 146
        page_left = 78
        page_top = 64
        page_width = canvas_width - page_left * 2
        page_height = canvas_height - page_top * 2
        body_width = page_width - body_margin_x * 2

        title_font = self._load_font(34)
        body_font = self._load_font(30)
        badge_font = self._load_font(22)

        image = Image.new("RGB", (canvas_width, canvas_height), "#EDF3EE")
        draw = ImageDraw.Draw(image)

        shadow_offset = 8
        draw.rounded_rectangle(
            (page_left + shadow_offset, page_top + shadow_offset, page_left + page_width + shadow_offset, page_top + page_height + shadow_offset),
            radius=28,
            fill="#D5E3D7",
        )
        draw.rounded_rectangle(
            (page_left, page_top, page_left + page_width, page_top + page_height),
            radius=28,
            fill="#FFFFFF",
            outline="#D9E4DA",
            width=2,
        )

        badge_text = "Word 模板预览"
        badge_bbox = self._text_bbox(draw, badge_text, badge_font)
        badge_width = badge_bbox[2] - badge_bbox[0] + 30
        badge_height = badge_bbox[3] - badge_bbox[1] + 18
        badge_x = page_left + body_margin_x
        badge_y = page_top + 38
        draw.rounded_rectangle((badge_x, badge_y, badge_x + badge_width, badge_y + badge_height), radius=16, fill="#E8F4EC")
        draw.text((badge_x + 15, badge_y + 9), badge_text, font=badge_font, fill="#2F6B4F")

        title_y = badge_y + badge_height + 24
        draw.text((page_left + body_margin_x, title_y), title, font=title_font, fill="#1E2A22")

        start_x = page_left + body_margin_x
        current_y = page_top + body_margin_top
        line_height = 58
        paragraph_gap = 18
        box_padding_x = 16
        max_body_y = page_top + page_height - 110

        for paragraph in visible_text.splitlines():
            if current_y > max_body_y:
                break
            if not paragraph.strip():
                current_y += int(line_height * 0.7)
                continue

            lines = self._layout_paragraph(paragraph, body_font, body_width, box_padding_x)
            for line in lines:
                if current_y > max_body_y:
                    break
                current_x = start_x
                for span_type, span_text, span_width in line:
                    if span_type == "text":
                        draw.text((current_x, current_y), span_text, font=body_font, fill="#233128")
                        current_x += span_width
                    else:
                        self._draw_placeholder_overlay(draw, body_font, span_text, current_x, current_y + 4, current_x + span_width, current_y + 46)
                        current_x += span_width + 4
                current_y += line_height
            current_y += paragraph_gap

        if current_y > max_body_y:
            draw.text((start_x, max_body_y + 20), "内容较长，卡片内仅展示前部分预览", font=badge_font, fill="#6E7E73")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        image.save(output_path, format="PNG")
        return output_path

    def _layout_paragraph(self, paragraph: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont, max_width: int, box_padding_x: int) -> list[list[tuple[str, str, int]]]:
        tokens: list[tuple[str, str, int]] = []
        for part in re.split(PLACEHOLDER_TOKEN_PATTERN, paragraph):
            if not part:
                continue
            matched = PLACEHOLDER_PATTERN.fullmatch(part)
            if matched:
                label = matched.group(1).strip()
                width = max(112, self._measure_text(font, label) + box_padding_x * 2)
                tokens.append(("placeholder", label, width))
            else:
                for char in part:
                    tokens.append(("text", char, self._measure_text(font, char)))

        lines: list[list[tuple[str, str, int]]] = [[]]
        current_width = 0
        for token in tokens:
            token_width = token[2] + (4 if token[0] == "placeholder" else 0)
            if current_width + token_width > max_width and lines[-1]:
                lines.append([])
                current_width = 0
            lines[-1].append(token)
            current_width += token_width
        return lines

    def _load_font(self, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        for font_path in PREVIEW_FONT_PATHS:
            if font_path.exists():
                return ImageFont.truetype(str(font_path), size=size)
        return ImageFont.load_default()

    def _measure_text(self, font: ImageFont.FreeTypeFont | ImageFont.ImageFont, text: str) -> int:
        bbox = font.getbbox(text)
        return max(bbox[2] - bbox[0], 1)

    def _text_bbox(self, draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> tuple[int, int, int, int]:
        return draw.textbbox((0, 0), text, font=font)

    def _draw_placeholder_overlay(
        self,
        draw: ImageDraw.ImageDraw,
        font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
        field: str,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
    ) -> None:
        left = x0
        top = y0 - 3
        right = x1
        bottom = y1 + 3
        draw.rounded_rectangle(
            (left, top, right, bottom),
            radius=5,
            fill="#F4F8FF",
            outline="#4C8BF5",
            width=2,
        )
        available_w = max(right - left - 12, 1)
        available_h = max(bottom - top - 8, 1)
        fitting_font = self._fit_font_for_box(draw, field, available_w, available_h, preferred_size=getattr(font, "size", 22))
        if fitting_font is not None:
            bbox = self._text_bbox(draw, field, fitting_font)
            text_w = bbox[2] - bbox[0]
            text_h = bbox[3] - bbox[1]
            draw.text(
                (left + (right - left - text_w) / 2, top + (bottom - top - text_h) / 2 - 1),
                field,
                font=fitting_font,
                fill="#2667D8",
            )
            return

        tag_font = self._load_font(max(getattr(font, "size", 22) - 4, 16))
        tag_bbox = self._text_bbox(draw, field, tag_font)
        tag_text_w = tag_bbox[2] - tag_bbox[0]
        tag_text_h = tag_bbox[3] - tag_bbox[1]
        tag_pad_x = 10
        tag_pad_y = 5
        tag_w = tag_text_w + tag_pad_x * 2
        tag_h = tag_text_h + tag_pad_y * 2
        tag_left = left
        tag_top = top - tag_h - 6
        if tag_top < 4:
            tag_top = bottom + 6
        tag_right = tag_left + tag_w
        tag_bottom = tag_top + tag_h
        draw.rounded_rectangle(
            (tag_left, tag_top, tag_right, tag_bottom),
            radius=5,
            fill="#2F6BFF",
            outline="#2F6BFF",
            width=1,
        )
        draw.text(
            (tag_left + tag_pad_x, tag_top + tag_pad_y - 1),
            field,
            font=tag_font,
            fill="#FFFFFF",
        )

    def _fit_font_for_box(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        available_w: float,
        available_h: float,
        preferred_size: int,
        min_size: int = 12,
    ) -> ImageFont.FreeTypeFont | ImageFont.ImageFont | None:
        for size in range(preferred_size, min_size - 1, -1):
            candidate = self._load_font(size)
            bbox = self._text_bbox(draw, text, candidate)
            text_w = bbox[2] - bbox[0]
            text_h = bbox[3] - bbox[1]
            if text_w <= available_w and text_h <= available_h:
                return candidate
        return None
