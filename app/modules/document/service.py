import html
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZIP_DEFLATED

import fitz
from docx import Document as DocxDocument
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.core.config import settings
from app.core.exception import BizException


PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([^{}\r\n]+?)\s*\}\}")
PLACEHOLDER_TOKEN_PATTERN = re.compile(r"(\{\{\s*[^{}\r\n]+?\s*\}\})")
PLACEHOLDER_SCAN_PATTERN = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}", re.DOTALL)
SUPPORTED_XML_PREFIXES = ("word/document", "word/header", "word/footer")
PREVIEW_FONT_PATHS = [
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/simhei.ttf"),
    Path("C:/Windows/Fonts/simsun.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
]
SUPPORTED_TEMPLATE_SUFFIXES = {".docx"}
WORD_XML_NAMESPACE = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

ET.register_namespace("w", WORD_XML_NAMESPACE)


class DocumentService:
    def ensure_docx_template(self, source_path: Path, output_path: Path | None = None) -> Path:
        suffix = source_path.suffix.lower()
        if suffix == ".docx":
            return source_path
        raise BizException("仅支持上传 .docx 模板", error_code="TEMPLATE_FILE_INVALID")

    def scan_template_fields(self, template_path: Path) -> list[str]:
        template_path = self.ensure_docx_template(
            template_path,
            settings.template_storage_path / "_converted" / f"{template_path.stem}.docx",
        )
        placeholders: set[str] = set()
        with zipfile.ZipFile(template_path, "r") as zf:
            for item in zf.infolist():
                if item.filename.endswith(".xml") and item.filename.startswith(SUPPORTED_XML_PREFIXES):
                    content = zf.read(item.filename).decode("utf-8")
                    visible_text = self._xml_to_visible_text(content)
                    placeholders.update(self._extract_placeholders_from_text(visible_text))
        return sorted(placeholders)

    def preview_template_text(self, template_path: Path, max_length: int = 600) -> str:
        template_path = self.ensure_docx_template(
            template_path,
            settings.template_storage_path / "_converted" / f"{template_path.stem}.docx",
        )
        raw_xml = self._read_document_xml(template_path)
        text = self._xml_to_visible_text(raw_xml)
        if not text:
            return "模板正文为空"
        if len(text) > max_length:
            return text[:max_length] + "..."
        return text

    def ai_template_text(self, template_path: Path, max_length: int = 4000) -> str:
        template_path = self.ensure_docx_template(
            template_path,
            settings.template_storage_path / "_converted" / f"{template_path.stem}.docx",
        )
        text = self._extract_ai_document_text(template_path)
        if not text:
            return "模板正文为空"
        if len(text) > max_length:
            return text[:max_length]
        return text

    def count_template_field_occurrences(self, template_path: Path, fields: list[str]) -> dict[str, int]:
        template_path = self.ensure_docx_template(
            template_path,
            settings.template_storage_path / "_converted" / f"{template_path.stem}.docx",
        )
        raw_xml = self._read_document_xml(template_path)
        text = self._xml_to_visible_text(raw_xml)
        counts: dict[str, int] = {}
        for field in fields:
            pattern = self._build_placeholder_match_pattern(field)
            counts[field] = len(pattern.findall(text))
        return counts

    def render_template_preview_image(
        self,
        template_path: Path,
        output_path: Path,
        title: str = "模板预览",
        fields: list[str] | None = None,
        field_occurrence_map: dict[str, int] | None = None,
        inferred_fields: list[str] | None = None,
        replacement_hints: list[dict] | None = None,
        overlay_template_path: Path | None = None,
        fallback_template_path: Path | None = None,
    ) -> Path:
        try:
            return self._render_exact_preview_image(
                template_path,
                output_path,
                fields=fields,
                field_occurrence_map=field_occurrence_map,
                inferred_fields=inferred_fields,
                replacement_hints=replacement_hints,
                overlay_template_path=overlay_template_path,
            )
        except Exception:
            return self._render_fallback_preview_image(
                fallback_template_path or template_path,
                output_path,
                title=title,
                inferred_fields=inferred_fields,
            )

    def render_template_preview_images(
        self,
        template_path: Path,
        output_dir: Path,
        file_stem: str,
        title: str = "模板预览",
        fields: list[str] | None = None,
        field_occurrence_map: dict[str, int] | None = None,
        inferred_fields: list[str] | None = None,
        replacement_hints: list[dict] | None = None,
        overlay_template_path: Path | None = None,
        fallback_template_path: Path | None = None,
        max_pages: int = 10,
    ) -> list[Path]:
        return self._render_exact_preview_images(
            template_path,
            output_dir,
            file_stem,
            fields=fields,
            field_occurrence_map=field_occurrence_map,
            inferred_fields=inferred_fields,
            replacement_hints=replacement_hints,
            overlay_template_path=overlay_template_path,
            max_pages=max_pages,
        )

    def generate_from_template(self, template_path: Path, application_no: str, data: dict, output_name: str | None = None) -> dict:
        required_fields = self.scan_template_fields(template_path)
        missing = [field for field in required_fields if not data.get(field)]
        if missing:
            raise BizException(f"模板缺少必要字段: {', '.join(missing)}", error_code="DOCUMENT_MISSING_FIELDS")

        generated_dir = settings.generated_storage_path / application_no
        generated_dir.mkdir(parents=True, exist_ok=True)
        source_suffix = template_path.suffix.lower()
        word_suffix = ".docx"
        safe_output_name = self._sanitize_output_name(output_name or application_no)
        word_path = generated_dir / f"{safe_output_name}{word_suffix}"
        pdf_path = generated_dir / f"{safe_output_name}.pdf"
        zip_path = settings.export_storage_path / f"{application_no}_{safe_output_name}.zip"

        if source_suffix == ".doc":
            with tempfile.TemporaryDirectory(prefix="proofdesk_doc_") as temp_dir:
                converted_template = Path(temp_dir) / f"{template_path.stem}.docx"
                self._convert_doc_to_docx(template_path, converted_template)
                self._replace_docx_content(converted_template, word_path, data)
        else:
            self._replace_docx_content(template_path, word_path, data)
        try:
            self._convert_pdf(word_path, pdf_path)
        except BizException as exc:
            if exc.error_code != "PDF_CONVERT_FAILED":
                raise
            pdf_path = None
        archive_files = [word_path]
        if pdf_path and pdf_path.exists():
            archive_files.append(pdf_path)
        self._zip_files(zip_path, archive_files)
        return {"word_path": word_path, "pdf_path": pdf_path, "zip_path": zip_path}

    @staticmethod
    def _sanitize_output_name(output_name: str) -> str:
        normalized = (output_name or "").strip()
        normalized = re.sub(r"[\\\\/:*?\"<>|]+", "-", normalized)
        normalized = re.sub(r"\s+", "-", normalized)
        normalized = normalized.strip(".-")
        return normalized or "proof-document"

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

    def replace_texts_with_placeholders(self, source_path: Path, output_path: Path, replacements: list[dict]) -> Path:
        source = source_path.resolve()
        target = output_path.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()

        if source.suffix.lower() == ".docx":
            self._replace_docx_texts_with_placeholders(source, target, replacements)
        else:
            raise BizException("仅支持上传 .docx 模板", error_code="TEMPLATE_FILE_INVALID")
        if not target.exists():
            raise BizException("模板占位符转换失败，未生成模板文件", error_code="TEMPLATE_PLACEHOLDERIZE_FAILED")
        return target

    def replace_docx_texts_with_placeholders_via_word(self, source_path: Path, output_path: Path, replacements: list[dict]) -> Path:
        return self.replace_docx_texts_with_placeholders_preserve_xml(source_path, output_path, replacements)

        source = source_path.resolve()
        target = output_path.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        if source.suffix.lower() != ".docx":
            raise BizException("仅支持对 .docx 使用 Word 原生替换", error_code="TEMPLATE_FILE_INVALID")
        self._replace_word_texts_with_placeholders(source, target, replacements)
        if not target.exists():
            raise BizException("模板占位符转换失败，未生成模板文件", error_code="TEMPLATE_PLACEHOLDERIZE_FAILED")
        return target

    def replace_docx_texts_with_placeholders_preserve_xml(self, source_path: Path, output_path: Path, replacements: list[dict]) -> Path:
        source = source_path.resolve()
        target = output_path.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        if source.suffix.lower() != ".docx":
            raise BizException("仅支持对 .docx 使用原始 XML 替换", error_code="TEMPLATE_FILE_INVALID")

        with zipfile.ZipFile(source, "r") as src, zipfile.ZipFile(target, "w", ZIP_DEFLATED) as dest:
            for item in src.infolist():
                content = src.read(item.filename)
                if item.filename.endswith(".xml") and item.filename.startswith(SUPPORTED_XML_PREFIXES):
                    content = self._replace_word_xml_text_nodes(content, replacements)
                dest.writestr(item, content)

        if not target.exists():
            raise BizException("模板占位符转换失败，未生成模板文件", error_code="TEMPLATE_PLACEHOLDERIZE_FAILED")
        return target

    def _replace_docx_texts_with_placeholders(self, source_path: Path, output_path: Path, replacements: list[dict]) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        document = DocxDocument(str(source_path))
        paragraphs = self._collect_docx_paragraph_entries(document)
        paragraph_texts = [item["text"] for item in paragraphs]
        self._apply_occurrence_aware_replacements(paragraphs, paragraph_texts, replacements)
        document.save(str(output_path))

    def _collect_docx_paragraph_entries(self, document) -> list[dict]:
        paragraphs: list[dict] = []
        paragraph_index = 0
        for paragraph in self._iter_docx_paragraphs(document):
            runs = list(paragraph.runs)
            if not runs:
                continue
            paragraph_text = "".join(run.text or "" for run in runs)
            paragraphs.append(
                {
                    "index": paragraph_index,
                    "text_nodes": runs,
                    "text": paragraph_text,
                    "replacements": [],
                }
            )
            paragraph_index += 1
        return paragraphs

    def _iter_docx_paragraphs(self, document):
        for paragraph in document.paragraphs:
            yield paragraph
        for table in document.tables:
            yield from self._iter_docx_table_paragraphs(table)
        for section in document.sections:
            for paragraph in section.header.paragraphs:
                yield paragraph
            for table in section.header.tables:
                yield from self._iter_docx_table_paragraphs(table)
            for paragraph in section.footer.paragraphs:
                yield paragraph
            for table in section.footer.tables:
                yield from self._iter_docx_table_paragraphs(table)

    def _iter_docx_table_paragraphs(self, table):
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    yield paragraph
                for nested_table in cell.tables:
                    yield from self._iter_docx_table_paragraphs(nested_table)

    def _replace_word_texts_with_placeholders(self, source_path: Path, output_path: Path, replacements: list[dict]) -> None:
        source = source_path.resolve()
        target = output_path.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)

        pythoncom = None
        word = None
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            word = win32com.client.DispatchEx("Word.Application")
            word.Visible = False
            word.DisplayAlerts = 0
            try:
                doc = word.Documents.Open(str(target), ReadOnly=False, ConfirmConversions=False)
                try:
                    for item in sorted(replacements, key=lambda current: len(str(current.get("original_text") or "")), reverse=True):
                        original_text = str(item.get("original_text") or "").strip()
                        placeholder = str(item.get("placeholder") or "").strip()
                        if original_text and placeholder:
                            replaced = False
                            for candidate in self._word_text_variants(original_text):
                                if self._replace_word_placeholder(doc, candidate, placeholder):
                                    replaced = True
                                    break
                            if not replaced:
                                for wildcard in self._word_wildcard_variants(original_text):
                                    if self._replace_word_placeholder(doc, wildcard, placeholder, match_wildcards=True):
                                        replaced = True
                                        break
                    doc.Save()
                finally:
                    doc.Close(False)
            finally:
                if word is not None:
                    word.Quit()
                if pythoncom is not None:
                    pythoncom.CoUninitialize()
        except Exception as exc:
            raise BizException(f"模板占位符转换失败: {exc}", error_code="TEMPLATE_PLACEHOLDERIZE_FAILED") from exc

    def _replace_word_xml_text_nodes(self, content: bytes, replacements: list[dict]) -> bytes:
        try:
            root = ET.fromstring(content)
        except ET.ParseError:
            return content

        paragraph_tag = f"{{{WORD_XML_NAMESPACE}}}p"
        text_tag = f"{{{WORD_XML_NAMESPACE}}}t"
        paragraphs: list[dict] = []
        paragraph_texts: list[str] = []
        for paragraph_index, paragraph in enumerate(root.iter(paragraph_tag)):
            text_nodes = [node for node in paragraph.iter(text_tag)]
            if not text_nodes:
                continue
            paragraph_text = "".join(node.text or "" for node in text_nodes)
            paragraphs.append(
                {
                    "index": paragraph_index,
                    "text_nodes": text_nodes,
                    "text": paragraph_text,
                    "replacements": [],
                }
            )
            paragraph_texts.append(paragraph_text)

        changed = self._apply_occurrence_aware_replacements(paragraphs, paragraph_texts, replacements)
        return ET.tostring(root, encoding="utf-8", xml_declaration=True) if changed else content

    def _apply_occurrence_aware_replacements(self, paragraphs: list[dict], paragraph_texts: list[str], replacements: list[dict]) -> bool:
        groups: dict[str, list[dict]] = {}
        for item in replacements:
            original_text = str(item.get("original_text") or "").strip()
            placeholder = str(item.get("placeholder") or "").strip()
            if not original_text or not placeholder:
                continue
            groups.setdefault(original_text, []).append(item)

        paragraph_lookup = {item["index"]: item for item in paragraphs}
        changed = False
        for original_text, items in groups.items():
            occurrences = self._collect_paragraph_occurrences(paragraphs, paragraph_texts, original_text)
            if not occurrences:
                continue

            if len(items) == 1:
                assignments = [(items[0], occurrence) for occurrence in occurrences]
            else:
                assignments = self._assign_occurrences_by_hint(items, occurrences)

            for item, occurrence in assignments:
                paragraph = paragraph_lookup.get(occurrence["paragraph_index"])
                if not paragraph:
                    continue
                paragraph["replacements"].append(
                    {
                        "start": occurrence["start"],
                        "end": occurrence["end"],
                        "placeholder": str(item.get("placeholder") or "").strip(),
                    }
                )

        for paragraph in paragraphs:
            for replacement in sorted(paragraph["replacements"], key=lambda current: current["start"], reverse=True):
                self._replace_match_in_text_nodes(
                    paragraph["text_nodes"],
                    replacement["start"],
                    replacement["end"],
                    replacement["placeholder"],
                )
                changed = True
        return changed

    def _collect_paragraph_occurrences(self, paragraphs: list[dict], paragraph_texts: list[str], original_text: str) -> list[dict]:
        occurrences: list[dict] = []
        order = 0
        for paragraph in paragraphs:
            matches = self._find_all_text_matches(paragraph["text"], original_text)
            if not matches:
                continue
            context = self._build_occurrence_context(paragraph_texts, paragraph["index"])
            for start, end in matches:
                occurrences.append(
                    {
                        "order": order,
                        "paragraph_index": paragraph["index"],
                        "start": start,
                        "end": end,
                        "context": context,
                    }
                )
                order += 1
        return occurrences

    def _assign_occurrences_by_hint(self, items: list[dict], occurrences: list[dict]) -> list[tuple[dict, dict]]:
        remaining = occurrences.copy()
        assignments: list[tuple[dict, dict]] = []
        for item in items:
            if not remaining:
                break
            occurrence_hint = str(item.get("occurrence_hint") or "").strip()
            target = max(
                remaining,
                key=lambda occurrence: (
                    self._score_occurrence_hint(occurrence_hint, occurrence["context"]),
                    -occurrence["order"],
                ),
            )
            assignments.append((item, target))
            remaining = [occurrence for occurrence in remaining if occurrence is not target]
        return assignments

    def _build_occurrence_context(self, paragraph_texts: list[str], paragraph_index: int) -> str:
        neighbors = []
        for index in range(max(0, paragraph_index - 1), min(len(paragraph_texts), paragraph_index + 2)):
            if paragraph_texts[index]:
                neighbors.append(paragraph_texts[index])
        return "\n".join(neighbors)

    def _score_occurrence_hint(self, occurrence_hint: str, context: str) -> int:
        hint = " ".join((occurrence_hint or "").replace("\xa0", " ").split())
        normalized_context = " ".join((context or "").replace("\xa0", " ").split())
        if not hint or not normalized_context:
            return 0
        if hint in normalized_context:
            return len(hint) + 100

        score = 0
        fragments = [fragment.strip() for fragment in re.split(r"[\n，。；：:()（）\[\]【】,]", hint) if fragment.strip()]
        for fragment in fragments:
            if fragment in normalized_context:
                score += len(fragment)

        compact_hint = re.sub(r"\s+", "", hint)
        compact_context = re.sub(r"\s+", "", normalized_context)
        if compact_hint and compact_hint in compact_context:
            score += len(compact_hint) + 50
        return score

    def _find_all_text_matches(self, full_text: str, original_text: str) -> list[tuple[int, int]]:
        matches: list[tuple[int, int]] = []
        start_at = 0
        while start_at < len(full_text):
            match = self._find_text_match(full_text[start_at:], original_text)
            if not match:
                break
            start = start_at + match[0]
            end = start_at + match[1]
            matches.append((start, end))
            start_at = max(end, start + 1)
        return matches

    def _replace_match_in_text_nodes(self, text_nodes: list[ET.Element], start: int, end: int, placeholder: str) -> None:
        positions: list[tuple[ET.Element, int, int, str]] = []
        cursor = 0
        for node in text_nodes:
            node_text = node.text or ""
            node_start = cursor
            node_end = cursor + len(node_text)
            positions.append((node, node_start, node_end, node_text))
            cursor = node_end

        touched = [(node, node_start, node_end, node_text) for node, node_start, node_end, node_text in positions if node_start < end and node_end > start]
        if not touched:
            return

        first_node, first_start, _, first_text = touched[0]
        last_node, last_start, _, last_text = touched[-1]
        prefix = first_text[: max(start - first_start, 0)]
        suffix = last_text[max(end - last_start, 0) :]

        if first_node is last_node:
            first_node.text = prefix + placeholder + suffix
        else:
            first_node.text = prefix + placeholder
            for node, *_ in touched[1:-1]:
                node.text = ""
            last_node.text = suffix

    def _find_text_match(self, full_text: str, original_text: str) -> tuple[int, int] | None:
        direct_index = full_text.find(original_text)
        if direct_index >= 0:
            return direct_index, direct_index + len(original_text)

        whitespace_flexible_pattern = self._build_whitespace_flexible_pattern(original_text)
        if not whitespace_flexible_pattern:
            return None
        match = re.search(whitespace_flexible_pattern, full_text)
        if not match:
            return None
        return match.start(), match.end()

    def _build_whitespace_flexible_pattern(self, text: str) -> str:
        segments = [re.escape(segment) for segment in re.split(r"\s+", text.strip()) if segment]
        if not segments:
            return ""
        return r"[\s\u00A0]*".join(segments)

    def _replace_word_content(self, source_path: Path, output_path: Path, data: dict) -> None:
        source = source_path.resolve()
        target = output_path.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()

        pythoncom = None
        word = None
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            word = win32com.client.DispatchEx("Word.Application")
            word.Visible = False
            word.DisplayAlerts = 0
            try:
                doc = word.Documents.Open(str(source), ReadOnly=False, ConfirmConversions=False)
                try:
                    for key, value in data.items():
                        for placeholder in self._placeholder_variants(str(key)):
                            self._replace_word_placeholder(doc, placeholder, str(value))

                    file_format = 0 if target.suffix.lower() == ".doc" else 16
                    doc.SaveAs2(str(target), FileFormat=file_format)
                finally:
                    doc.Close(False)
            finally:
                if word is not None:
                    word.Quit()
                if pythoncom is not None:
                    pythoncom.CoUninitialize()
        except Exception as exc:
            raise BizException(f"Word 妯℃澘濉厖澶辫触: {exc}", error_code="WORD_TEMPLATE_FILL_FAILED") from exc

        if not target.exists():
            raise BizException("Word 妯℃澘濉厖澶辫触锛屾湭鐢熸垚鏂囦欢", error_code="WORD_TEMPLATE_FILL_FAILED")

    def _replace_word_placeholder(self, doc, placeholder: str, value: str, match_wildcards: bool = False) -> None:
        replaced = False
        for story_type in range(1, 18):
            try:
                story_range = doc.StoryRanges(story_type)
            except Exception:
                continue
            while story_range is not None:
                if self._replace_word_range(story_range, placeholder, value, match_wildcards=match_wildcards):
                    replaced = True
                try:
                    story_range = story_range.NextStoryRange
                except Exception:
                    story_range = None
        return replaced

    def _replace_word_range(self, story_range, placeholder: str, value: str, match_wildcards: bool = False) -> None:
        finder = story_range.Find
        finder.ClearFormatting()
        finder.Replacement.ClearFormatting()
        finder.Text = placeholder
        finder.Replacement.Text = value
        finder.Forward = True
        finder.Wrap = 1
        finder.Format = False
        finder.MatchCase = False
        finder.MatchWholeWord = False
        finder.MatchWildcards = match_wildcards
        return bool(finder.Execute(Replace=2))

    def _word_text_variants(self, text: str) -> list[str]:
        normalized = text.replace("\u00A0", " ").strip()
        collapsed = " ".join(normalized.split())
        compact = re.sub(r"\s+", "", normalized)
        variants: list[str] = []
        for candidate in (
            text.strip(),
            normalized,
            collapsed,
            collapsed.replace(" ", "\u00A0"),
            collapsed.replace(" ", "^s"),
            collapsed.replace(" ", "^w"),
        ):
            if candidate and candidate not in variants:
                variants.append(candidate)
        if compact and compact not in variants and compact != collapsed:
            variants.append(compact)
        return variants

    def _word_wildcard_variants(self, text: str) -> list[str]:
        normalized = " ".join(text.replace("\u00A0", " ").split())
        segments = [segment for segment in normalized.split(" ") if segment]
        if len(segments) <= 1:
            return []
        wildcard = "*".join(segments)
        return [wildcard] if wildcard else []

    def _placeholder_variants(self, field: str) -> list[str]:
        return [
            f"{{{{{field}}}}}",
            f"{{{{ {field} }}}}",
            f"{{{{{field} }}}}",
            f"{{{{ {field}}}}}",
        ]

    def _convert_pdf(self, word_path: Path, pdf_path: Path) -> None:
        try:
            self._convert_with_libreoffice(word_path, pdf_path, "pdf")
        except Exception as exc:
            raise BizException(f"PDF 转换失败，请确认已安装 LibreOffice: {exc}", error_code="PDF_CONVERT_FAILED") from exc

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

    def _extract_ai_document_text(self, template_path: Path) -> str:
        with zipfile.ZipFile(template_path, "r") as zf:
            parts: list[str] = []
            for item in zf.infolist():
                if not item.filename.endswith(".xml") or not item.filename.startswith(SUPPORTED_XML_PREFIXES):
                    continue
                try:
                    raw_xml = zf.read(item.filename).decode("utf-8")
                except UnicodeDecodeError:
                    continue
                text = self._xml_to_ai_text(raw_xml)
                if text:
                    parts.append(text)
        return "\n\n".join(part for part in parts if part).strip()

    def _convert_doc_to_docx(self, source_path: Path, target_path: Path) -> Path:
        try:
            return self._convert_with_libreoffice(source_path, target_path, "docx")
        except Exception as exc:
            raise BizException(f".doc 模板转换失败，请确认已安装 LibreOffice: {exc}", error_code="DOC_CONVERT_FAILED") from exc

        source = source_path.resolve()
        target = target_path.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        pythoncom = None
        word = None
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            word = win32com.client.DispatchEx("Word.Application")
            word.Visible = False
            word.DisplayAlerts = 0
            try:
                doc = word.Documents.Open(str(source), ReadOnly=True, ConfirmConversions=False)
                try:
                    # 16 is wdFormatXMLDocument, the standard .docx format.
                    doc.SaveAs2(str(target), FileFormat=16)
                finally:
                    doc.Close(False)
            finally:
                if word is not None:
                    word.Quit()
                if pythoncom is not None:
                    pythoncom.CoUninitialize()
        except Exception as exc:
            raise BizException(f".doc 模板转换失败，请确认已安装 LibreOffice: {exc}", error_code="DOC_CONVERT_FAILED") from exc

        if not target.exists():
            raise BizException(".doc 模板转换失败，未生成 .docx 文件", error_code="DOC_CONVERT_FAILED")
        return target

    def _export_word_to_pdf(self, source_path: Path, pdf_path: Path) -> Path:
        try:
            return self._convert_with_libreoffice(source_path, pdf_path, "pdf")
        except Exception as exc:
            raise BizException(f"模板预览 PDF 生成失败，请确认已安装 LibreOffice: {exc}", error_code="DOCUMENT_PREVIEW_PDF_FAILED") from exc

        source = source_path.resolve()
        target = pdf_path.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        pythoncom = None
        word = None
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            word = win32com.client.Dispatch("Word.Application")
            word.Visible = False
            word.DisplayAlerts = 0
            try:
                doc = word.Documents.Open(str(source), ReadOnly=True, ConfirmConversions=False)
                try:
                    doc.ExportAsFixedFormat(OutputFileName=str(target), ExportFormat=17)
                finally:
                    doc.Close(False)
            finally:
                if word is not None:
                    word.Quit()
                if pythoncom is not None:
                    pythoncom.CoUninitialize()
        except Exception as exc:
            raise BizException(f"模板预览 PDF 生成失败: {exc}", error_code="DOCUMENT_PREVIEW_PDF_FAILED") from exc
        if not target.exists():
            raise BizException("模板预览 PDF 生成失败", error_code="DOCUMENT_PREVIEW_PDF_FAILED")
        return target

    def _convert_with_libreoffice(self, source_path: Path, target_path: Path, convert_to: str) -> Path:
        source = source_path.resolve()
        target = target_path.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()

        libreoffice = self._find_libreoffice_binary()
        temp_root = settings.template_storage_path / "_libreoffice"
        temp_path = temp_root / f".proofdesk_lo_{uuid.uuid4().hex}"
        try:
            profile_dir = temp_path / "profile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            outdir = str(target.parent)
            if os.name == "nt":
                try:
                    relative_outdir = target.parent.relative_to(Path.cwd().resolve())
                    outdir = str(relative_outdir) or "."
                except ValueError:
                    outdir = outdir.replace("\\", "/")
            command = [
                libreoffice,
                "--headless",
                "--nologo",
                "--nofirststartwizard",
                f"-env:UserInstallation={profile_dir.as_uri()}",
                "--convert-to",
                convert_to,
                "--outdir",
                outdir,
                str(source),
            ]
            completed = subprocess.run(command, capture_output=True, text=True, timeout=180)
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout or "").strip()
                raise RuntimeError(detail or f"LibreOffice exited with code {completed.returncode}")

            extension = convert_to.split(":", 1)[0]
            expected = target.parent / f"{source.stem}.{extension}"
            if not expected.exists():
                matches = sorted(target.parent.glob(f"{source.stem}.*"))
                if len(matches) == 1:
                    expected = matches[0]
            if not expected.exists():
                detail = (completed.stdout or completed.stderr or "").strip()
                raise RuntimeError(detail or "LibreOffice did not generate output file")
            shutil.move(str(expected), str(target))
        finally:
            shutil.rmtree(temp_path, ignore_errors=True)
        return target

    @staticmethod
    def _find_libreoffice_binary() -> str:
        for candidate in ("soffice", "libreoffice"):
            found = shutil.which(candidate)
            if found:
                return found
        windows_candidates = (
            Path("D:/LibreOffice/program/soffice.com"),
            Path("D:/LibreOffice/program/soffice.exe"),
            Path("C:/Program Files/LibreOffice/program/soffice.com"),
            Path("C:/Program Files/LibreOffice/program/soffice.exe"),
            Path("C:/Program Files (x86)/LibreOffice/program/soffice.com"),
            Path("C:/Program Files (x86)/LibreOffice/program/soffice.exe"),
        )
        for candidate in windows_candidates:
            if candidate.exists():
                return str(candidate)
        raise RuntimeError("LibreOffice executable not found")

    def _render_exact_preview_image(
        self,
        template_path: Path,
        output_path: Path,
        fields: list[str] | None = None,
        field_occurrence_map: dict[str, int] | None = None,
        inferred_fields: list[str] | None = None,
        replacement_hints: list[dict] | None = None,
        overlay_template_path: Path | None = None,
    ) -> Path:
        generated = self._render_exact_preview_images(
            template_path,
            output_path.parent,
            output_path.stem,
            fields=fields,
            field_occurrence_map=field_occurrence_map,
            inferred_fields=inferred_fields,
            replacement_hints=replacement_hints,
            overlay_template_path=overlay_template_path,
            max_pages=1,
        )
        first_page = generated[0]
        if first_page != output_path:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            first_page.replace(output_path)
        return output_path

    def _render_exact_preview_images(
        self,
        template_path: Path,
        output_dir: Path,
        file_stem: str,
        fields: list[str] | None = None,
        field_occurrence_map: dict[str, int] | None = None,
        inferred_fields: list[str] | None = None,
        replacement_hints: list[dict] | None = None,
        overlay_template_path: Path | None = None,
        max_pages: int = 10,
    ) -> list[Path]:
        output_dir.mkdir(parents=True, exist_ok=True)
        temp_path = output_dir / f".proofdesk_preview_{uuid.uuid4().hex}"
        try:
            temp_path.mkdir(parents=True, exist_ok=True)
            temp_dir = str(temp_path)
            pdf_path = Path(temp_dir) / f"{template_path.stem}.pdf"
            self._export_word_to_pdf(template_path, pdf_path)
            overlay_doc = None
            overlay_pdf_path = None
            if overlay_template_path and overlay_template_path.resolve() != template_path.resolve():
                try:
                    overlay_pdf_path = Path(temp_dir) / f"{overlay_template_path.stem}_overlay.pdf"
                    self._export_word_to_pdf(overlay_template_path, overlay_pdf_path)
                except Exception:
                    overlay_pdf_path = None

            doc = fitz.open(pdf_path)
            try:
                if overlay_pdf_path and overlay_pdf_path.exists():
                    overlay_doc = fitz.open(overlay_pdf_path)
                if doc.page_count == 0:
                    raise BizException("模板预览 PDF 为空", error_code="DOCUMENT_PREVIEW_PDF_EMPTY")
                zoom = 2.0
                matrix = fitz.Matrix(zoom, zoom)
                font = self._load_font(22)
                preview_fields = fields or self.scan_template_fields(template_path)
                output_paths: list[Path] = []
                for page_index in range(min(doc.page_count, max_pages)):
                    page = doc[page_index]
                    overlay_page = None
                    if overlay_doc and page_index < overlay_doc.page_count:
                        overlay_page = overlay_doc[page_index]
                    pix = page.get_pixmap(matrix=matrix, alpha=False)
                    image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    draw = ImageDraw.Draw(image)

                    for field in preview_fields:
                        expected_matches = max(1, int((field_occurrence_map or {}).get(field, 1)))
                        segments = self._resolve_preview_segments(
                            page=page,
                            field=field,
                            expected_matches=expected_matches,
                            overlay_page=overlay_page,
                            replacement_hints=replacement_hints or [],
                        )
                        for segment in segments:
                            rect = segment["rect"]
                            display_field = segment.get("text", field)
                            x0 = rect.x0 * zoom
                            y0 = rect.y0 * zoom
                            x1 = rect.x1 * zoom
                            y1 = rect.y1 * zoom
                            self._draw_placeholder_overlay(draw, font, display_field, x0, y0, x1, y1)

                    if inferred_fields:
                        self._draw_inferred_variable_overlays(page, draw, font, inferred_fields, zoom)

                    image = self._compose_preview_page_image(image)
                    output_path = output_dir / f"{file_stem}_{page_index + 1}.png"
                    image.save(output_path, format="PNG")
                    output_paths.append(output_path)

                return output_paths
            finally:
                doc.close()
                if overlay_doc is not None:
                    overlay_doc.close()
        finally:
            shutil.rmtree(temp_path, ignore_errors=True)

    def _resolve_preview_rects(
        self,
        page,
        field: str,
        expected_matches: int,
        overlay_page=None,
        replacement_hints: list[dict] | None = None,
    ) -> list:
        rects: list = []
        page_rects = self._placeholder_rects_for_page(page, field, expected_matches)
        rects.extend(page_rects)
        if len(rects) >= expected_matches:
            return rects[:expected_matches]

        for item in replacement_hints or []:
            item_field = str(item.get("name") or "").strip()
            original_text = str(item.get("original_text") or "").strip()
            occurrence_hint = str(item.get("occurrence_hint") or "").strip()
            if item_field != field or not original_text:
                continue
            search_page = overlay_page or page
            matched = self._search_replacement_rects(
                search_page,
                original_text,
                occurrence_hint=occurrence_hint,
                max_matches=expected_matches,
            )
            for rect in matched:
                rect = self._normalize_preview_rects([rect], source_page=search_page, target_page=page)[0]
                if not self._contains_similar_rect(rects, rect):
                    rects.append(rect)
                if len(rects) >= expected_matches:
                    return rects[:expected_matches]
        return rects[:expected_matches]

    def _resolve_preview_segments(
        self,
        page,
        field: str,
        expected_matches: int,
        overlay_page=None,
        replacement_hints: list[dict] | None = None,
    ) -> list[dict]:
        placeholder_segments = self._placeholder_segments_for_page(page, field, expected_matches)
        if placeholder_segments:
            return placeholder_segments

        rects = self._resolve_preview_rects(
            page=page,
            field=field,
            expected_matches=expected_matches,
            overlay_page=overlay_page,
            replacement_hints=replacement_hints,
        )
        return [{"rect": rect, "text": field} for rect in rects]

    def _placeholder_segments_for_page(self, page, field: str, expected_matches: int) -> list[dict]:
        placeholder = f"{{{{{field}}}}}"
        rects = page.search_for(placeholder)
        if rects:
            clustered_rects = self._cluster_rects(rects)
            if len(clustered_rects) < expected_matches:
                for rect in page.search_for(field):
                    if not self._contains_similar_rect(clustered_rects, rect):
                        clustered_rects.append(rect)
                    if len(clustered_rects) >= expected_matches:
                        break
            if expected_matches <= 1:
                if not clustered_rects:
                    return []
                if len(clustered_rects) == 1:
                    return [{"rect": clustered_rects[0], "text": field}]
                field_parts = self._split_field_for_rects(field, clustered_rects)
                return [
                    {"rect": rect, "text": text}
                    for rect, text in zip(clustered_rects, field_parts)
                    if text
                ]
            return [{"rect": rect, "text": field} for rect in clustered_rects[:expected_matches]]

        return self._search_wrapped_placeholder_segments(page, placeholder, field, max_matches=expected_matches)

    def _placeholder_rects_for_page(self, page, field: str, expected_matches: int) -> list:
        placeholder = f"{{{{{field}}}}}"
        rects = page.search_for(placeholder)
        if not rects:
            wrapped_rects = self._search_wrapped_placeholder_rects(page, placeholder, max_matches=expected_matches)
            if wrapped_rects:
                return wrapped_rects
            return []
        clustered_rects = self._cluster_rects(rects)
        if len(clustered_rects) < expected_matches:
            for rect in page.search_for(field):
                if not self._contains_similar_rect(clustered_rects, rect):
                    clustered_rects.append(rect)
                if len(clustered_rects) >= expected_matches:
                    break
        if expected_matches <= 1:
            merged = self._merge_rects(page, clustered_rects)
            return [merged] if merged else []
        return clustered_rects[:expected_matches]

    def _search_wrapped_placeholder_rects(self, page, placeholder: str, max_matches: int = 1) -> list:
        return [segment["rect"] for segment in self._search_wrapped_placeholder_segments(page, placeholder, "", max_matches=max_matches)]

    def _search_wrapped_placeholder_segments(self, page, placeholder: str, field: str, max_matches: int = 1) -> list[dict]:
        char_segments = self._search_wrapped_placeholder_segments_by_chars(page, placeholder, field, max_matches=max_matches)
        if char_segments:
            return char_segments

        compact_target = re.sub(r"\s+", "", placeholder.replace("\xa0", " ").strip())
        if not compact_target:
            return []

        words = sorted(page.get_text("words"), key=lambda item: (item[5], item[6], item[7]))
        matches: list[list[dict]] = []
        max_window = min(12, len(words))

        for start in range(len(words)):
            compact_text = ""
            window_words = []
            start_block = words[start][5]
            start_line = words[start][6]
            for end in range(start, min(len(words), start + max_window)):
                word = words[end]
                if word[5] != start_block:
                    break
                if word[6] - start_line > 2:
                    break
                window_words.append(word)
                compact_text += re.sub(r"\s+", "", str(word[4]).replace("\xa0", " "))
                index = compact_text.find(compact_target)
                if index < 0:
                    continue
                line_segments = self._window_substring_line_segments(window_words, compact_target, index, field)
                if line_segments:
                    duplicate = any(
                        len(existing) == len(line_segments)
                        and all(
                            self._contains_similar_rect([current["rect"]], candidate["rect"])
                            for current, candidate in zip(existing, line_segments)
                        )
                        for existing in matches
                    )
                    if not duplicate:
                        matches.append(line_segments)
                    if len(matches) >= max_matches:
                        break
            if len(matches) >= max_matches:
                break

        if not matches:
            return []
        if max_matches <= 1:
            return matches[0]
        flattened: list[dict] = []
        for item in matches[:max_matches]:
            flattened.extend(item)
        return flattened

    def _search_wrapped_placeholder_segments_by_chars(self, page, placeholder: str, field: str, max_matches: int = 1) -> list[dict]:
        compact_target = re.sub(r"\s+", "", placeholder.replace("\xa0", " ").strip())
        if not compact_target:
            return []

        try:
            raw = page.get_text("rawdict")
        except Exception:
            return []

        matches: list[list[dict]] = []
        line_entries = self._collect_page_char_lines(raw)
        if not line_entries:
            return []

        for start in range(len(line_entries)):
            combined_chars: list[dict] = []
            for end in range(start, min(len(line_entries), start + 3)):
                if end > start and not self._char_lines_are_contiguous(line_entries[end - 1], line_entries[end]):
                    break
                combined_chars.extend(line_entries[end]["chars"])
                combined_text = "".join(item["char"] for item in combined_chars)
                found_at = combined_text.find(compact_target)
                if found_at < 0:
                    continue
                matched_chars = combined_chars[found_at : found_at + len(compact_target)]
                if len(matched_chars) != len(compact_target):
                    continue

                groups: list[dict] = []
                current_group: list[dict] = []
                current_line = None
                for item in matched_chars:
                    rect = item["rect"]
                    line_key = round(rect.y0, 1)
                    if current_line is None or abs(line_key - current_line) <= 1.5:
                        current_group.append(item)
                        current_line = line_key if current_line is None else current_line
                    else:
                        groups.append({"chars": current_group})
                        current_group = [item]
                        current_line = line_key
                if current_group:
                    groups.append({"chars": current_group})

                raw_segments: list[dict] = []
                for group in groups:
                    rects = [entry["rect"] for entry in group["chars"]]
                    merged = rects[0]
                    for rect in rects[1:]:
                        merged |= rect
                    raw_text = "".join(entry["char"] for entry in group["chars"])
                    inner_text = raw_text.replace("{", "").replace("}", "")
                    raw_segments.append(
                        {
                            "rect": merged,
                            "raw_text": raw_text,
                            "inner_text": inner_text,
                        }
                    )

                if not raw_segments:
                    continue

                # If braces fall onto their own visual line, merge them into the nearest
                # actual content line so we do not draw an extra empty box.
                normalized_segments: list[dict] = []
                for segment in raw_segments:
                    if segment["inner_text"]:
                        normalized_segments.append(segment)
                        continue
                    if normalized_segments:
                        normalized_segments[-1]["rect"] |= segment["rect"]
                    elif len(raw_segments) > 1:
                        raw_segments[1]["rect"] |= segment["rect"]

                if not normalized_segments:
                    normalized_segments = raw_segments

                segments: list[dict] = []
                if field:
                    consumed = 0
                    for index, segment in enumerate(normalized_segments):
                        inner_text = segment["inner_text"]
                        if index == len(normalized_segments) - 1:
                            display_text = field[consumed:]
                        else:
                            take = min(len(inner_text), max(len(field) - consumed, 0))
                            display_text = field[consumed : consumed + take]
                            consumed += take
                        segments.append({"rect": segment["rect"], "text": display_text})
                else:
                    for segment in normalized_segments:
                        segments.append({"rect": segment["rect"], "text": segment["inner_text"] or field})

                duplicate = any(
                    len(existing) == len(segments)
                    and all(self._contains_similar_rect([current["rect"]], candidate["rect"]) for current, candidate in zip(existing, segments))
                    for existing in matches
                )
                if not duplicate:
                    matches.append(segments)
                if len(matches) >= max_matches:
                    break
            if len(matches) >= max_matches:
                break

        if not matches:
            return []
        if max_matches <= 1:
            return matches[0]
        flattened: list[dict] = []
        for item in matches[:max_matches]:
            flattened.extend(item)
        return flattened

    def _collect_page_char_lines(self, raw: dict) -> list[dict]:
        line_entries: list[dict] = []
        blocks = raw.get("blocks", []) if isinstance(raw, dict) else []
        for block_index, block in enumerate(blocks):
            for line_index, line in enumerate(block.get("lines") or []):
                compact_chars: list[dict] = []
                spans = line.get("spans") or []
                for span in spans:
                    for char in span.get("chars") or []:
                        ch = str(char.get("c") or "")
                        normalized = "" if ch.isspace() else ch.replace("\xa0", "")
                        if not normalized:
                            continue
                        bbox = char.get("bbox")
                        if not bbox or len(bbox) != 4:
                            continue
                        compact_chars.append(
                            {
                                "char": normalized,
                                "rect": fitz.Rect(bbox[0], bbox[1], bbox[2], bbox[3]),
                            }
                        )
                if not compact_chars:
                    continue
                merged = compact_chars[0]["rect"]
                for item in compact_chars[1:]:
                    merged |= item["rect"]
                line_entries.append(
                    {
                        "block_index": block_index,
                        "line_index": line_index,
                        "rect": merged,
                        "chars": compact_chars,
                    }
                )
        return sorted(line_entries, key=lambda item: (round(item["rect"].y0, 1), item["rect"].x0))

    def _char_lines_are_contiguous(self, previous_line: dict, current_line: dict) -> bool:
        previous_rect = previous_line["rect"]
        current_rect = current_line["rect"]
        if current_rect.y0 < previous_rect.y0 - 2:
            return False
        max_gap = max(previous_rect.height, current_rect.height) * 2.2 + 6
        return current_rect.y0 - previous_rect.y1 <= max_gap

    def _window_substring_line_rects(self, words, compact_target: str, start_index: int) -> list:
        return [segment["rect"] for segment in self._window_substring_line_segments(words, compact_target, start_index, "")]

    def _window_substring_line_segments(self, words, compact_target: str, start_index: int, field: str) -> list[dict]:
        compact_lengths = [len(re.sub(r"\s+", "", str(word[4]).replace("\xa0", " "))) for word in words]
        consumed = 0
        first_index = 0
        while first_index < len(words) and consumed + compact_lengths[first_index] <= start_index:
            consumed += compact_lengths[first_index]
            first_index += 1
        if first_index >= len(words):
            return []

        target_end = start_index + len(compact_target)
        last_index = first_index
        consumed_end = consumed + compact_lengths[first_index]
        while last_index + 1 < len(words) and consumed_end < target_end:
            last_index += 1
            consumed_end += compact_lengths[last_index]

        line_groups: dict[tuple[int, int], list] = {}
        local_start = start_index - consumed
        local_end = target_end - (consumed_end - compact_lengths[last_index])
        for index in range(first_index, last_index + 1):
            word = words[index]
            rect = fitz.Rect(word[0], word[1], word[2], word[3])
            text = re.sub(r"\s+", "", str(word[4]).replace("\xa0", " "))
            if not text:
                continue
            start_char = 0
            end_char = len(text)
            if index == first_index:
                start_char = max(0, local_start)
            if index == last_index:
                end_char = min(len(text), local_end)
            trimmed = self._trim_rect_by_char_range(rect, text, start_char, end_char)
            if trimmed is None:
                continue
            fragment_text = text[start_char:end_char]
            key = (word[5], word[6])
            line_groups.setdefault(key, []).append((trimmed, fragment_text))

        merged_lines: list[dict] = []
        placeholder_inner = re.sub(r"^\{\{|\}\}$", "", compact_target)
        consumed_chars = 0
        for key in sorted(line_groups.keys()):
            merged = line_groups[key][0][0]
            line_compact = ""
            for rect, fragment_text in line_groups[key]:
                line_compact += fragment_text
            for rect, _fragment_text in line_groups[key][1:]:
                merged |= rect
            inner_fragment = line_compact.replace("{", "").replace("}", "")
            if field:
                fragment_length = min(len(inner_fragment), max(len(field) - consumed_chars, 0))
                display_text = field[consumed_chars : consumed_chars + fragment_length]
                consumed_chars += fragment_length
            else:
                display_text = inner_fragment or placeholder_inner
            merged_lines.append({"rect": merged, "text": display_text})
        return merged_lines

    def _normalize_preview_rects(self, rects, source_page, target_page) -> list:
        if source_page is None or target_page is None:
            return rects
        source_width = max(float(source_page.rect.width), 1.0)
        source_height = max(float(source_page.rect.height), 1.0)
        scale_x = float(target_page.rect.width) / source_width
        scale_y = float(target_page.rect.height) / source_height
        normalized = []
        for rect in rects:
            normalized.append(
                fitz.Rect(
                    rect.x0 * scale_x,
                    rect.y0 * scale_y,
                    rect.x1 * scale_x,
                    rect.y1 * scale_y,
                )
            )
        return normalized

    def _contains_similar_rect(self, existing_rects, candidate_rect) -> bool:
        for rect in existing_rects:
            overlap_x = max(0.0, min(rect.x1, candidate_rect.x1) - max(rect.x0, candidate_rect.x0))
            overlap_y = max(0.0, min(rect.y1, candidate_rect.y1) - max(rect.y0, candidate_rect.y0))
            if overlap_x > 0 and overlap_y > 0:
                return True
            if self._rect_distance(rect, candidate_rect) <= 12:
                return True
        return False

    def _search_replacement_rects(self, page, original_text: str, occurrence_hint: str = "", max_matches: int = 1):
        sequence_rects = self._search_sequence_rects(page, original_text, occurrence_hint=occurrence_hint, max_matches=max_matches)
        if len(sequence_rects) >= max_matches:
            return sequence_rects[:max_matches]

        collected_rects = list(sequence_rects)
        candidates = self._replacement_search_candidates(original_text)
        for candidate in candidates:
            rects = page.search_for(candidate)
            if rects:
                collected_rects.extend(rects)

        tokens = [token for token in re.split(r"\s+", original_text.strip()) if token]
        if len(tokens) > 1 or self._looks_like_compact_date(original_text):
            token_rects = self._collect_token_rects(page, self._token_search_candidates(original_text), include_all=True)
            collected_rects.extend(token_rects)

        char_chunks = self._split_dense_text_chunks(original_text)
        if char_chunks:
            chunk_rects = self._collect_token_rects(page, char_chunks, include_all=True)
            collected_rects.extend(chunk_rects)

        clusters = self._cluster_rects(collected_rects)
        if not clusters:
            return []
        if max_matches <= 1:
            merged = self._merge_rects(page, collected_rects, occurrence_hint=occurrence_hint)
            return [merged] if merged else []
        if occurrence_hint:
            anchor = self._find_occurrence_anchor(page, occurrence_hint, original_text=original_text)
            if anchor is not None:
                clusters = sorted(clusters, key=lambda rect: self._rect_distance(rect, anchor))
        return clusters[:max_matches]

    def _search_sequence_rects(self, page, original_text: str, occurrence_hint: str = "", max_matches: int = 1) -> list:
        compact_target = re.sub(r"\s+", "", original_text.replace("\xa0", " ").strip())
        if not compact_target:
            return []

        words = sorted(page.get_text("words"), key=lambda item: (item[5], item[6], item[7]))
        candidates: list[tuple[int, float, fitz.Rect]] = []
        max_window = min(5, len(words))
        anchor = self._find_occurrence_anchor(page, occurrence_hint, original_text=original_text) if occurrence_hint else None

        for start in range(len(words)):
            compact_text = ""
            window_words = []
            start_block = words[start][5]
            start_line = words[start][6]
            for end in range(start, min(len(words), start + max_window)):
                word = words[end]
                if word[5] != start_block or word[6] != start_line:
                    break
                window_words.append(word)
                compact_text += re.sub(r"\s+", "", str(word[4]).replace("\xa0", " "))
                index = compact_text.find(compact_target)
                if index < 0:
                    continue
                rect = self._window_substring_rect(window_words, compact_target, index)
                if rect is None:
                    continue
                extra_chars = max(0, len(compact_text) - len(compact_target))
                distance = self._rect_distance(rect, anchor) if anchor is not None else 0.0
                candidates.append((extra_chars, distance, rect))

        if anchor is not None:
            candidates.sort(key=lambda item: (item[1], item[0], item[2].y0, item[2].x0))
        else:
            candidates.sort(key=lambda item: (item[0], item[1], item[2].y0, item[2].x0))
        matches: list[fitz.Rect] = []
        for _, _, rect in candidates:
            if self._contains_similar_rect(matches, rect):
                continue
            matches.append(rect)
            if len(matches) >= max_matches:
                break
        return matches

    def _window_substring_rect(self, words, compact_target: str, start_index: int):
        compact_lengths = [len(re.sub(r"\s+", "", str(word[4]).replace("\xa0", " "))) for word in words]
        consumed = 0
        first_index = 0
        while first_index < len(words) and consumed + compact_lengths[first_index] <= start_index:
            consumed += compact_lengths[first_index]
            first_index += 1
        if first_index >= len(words):
            return None

        target_end = start_index + len(compact_target)
        last_index = first_index
        consumed_end = consumed + compact_lengths[first_index]
        while last_index + 1 < len(words) and consumed_end < target_end:
            last_index += 1
            consumed_end += compact_lengths[last_index]

        rects = []
        local_start = start_index - consumed
        local_end = target_end - (consumed_end - compact_lengths[last_index])
        for index in range(first_index, last_index + 1):
            word = words[index]
            rect = fitz.Rect(word[0], word[1], word[2], word[3])
            text = re.sub(r"\s+", "", str(word[4]).replace("\xa0", " "))
            if not text:
                continue
            start_char = 0
            end_char = len(text)
            if index == first_index:
                start_char = max(0, local_start)
            if index == last_index:
                end_char = min(len(text), local_end)
            trimmed = self._trim_rect_by_char_range(rect, text, start_char, end_char)
            if trimmed is not None:
                rects.append(trimmed)
        if not rects:
            return None
        merged = rects[0]
        for rect in rects[1:]:
            merged |= rect
        return merged

    def _trim_rect_by_char_range(self, rect, text: str, start_char: int, end_char: int):
        length = max(len(text), 1)
        start_ratio = max(0.0, min(1.0, start_char / length))
        end_ratio = max(0.0, min(1.0, end_char / length))
        if end_ratio <= start_ratio:
            return None
        width = rect.x1 - rect.x0
        return fitz.Rect(
            rect.x0 + width * start_ratio,
            rect.y0,
            rect.x0 + width * end_ratio,
            rect.y1,
        )

    def _replacement_search_candidates(self, original_text: str) -> list[str]:
        candidates: list[str] = []
        raw = original_text.strip()
        collapsed = " ".join(raw.replace("\xa0", " ").split())
        compact = re.sub(r"\s+", "", raw.replace("\xa0", " "))
        expanded_date = self._expand_compact_date(raw)
        for candidate in (raw, collapsed, compact, expanded_date):
            if candidate and candidate not in candidates:
                candidates.append(candidate)
        return candidates

    def _expand_compact_date(self, original_text: str) -> str:
        compact = re.sub(r"\s+", "", original_text.replace("\xa0", " ").strip())
        match = re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日", compact)
        if not match:
            return ""
        year, month, day = match.groups()
        return f"{year} 年 {month} 月 {day} 日"

    def _collect_token_rects(self, page, tokens: list[str], include_all: bool = False):
        rects = []
        for token in tokens:
            found = page.search_for(token)
            if not found:
                continue
            if include_all:
                rects.extend(found)
            else:
                rects.append(found[0])
        return rects

    def _token_search_candidates(self, original_text: str) -> list[str]:
        compact = re.sub(r"\s+", "", original_text.replace("\xa0", " ").strip())
        date_match = re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日", compact)
        if date_match:
            year, month, day = date_match.groups()
            return [year, month, day]
        tokens = [token for token in re.split(r"\s+", original_text.strip()) if token]
        return tokens

    def _looks_like_compact_date(self, original_text: str) -> bool:
        compact = re.sub(r"\s+", "", original_text.replace("\xa0", " ").strip())
        return bool(re.fullmatch(r"\d{4}年\d{1,2}月\d{1,2}日", compact))

    def _split_dense_text_chunks(self, original_text: str, chunk_size: int = 6) -> list[str]:
        compact = re.sub(r"\s+", "", original_text.replace("\xa0", " ").strip())
        if len(compact) < chunk_size * 2:
            return []
        chunks: list[str] = []
        for start in range(0, max(1, len(compact) - chunk_size + 1)):
            chunk = compact[start : start + chunk_size]
            if len(chunk) >= 4:
                if chunk not in chunks:
                    chunks.append(chunk)
        return chunks

    def _cluster_rects(self, rects) -> list:
        if not rects:
            return []
        if len(rects) == 1:
            return [rects[0]]

        sorted_rects = sorted(rects, key=lambda rect: (round(rect.y0, 1), rect.x0))
        clusters: list[list] = []
        current_cluster = [sorted_rects[0]]
        line_threshold = max(8.0, sorted_rects[0].height * 0.8)
        for rect in sorted_rects[1:]:
            last = current_cluster[-1]
            same_line = abs(rect.y0 - last.y0) <= line_threshold
            close_enough = rect.x0 - last.x1 <= 36
            if same_line and close_enough:
                current_cluster.append(rect)
            else:
                clusters.append(current_cluster)
                current_cluster = [rect]
        clusters.append(current_cluster)

        merged_clusters = []
        for cluster in clusters:
            merged = cluster[0]
            for rect in cluster[1:]:
                merged |= rect
            merged_clusters.append(merged)
        return merged_clusters

    def _merge_rects(self, page, rects, occurrence_hint: str = ""):
        clusters = self._cluster_rects(rects)
        if not clusters:
            return None
        if len(clusters) == 1:
            return clusters[0]

        anchor = self._find_occurrence_anchor(page, occurrence_hint) if occurrence_hint else None
        if anchor is not None:
            return min(clusters, key=lambda merged: self._rect_distance(merged, anchor))
        else:
            return max(clusters, key=lambda merged: merged.x1 - merged.x0)

    def _rect_distance(self, rect, anchor) -> float:
        center_x = (rect.x0 + rect.x1) / 2
        center_y = (rect.y0 + rect.y1) / 2
        anchor_x = (anchor.x0 + anchor.x1) / 2
        anchor_y = (anchor.y0 + anchor.y1) / 2
        return ((center_x - anchor_x) ** 2 + (center_y - anchor_y) ** 2) ** 0.5

    def _find_occurrence_anchor(self, page, occurrence_hint: str, original_text: str = ""):
        hint = " ".join((occurrence_hint or "").replace("\xa0", " ").split())
        if not hint:
            return None

        direct_candidates = [hint]
        compact = re.sub(r"\s+", "", hint)
        if compact and compact not in direct_candidates:
            direct_candidates.append(compact)

        for candidate in direct_candidates:
            rects = page.search_for(candidate)
            if rects:
                return rects[0]

        segments = [segment.strip(" ，。；：:()（）[]【】,") for segment in re.split(r"[\n，。；：:()（）\[\]【】]", hint) if segment.strip()]
        meaningful_segments = [segment for segment in segments if len(re.sub(r"\s+", "", segment)) >= 4]
        for segment in meaningful_segments:
            for candidate in self._replacement_search_candidates(segment):
                rects = page.search_for(candidate)
                if rects:
                    return rects[0]

        dense_chunks = self._split_dense_text_chunks(hint, chunk_size=6)
        for chunk in dense_chunks:
            rects = page.search_for(chunk)
            if rects:
                return rects[0]

        contextual_candidates = self._hint_context_candidates(occurrence_hint, original_text)
        for candidate in contextual_candidates:
            rects = page.search_for(candidate)
            if rects:
                return rects[0]
            for expanded in self._replacement_search_candidates(candidate):
                rects = page.search_for(expanded)
                if rects:
                    return rects[0]
        return None

    def _hint_context_candidates(self, occurrence_hint: str, original_text: str) -> list[str]:
        hint_compact = re.sub(r"\s+", "", (occurrence_hint or "").replace("\xa0", " ").strip())
        original_compact = re.sub(r"\s+", "", (original_text or "").replace("\xa0", " ").strip())
        if not hint_compact or not original_compact:
            return []
        index = hint_compact.find(original_compact)
        if index < 0:
            return []

        prefix = hint_compact[:index]
        suffix = hint_compact[index + len(original_compact) :]
        candidates: list[str] = []
        for segment in (
            prefix[-8:],
            prefix[-6:],
            prefix[-4:],
            suffix[:8],
            suffix[:6],
            suffix[:4],
        ):
            cleaned = segment.strip("，。；：:()（）[]【】")
            if len(cleaned) >= 1 and cleaned not in candidates:
                candidates.append(cleaned)
        return candidates

    def _draw_inferred_variable_overlays(
        self,
        page,
        draw: ImageDraw.ImageDraw,
        font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
        fields: list[str],
        zoom: float,
    ) -> None:
        page_width = page.rect.width * zoom
        page_top = page.rect.y0 * zoom
        page_right = page.rect.x1 * zoom
        fallback_y = page_top + 72
        fallback_x = max(page_width - 360, 36)

        for index, field in enumerate(fields):
            anchor = self._find_inferred_field_anchor(page, field)
            box_width = max(self._measure_text(font, field) + 42, 136)
            box_height = 38
            if anchor:
                left = min(anchor.x1 * zoom + 10, page_right - box_width - 28)
                top = anchor.y0 * zoom - 4
                right = left + box_width
                bottom = max(anchor.y1 * zoom + 4, top + box_height)
            else:
                left = fallback_x
                top = fallback_y + index * 48
                right = min(left + box_width, page_right - 28)
                bottom = top + box_height
            self._draw_placeholder_overlay(draw, font, field, left, top, right, bottom)

    def _find_inferred_field_anchor(self, page, field: str):
        for candidate in self._inferred_anchor_candidates(field):
            rects = page.search_for(candidate)
            if rects:
                return rects[0]
        return None

    def _inferred_anchor_candidates(self, field: str) -> list[str]:
        aliases = {
            "姓名": ["姓名", "员工", "同志", "先生", "女士"],
            "员工姓名": ["员工姓名", "姓名", "员工", "同志"],
            "身份证号": ["身份证号", "身份证号码", "身份证", "证件号"],
            "证件号码": ["证件号码", "证件号", "身份证"],
            "公司名称": ["公司名称", "公司", "单位"],
            "单位名称": ["单位名称", "单位", "公司"],
            "岗位": ["岗位", "职位", "职务"],
            "职位": ["职位", "岗位", "职务"],
            "入职日期": ["入职日期", "入职时间", "入职", "开始日期"],
            "离职日期": ["离职日期", "离职时间", "离职", "截止日期", "结束日期"],
            "开具日期": ["开具日期", "证明日期", "日期", "年月日"],
            "薪资金额": ["薪资金额", "工资", "薪资", "收入", "金额"],
            "证明用途": ["证明用途", "用途", "用于"],
            "收件单位": ["收件单位", "接收单位", "抬头", "收件"],
        }
        candidates = [field]
        candidates.extend(aliases.get(field, []))
        deduped: list[str] = []
        for candidate in candidates:
            if candidate and candidate not in deduped:
                deduped.append(candidate)
        return deduped

    def _xml_to_visible_text(self, raw_xml: str) -> str:
        text = re.sub(r"</w:p>", "\n", raw_xml)
        text = re.sub(r"<w:br[^>]*/>", "\n", text)
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return text

    def _xml_to_ai_text(self, raw_xml: str) -> str:
        try:
            root = ET.fromstring(raw_xml)
        except ET.ParseError:
            return self._xml_to_visible_text(raw_xml)

        body_tag = f"{{{WORD_XML_NAMESPACE}}}body"
        paragraph_tag = f"{{{WORD_XML_NAMESPACE}}}p"
        table_tag = f"{{{WORD_XML_NAMESPACE}}}tbl"
        body = root.find(body_tag)
        container = body if body is not None else root

        blocks: list[str] = []
        for child in list(container):
            if child.tag == paragraph_tag:
                paragraph_text = self._paragraph_to_ai_text(child)
                if paragraph_text:
                    blocks.append(paragraph_text)
            elif child.tag == table_tag:
                table_text = self._table_to_ai_text(child)
                if table_text:
                    blocks.append(table_text)

        return re.sub(r"\n{3,}", "\n\n", "\n\n".join(blocks)).strip()

    def _table_to_ai_text(self, table_element: ET.Element) -> str:
        row_tag = f"{{{WORD_XML_NAMESPACE}}}tr"
        cell_tag = f"{{{WORD_XML_NAMESPACE}}}tc"
        paragraph_tag = f"{{{WORD_XML_NAMESPACE}}}p"
        table_tag = f"{{{WORD_XML_NAMESPACE}}}tbl"
        rows: list[str] = []
        for row in table_element.findall(row_tag):
            cell_texts: list[str] = []
            for cell in row.findall(cell_tag):
                parts: list[str] = []
                for child in list(cell):
                    if child.tag == paragraph_tag:
                        paragraph_text = self._paragraph_to_ai_text(child)
                        if paragraph_text:
                            parts.append(paragraph_text)
                    elif child.tag == table_tag:
                        nested_text = self._table_to_ai_text(child)
                        if nested_text:
                            parts.append(nested_text)
                cell_value = "\n".join(part for part in parts if part).strip()
                if cell_value:
                    cell_texts.append(cell_value)
            if cell_texts:
                rows.append("\t".join(cell_texts))
        return "\n".join(rows).strip()

    def _paragraph_to_ai_text(self, paragraph_element: ET.Element) -> str:
        fragments: list[str] = []
        self._append_ai_inline_fragments(paragraph_element, fragments)
        text = "".join(fragments)
        text = html.unescape(text)
        text = text.replace("\xa0", " ").replace("\u3000", " ")
        text = text.replace("\r", "")
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def _append_ai_inline_fragments(self, element: ET.Element, fragments: list[str]) -> None:
        for child in list(element):
            local_name = child.tag.rsplit("}", 1)[-1]
            if local_name == "r":
                run_text = self._run_to_ai_text(child)
                if run_text:
                    fragments.append(run_text)
            elif local_name in {"hyperlink", "smartTag", "sdt", "sdtContent", "customXml", "fldSimple", "ins"}:
                self._append_ai_inline_fragments(child, fragments)
            elif local_name in {"br", "cr"}:
                fragments.append("\n")
            elif local_name == "tab":
                fragments.append(" ")

    def _run_to_ai_text(self, run_element: ET.Element) -> str:
        fragments: list[str] = []
        for child in list(run_element):
            local_name = child.tag.rsplit("}", 1)[-1]
            if local_name in {"rPr", "instrText"}:
                continue
            if local_name == "t":
                fragments.append(child.text or "")
            elif local_name == "tab":
                fragments.append(" ")
            elif local_name in {"br", "cr"}:
                fragments.append("\n")
            elif local_name == "noBreakHyphen":
                fragments.append("-")
            elif local_name in {"drawing", "object", "pict"}:
                continue

        text = "".join(fragments)
        if not text:
            return ""
        return text

    def _extract_placeholders_from_text(self, text: str) -> list[str]:
        placeholders: list[str] = []
        for matched in PLACEHOLDER_SCAN_PATTERN.findall(text):
            field = self._normalize_placeholder_field(matched)
            if field and field not in placeholders:
                placeholders.append(field)
        return placeholders

    def _normalize_placeholder_field(self, field: str) -> str:
        return re.sub(r"\s+", "", field.replace("\xa0", " ")).strip()

    def _build_placeholder_match_pattern(self, field: str) -> re.Pattern[str]:
        normalized = self._normalize_placeholder_field(field)
        if not normalized:
            return re.compile(r"$.")
        inner_pattern = "".join(re.escape(char) + r"[\s\u00A0]*" for char in normalized)
        return re.compile(r"\{\{[\s\u00A0]*" + inner_pattern + r"\}\}")

    def _render_fallback_preview_image(
        self,
        template_path: Path,
        output_path: Path,
        title: str,
        inferred_fields: list[str] | None = None,
    ) -> Path:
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

        if inferred_fields:
            current_y += 12
            draw.text((start_x, current_y), "AI 识别变量", font=badge_font, fill="#2F6B4F")
            current_y += 42
            current_x = start_x
            for field in inferred_fields:
                box_width = max(self._measure_text(body_font, field) + 42, 136)
                if current_x + box_width > start_x + body_width:
                    current_x = start_x
                    current_y += 58
                if current_y > max_body_y:
                    break
                self._draw_placeholder_overlay(draw, body_font, field, current_x, current_y, current_x + box_width, current_y + 42)
                current_x += box_width + 14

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

    def _split_field_for_rects(self, field: str, rects) -> list[str]:
        if not rects:
            return []
        if len(rects) == 1 or len(field) <= 1:
            return [field] * len(rects)

        weights = [max(rect.x1 - rect.x0, 1.0) for rect in rects]
        total_weight = sum(weights) or float(len(rects))
        remaining_chars = len(field)
        remaining_weight = total_weight
        parts: list[str] = []
        start = 0

        for index, weight in enumerate(weights):
            remaining_rects = len(weights) - index
            if remaining_rects == 1:
                count = remaining_chars
            else:
                count = max(1, round(remaining_chars * (weight / remaining_weight)))
                max_allowed = remaining_chars - (remaining_rects - 1)
                count = min(count, max_allowed)
            parts.append(field[start : start + count])
            start += count
            remaining_chars -= count
            remaining_weight -= weight

        if start < len(field):
            parts[-1] += field[start:]
        return parts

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

    def _compose_preview_page_image(self, page_image: Image.Image) -> Image.Image:
        page_width, page_height = page_image.size
        outer_padding = 28
        inner_padding = 18
        shadow_offset_x = 10
        shadow_offset_y = 14
        shadow_blur = 12
        card_radius = 20
        page_radius = 10

        card_width = page_width + inner_padding * 2
        card_height = page_height + inner_padding * 2
        canvas_width = card_width + outer_padding * 2 + shadow_offset_x + shadow_blur
        canvas_height = card_height + outer_padding * 2 + shadow_offset_y + shadow_blur

        canvas = Image.new("RGBA", (canvas_width, canvas_height), "#EFF3F8")
        shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow_layer)
        shadow_rect = (
            outer_padding + shadow_offset_x,
            outer_padding + shadow_offset_y,
            outer_padding + shadow_offset_x + card_width,
            outer_padding + shadow_offset_y + card_height,
        )
        shadow_draw.rounded_rectangle(
            shadow_rect,
            radius=card_radius,
            fill=(78, 96, 122, 58),
        )
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=shadow_blur))
        canvas.alpha_composite(shadow_layer)

        card_left = outer_padding
        card_top = outer_padding
        card_right = card_left + card_width
        card_bottom = card_top + card_height
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle(
            (card_left, card_top, card_right, card_bottom),
            radius=card_radius,
            fill="#FFFFFF",
            outline="#D7DEE8",
            width=2,
        )

        page_left = card_left + inner_padding
        page_top = card_top + inner_padding
        canvas.paste(page_image, (page_left, page_top))
        draw.rounded_rectangle(
            (page_left, page_top, page_left + page_width, page_top + page_height),
            radius=page_radius,
            outline="#E4E9F0",
            width=1,
        )

        return canvas.convert("RGB")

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
