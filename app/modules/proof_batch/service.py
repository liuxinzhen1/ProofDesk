import json
import re
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.exception import BizException
from app.core.json_utils import json_dumps, json_loads
from app.modules.ai.service import AIService
from app.modules.document.service import DocumentService
from app.modules.proof_application.entity import ProofApplication, ProofApplicationLog, ProofApplicationStatus
from app.modules.proof_application.repository import ProofApplicationRepository
from app.modules.proof_batch.dto import BatchDetailVO, BatchItemVO, BatchRecordInput, BatchVO
from app.modules.proof_batch.entity import ProofBatch, ProofBatchItem, ProofBatchItemStatus, ProofBatchStatus
from app.modules.proof_batch.excel import read_xlsx, write_xlsx
from app.modules.proof_batch.repository import ProofBatchRepository
from app.modules.proof_template.repository import ProofTemplateRepository
from app.modules.proof_type.repository import ProofTypeRepository


class ProofBatchService:
    SYSTEM_COLUMNS = []
    GENERATION_MAX_WORKERS = 2

    def __init__(
        self,
        db: Session,
        repository: ProofBatchRepository,
        application_repository: ProofApplicationRepository,
        proof_type_repository: ProofTypeRepository,
        template_repository: ProofTemplateRepository,
        ai_service: AIService,
        document_service: DocumentService,
    ):
        self.db = db
        self.repository = repository
        self.application_repository = application_repository
        self.proof_type_repository = proof_type_repository
        self.template_repository = template_repository
        self.ai_service = ai_service
        self.document_service = document_service

    def create_draft(self, applicant_user_id: str) -> ProofBatch:
        batch = ProofBatch(
            batch_no=self._generate_batch_no(),
            applicant_user_id=applicant_user_id,
            status=ProofBatchStatus.DRAFT.value,
        )
        return self.repository.save_batch(batch)

    def set_proof_type(self, batch_id: int, proof_type_id: int) -> ProofBatch:
        batch = self._get_batch(batch_id)
        proof_type = self.proof_type_repository.get_by_id(proof_type_id)
        if not proof_type:
            raise BizException("证明类型不存在", 404, "PROOF_TYPE_NOT_FOUND")
        batch.proof_type_id = proof_type_id
        batch.template_id = None
        batch.status = ProofBatchStatus.DRAFT.value
        batch.total_count = 0
        batch.success_count = 0
        batch.failed_count = 0
        batch = self.repository.save_batch(batch)
        self.repository.replace_items(batch.id, [])
        return batch

    def set_template(self, batch_id: int, template_id: int) -> ProofBatch:
        batch = self._get_batch(batch_id)
        template = self.template_repository.get_by_id(template_id)
        if not template:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")
        if batch.proof_type_id and template.proof_type_id != batch.proof_type_id:
            raise BizException("模板不属于当前证明类型", error_code="BATCH_TEMPLATE_TYPE_MISMATCH")
        batch.proof_type_id = template.proof_type_id
        batch.template_id = template.id
        batch.status = ProofBatchStatus.DRAFT.value
        return self.repository.save_batch(batch)

    def parse_text(self, batch_id: int, text: str, source_type: str = "text") -> ProofBatch:
        batch = self._get_batch(batch_id)
        self._ensure_template_selected(batch)
        template_fields = self.template_repository.get_fields(batch.template_id)
        records = self._extract_records(text, template_fields)
        batch.source_type = source_type
        if source_type == "image":
            batch.ocr_text = text
        else:
            batch.source_text = text
        return self.replace_records(batch.id, records)

    def replace_records(self, batch_id: int, records: list[BatchRecordInput]) -> ProofBatch:
        batch = self._get_batch(batch_id)
        self._ensure_template_selected(batch)
        template_fields = self.template_repository.get_fields(batch.template_id)
        items = []
        used_document_names: set[str] = set()
        for index, record in enumerate(records, start=1):
            row_no = record.row_no or index
            data = {field: str(record.data.get(field) or "").strip() for field in template_fields}
            data.update({key: value for key, value in record.data.items() if key in template_fields and value not in (None, "")})
            data = self._apply_defaults(batch.applicant_user_id, data)
            missing = [field for field in template_fields if not data.get(field)]
            document_name = self._unique_document_name(
                self._build_document_name(batch, data, row_no).strip(),
                row_no,
                used_document_names,
            )
            status = ProofBatchItemStatus.MISSING.value if missing else ProofBatchItemStatus.READY.value
            items.append(
                ProofBatchItem(
                    batch_id=batch.id,
                    row_no=row_no,
                    row_key=record.row_key or uuid.uuid4().hex[:12],
                    document_name=document_name,
                    status=status,
                    data_json=json_dumps(data),
                    missing_fields_json=json_dumps(missing),
                    error_message=", ".join(missing) if missing else None,
                )
            )
        self.repository.replace_items(batch.id, items)
        return self._refresh_counts(batch)

    def export_excel(self, batch_id: int, failed_only: bool = False) -> Path:
        batch = self._get_batch(batch_id)
        self._ensure_template_selected(batch)
        template_fields = self.template_repository.get_fields(batch.template_id)
        headers = self.SYSTEM_COLUMNS + template_fields
        rows = []
        for item in self.repository.list_items(batch.id):
            if failed_only and item.status != ProofBatchItemStatus.FAILED.value:
                continue
            data = json_loads(item.data_json, {})
            rows.append(
                {
                    "document_name": item.document_name or "",
                    **{field: data.get(field, "") for field in template_fields},
                }
            )
        filename = f"{batch.batch_no}_failed.xlsx" if failed_only else self._build_result_excel_filename(batch)
        path = settings.export_storage_path / "batches" / batch.batch_no / filename
        write_xlsx(path, headers, rows)
        if failed_only:
            batch.failed_excel_path = str(path)
        else:
            batch.result_excel_path = str(path)
        self.repository.save_batch(batch)
        return path

    def import_excel(self, batch_id: int, excel_path: Path) -> ProofBatch:
        rows = read_xlsx(excel_path)
        batch = self._get_batch(batch_id)
        self._ensure_template_selected(batch)
        template_fields = self.template_repository.get_fields(batch.template_id)
        records: list[BatchRecordInput] = []
        for index, row in enumerate(rows, start=1):
            data = {field: row.get(field, "") for field in template_fields}
            records.append(
                BatchRecordInput(
                    row_no=index,
                    row_key=uuid.uuid4().hex[:12],
                    document_name=row.get("document_name") or None,
                    data=data,
                )
            )
        batch.source_type = "excel"
        self.repository.save_batch(batch)
        return self.replace_records(batch.id, records)

    def confirm_generate(self, batch_id: int) -> ProofBatch:
        batch = self._get_batch(batch_id)
        self._ensure_template_selected(batch)
        items = self.repository.list_items(batch.id)
        if not items:
            raise BizException("还没有识别到可生成的数据", error_code="BATCH_EMPTY")
        blocked = [item for item in items if json_loads(item.missing_fields_json, [])]
        if blocked:
            raise BizException(f"还有 {len(blocked)} 条记录缺少必要字段，请先下载 Excel 修正后再提交", error_code="BATCH_FIELDS_MISSING")
        batch.status = ProofBatchStatus.GENERATING.value
        batch.success_count = 0
        batch.failed_count = 0
        return self.repository.save_batch(batch)

    def run_generation(self, batch_id: int) -> ProofBatch:
        batch = self._get_batch(batch_id)
        template = self.template_repository.get_by_id(batch.template_id)
        if not template:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")
        target_items = [
            item
            for item in self.repository.list_items(batch.id)
            if item.status in {ProofBatchItemStatus.READY.value, ProofBatchItemStatus.FAILED.value}
        ]
        if target_items:
            with ThreadPoolExecutor(max_workers=self.GENERATION_MAX_WORKERS) as executor:
                futures = [
                    executor.submit(_generate_batch_item_worker, batch.id, item.id, template.original_file_path)
                    for item in target_items
                ]
                for future in as_completed(futures):
                    future.result()
                    self.db.expire_all()
                    batch = self._refresh_counts(self._get_batch(batch.id))
        self.db.expire_all()
        batch = self._refresh_counts(batch)
        batch.result_zip_path = str(self._build_result_zip(batch))
        self.export_excel(batch.id, failed_only=False)
        if batch.failed_count:
            self.export_excel(batch.id, failed_only=True)
        batch.status = ProofBatchStatus.PARTIAL_FAILED.value if batch.failed_count else ProofBatchStatus.COMPLETED.value
        return self.repository.save_batch(batch)

    def get(self, batch_id: int) -> BatchDetailVO:
        batch = self._get_batch(batch_id)
        items = [BatchItemVO.model_validate(item) for item in self.repository.list_items(batch.id)]
        return BatchDetailVO.model_validate(batch).model_copy(update={"items": items})

    def list_by_user(self, applicant_user_id: str) -> list[BatchVO]:
        return [BatchVO.model_validate(item) for item in self.repository.list_by_user(applicant_user_id)]

    def _generate_item(self, batch: ProofBatch, item: ProofBatchItem, template_path: Path) -> None:
        item.status = ProofBatchItemStatus.GENERATING.value
        item.error_message = None
        item = self.repository.save_item(item)
        application = self._create_application(batch, item)
        try:
            data = json_loads(item.data_json, {})
            result = self.document_service.generate_from_template(
                template_path,
                application.application_no,
                data,
                output_name=item.document_name,
            )
            application.generated_word_path = str(result["word_path"])
            application.generated_pdf_path = str(result["pdf_path"]) if result.get("pdf_path") else None
            application.generated_zip_path = str(result["zip_path"])
            application.status = ProofApplicationStatus.COMPLETED.value
            application = self.application_repository.save(application)
            self._log_application(application.id, "COMPLETED", json_dumps(result, default=str))
            item.application_id = application.id
            item.generated_word_path = application.generated_word_path
            item.generated_pdf_path = application.generated_pdf_path
            item.generated_zip_path = application.generated_zip_path
            item.status = ProofBatchItemStatus.COMPLETED.value
        except Exception as exc:
            application.status = ProofApplicationStatus.FAILED.value
            self.application_repository.save(application)
            self._log_application(application.id, "FAILED", str(exc))
            item.application_id = application.id
            item.status = ProofBatchItemStatus.FAILED.value
            item.error_message = str(exc)
        self.repository.save_item(item)

    def _create_application(self, batch: ProofBatch, item: ProofBatchItem) -> ProofApplication:
        application = ProofApplication(
            application_no=self._generate_application_no(),
            applicant_user_id=batch.applicant_user_id,
            proof_type_id=batch.proof_type_id,
            template_id=batch.template_id,
            status=ProofApplicationStatus.GENERATING.value,
            collected_data=item.data_json,
            missing_fields=item.missing_fields_json,
            document_name=item.document_name,
        )
        application = self.application_repository.save(application)
        self._log_application(application.id, "BATCH_GENERATING", f"batch={batch.batch_no}, row={item.row_no}")
        return application

    def _build_result_zip(self, batch: ProofBatch) -> Path:
        zip_path = settings.export_storage_path / "batches" / batch.batch_no / self._build_result_zip_filename(batch)
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "w", ZIP_DEFLATED) as zf:
            for item in self.repository.list_items(batch.id):
                if item.status != ProofBatchItemStatus.COMPLETED.value:
                    continue
                for source in [item.generated_word_path, item.generated_pdf_path]:
                    if source and Path(source).exists():
                        zf.write(source, f"成功文件/{Path(source).name}")
        return zip_path

    def _build_result_excel_filename(self, batch: ProofBatch) -> str:
        template = self.template_repository.get_by_id(batch.template_id)
        safe_template_name = self._safe_template_filename_part(template.name if template else "模板")
        return f"批量识别结果_{safe_template_name}_{batch.batch_no}.xlsx"

    def _build_result_zip_filename(self, batch: ProofBatch) -> str:
        template = self.template_repository.get_by_id(batch.template_id)
        safe_template_name = self._safe_template_filename_part(template.name if template else "模板")
        return f"批量生成结果_{safe_template_name}_{batch.batch_no}.zip"

    @staticmethod
    def _safe_template_filename_part(template_name: str) -> str:
        safe_template_name = re.sub(r'[\\/:*?"<>|]+', "_", template_name).strip() or "模板"
        return safe_template_name[:30]

    def _refresh_counts(self, batch: ProofBatch) -> ProofBatch:
        items = self.repository.list_items(batch.id)
        batch.total_count = len(items)
        batch.success_count = sum(1 for item in items if item.status == ProofBatchItemStatus.COMPLETED.value)
        batch.failed_count = sum(1 for item in items if item.status == ProofBatchItemStatus.FAILED.value)
        if batch.status not in {ProofBatchStatus.GENERATING.value, ProofBatchStatus.COMPLETED.value, ProofBatchStatus.PARTIAL_FAILED.value}:
            missing_count = sum(1 for item in items if item.status == ProofBatchItemStatus.MISSING.value)
            batch.status = ProofBatchStatus.DRAFT.value if missing_count else ProofBatchStatus.READY.value
        return self.repository.save_batch(batch)

    def _extract_records(self, text: str, template_fields: list[str]) -> list[BatchRecordInput]:
        ai_records = self._extract_records_with_ai(text, template_fields)
        if ai_records:
            return ai_records
        records: list[BatchRecordInput] = []
        for index, line in enumerate([item.strip() for item in (text or "").splitlines() if item.strip()], start=1):
            data: dict[str, str] = {}
            for field in template_fields:
                match = re.search(re.escape(field) + r"[:：\s]*([^,，\s]+)", line)
                if match:
                    data[field] = match.group(1).strip()
            if not any(data.values()):
                name = self._guess_name(line)
                if name:
                    for candidate in ["濮撳悕", "鍛樺伐濮撳悕", "employee_name", "target_employee_name", "name"]:
                        if candidate in template_fields:
                            data[candidate] = name
                            break
            if data:
                records.append(BatchRecordInput(row_no=index, data=data))
        if not records and text.strip():
            records.append(BatchRecordInput(row_no=1, data={field: "" for field in template_fields}))
        return records

    def _extract_records_with_ai(self, text: str, template_fields: list[str]) -> list[BatchRecordInput]:
        if not settings.deepseek_api_key or settings.deepseek_api_key.startswith("your-"):
            return []
        ordered_fields = [str(field) for field in template_fields]
        prompt = (
            "你是证明文件批量识别助手，负责把用户提供的截图 OCR 文本或自然语言转换成同一模板下的多条证明数据。"
            "只返回 JSON，不要解释，格式必须为 {\"records\":[{\"document_name\":null,\"fields\":{}}]}。"
            "fields 必须包含模板字段列表中的全部字段；有值填字符串，无法确定填空字符串。"
            "fields 只能使用模板字段列表中的字段名，不要新增、翻译、改写字段名。"
            "每个自然人/员工/证明对象是一条 records。出现多个姓名、多个身份证号、多个并列日期时，要按顺序拆成多条记录。"
            "对 OCR 结果要特别小心：字段名可能单独成行，字段值可能在后续多行；同一字段连续出现多个值时，通常分别对应多条记录。"
            "如果公司名称与姓名粘连，例如公司名后跟短中文名，应拆成多条记录，公司名分别填入，公司名后的短中文名作为姓名。"
            "身份证号是 18 位数字或末位 X；如果多个身份证号粘连，应按 18 位长度拆开并按顺序分配。"
            "日期字段优先保持原文格式；同一日期列有多条值时，按记录顺序分配。"
            "不要根据身份证 OCR 常见字段编造性别、民族、住址、签发机关等字段。"
            "document_name 可以返回 null；不要为了文件名影响 fields。"
            f"模板字段列表: {ordered_fields}\n"
            f"用户内容: {text}"
        )
        result = self.ai_service._call_json(prompt)
        records = []
        if not isinstance(result, dict):
            return records
        for index, item in enumerate(result.get("records") or [], start=1):
            fields = item.get("fields") or {}
            if not isinstance(fields, dict):
                continue
            data = {field: fields.get(field, "") for field in ordered_fields}
            records.append(BatchRecordInput(row_no=index, document_name=item.get("document_name"), data=data))
        return records

    def _apply_defaults(self, applicant_user_id: str, data: dict) -> dict:
        profile = self.application_repository.get_employee_profile(applicant_user_id)
        if profile:
            data.setdefault("employee_name", profile.employee_name)
            data.setdefault("company_name", profile.company_name or settings.default_company_name)
            data.setdefault("entry_date", profile.entry_date)
            data.setdefault("leave_date", profile.leave_date)
            data.setdefault("position", profile.position)
            data.setdefault("salary_amount", profile.salary_amount)
        data.setdefault("issue_date", datetime.now().strftime(settings.default_issue_date_format))
        data.setdefault("language", settings.default_language)
        return data

    def _build_document_name(self, batch: ProofBatch, data: dict, row_no: int) -> str:
        template = self.template_repository.get_by_id(batch.template_id)
        template_name = template.name if template else "证明文件"
        employee_name = ""
        for key in ("姓名", "员工姓名", "人员姓名", "申请人姓名", "employee_name", "target_employee_name", "name"):
            if data.get(key):
                employee_name = str(data[key]).strip()
                break
        return "-".join(part for part in [template_name, employee_name or f"{row_no:03d}"] if part)

    def _unique_document_name(self, document_name: str, row_no: int, used_names: set[str]) -> str:
        candidate = document_name or f"证明文件-{row_no:03d}"
        key = self._document_name_key(candidate)
        if key not in used_names:
            used_names.add(key)
            return candidate
        candidate = f"{candidate}-{row_no:03d}"
        key = self._document_name_key(candidate)
        while key in used_names:
            candidate = f"{document_name or '证明文件'}-{uuid.uuid4().hex[:4]}"
            key = self._document_name_key(candidate)
        used_names.add(key)
        return candidate

    @staticmethod
    def _document_name_key(document_name: str) -> str:
        normalized = (document_name or "").strip()
        normalized = re.sub(r"[\\\\/:*?\"<>|]+", "-", normalized)
        normalized = re.sub(r"\s+", "-", normalized)
        return normalized.strip(".-").lower()

    def _guess_name(self, text: str) -> str | None:
        match = re.search(r"(?:给|为)([\u4e00-\u9fa5]{2,4})(?:开|办理|生成|出具)", text)
        if match:
            return match.group(1)
        return None

    def _ensure_template_selected(self, batch: ProofBatch) -> None:
        if not batch.template_id:
            raise BizException("请先选择模板", error_code="BATCH_TEMPLATE_REQUIRED")

    def _get_batch(self, batch_id: int) -> ProofBatch:
        batch = self.repository.get_batch(batch_id)
        if not batch:
            raise BizException("批量任务不存在", 404, "BATCH_NOT_FOUND")
        return batch

    def _log_application(self, application_id: int, action: str, detail: str) -> None:
        self.application_repository.save_log(ProofApplicationLog(application_id=application_id, action=action, detail=detail))

    @staticmethod
    def _generate_batch_no() -> str:
        return f"BAT{uuid.uuid4().hex[:8].upper()}"

    @staticmethod
    def _generate_application_no() -> str:
        return uuid.uuid4().hex[:8].upper()


def _generate_batch_item_worker(batch_id: int, item_id: int, template_path: str) -> None:
    db = SessionLocal()
    try:
        proof_type_repository = ProofTypeRepository(db)
        template_repository = ProofTemplateRepository(db)
        service = ProofBatchService(
            db,
            ProofBatchRepository(db),
            ProofApplicationRepository(db),
            proof_type_repository,
            template_repository,
            AIService(),
            DocumentService(),
        )
        batch = service._get_batch(batch_id)
        item = service.repository.get_item(item_id)
        if not item or item.status not in {ProofBatchItemStatus.READY.value, ProofBatchItemStatus.FAILED.value}:
            return
        service._generate_item(batch, item, Path(template_path))
    finally:
        db.close()
