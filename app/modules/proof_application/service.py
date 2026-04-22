import uuid
from datetime import datetime
from pathlib import Path

from app.core.config import settings
from app.core.exception import BizException
from app.core.json_utils import json_dumps, json_loads
from app.modules.ai.schemas import AIExtractionResult
from app.modules.ai.service import AIService
from app.modules.document.service import DocumentService
from app.modules.feishu.cards import FeishuCardFactory
from app.modules.proof_application.dto import ProofApplicationDetailVO, ProofApplicationLogVO, ProofApplicationVO
from app.modules.proof_application.entity import ProofApplication, ProofApplicationLog, ProofApplicationStatus
from app.modules.proof_application.repository import ProofApplicationRepository
from app.modules.proof_template.repository import ProofTemplateRepository
from app.modules.proof_type.repository import ProofTypeRepository


class ProofApplicationService:
    def __init__(self, repository: ProofApplicationRepository, proof_type_repository: ProofTypeRepository, template_repository: ProofTemplateRepository, ai_service: AIService, document_service: DocumentService):
        self.repository = repository
        self.proof_type_repository = proof_type_repository
        self.template_repository = template_repository
        self.ai_service = ai_service
        self.document_service = document_service

    def start_or_continue(self, applicant_user_id: str, message: str) -> dict:
        application = self.ensure_draft(applicant_user_id)

        intent = self.ai_service.detect_intent(message)
        extraction = self.ai_service.extract_fields(message)
        application = self._merge_extracted_data(application, extraction)

        if intent.intent == "QUERY_PROGRESS":
            return {"reply_type": "text", "content": f"当前申请单 {application.application_no} 状态为 {application.status}。"}

        if intent.intent == "CANCEL_TASK":
            cancelled = self.cancel(application.id)
            return {"reply_type": "text", "content": f"当前证明申请已取消，申请单号: {cancelled.application_no}"}

        proof_type = self._resolve_proof_type(extraction)
        if proof_type and not application.proof_type_id:
            application = self.set_proof_type(application.id, proof_type.id)

        if not application.proof_type_id:
            application.status = ProofApplicationStatus.WAITING_INFO_FILL.value
            application = self.repository.save(application)
            return {
                "reply_type": "card",
                "content": FeishuCardFactory.select_proof_type_card(application.id, self._enabled_proof_types()),
                "application_id": application.id,
            }

        templates = self.template_repository.list_by_proof_type(application.proof_type_id)
        if not templates:
            raise BizException("当前证明类型下没有可用模板，请先上传并启用模板", error_code="NO_ENABLED_TEMPLATE")
        if not application.template_id:
            application.status = ProofApplicationStatus.WAITING_TEMPLATE_SELECT.value
            application = self.repository.save(application)
            return {
                "reply_type": "card",
                "content": FeishuCardFactory.select_template_card(application.id, templates),
                "application_id": application.id,
            }

        application = self._prepare_missing_fields(application)
        return self._build_next_step_reply(application)

    def ensure_draft(self, applicant_user_id: str) -> ProofApplication:
        application = self.repository.get_active_by_user(applicant_user_id)
        if application:
            return self._prepare_missing_fields(application) if application.template_id else application
        application = ProofApplication(
            application_no=self._generate_application_no(),
            applicant_user_id=applicant_user_id,
            status=ProofApplicationStatus.INIT.value,
            collected_data="{}",
            missing_fields="[]",
        )
        application = self.repository.save(application)
        self._log(application.id, "INIT", "创建新的证明申请单")
        return application

    def cancel(self, application_id: int) -> ProofApplicationVO:
        application = self._get_application(application_id)
        application.status = ProofApplicationStatus.CANCELLED.value
        application = self.repository.save(application)
        self._log(application.id, "CANCEL", "用户取消申请")
        return ProofApplicationVO.model_validate(application)

    def set_proof_type(self, application_id: int, proof_type_id: int) -> ProofApplication:
        application = self._get_application(application_id)
        proof_type = self.proof_type_repository.get_by_id(proof_type_id)
        if not proof_type:
            raise BizException("证明类型不存在", 404, "PROOF_TYPE_NOT_FOUND")
        application.proof_type_id = proof_type_id
        application.template_id = None
        application.status = ProofApplicationStatus.WAITING_TEMPLATE_SELECT.value
        application = self.repository.save(application)
        self._log(application.id, "SELECT_PROOF_TYPE", f"用户选择证明类型: {proof_type.name}")
        return application

    def select_proof_type(self, application_id: int, proof_type_id: int) -> dict:
        application = self.set_proof_type(application_id, proof_type_id)
        templates = self.template_repository.list_by_proof_type(proof_type_id)
        if not templates:
            raise BizException("当前证明类型下没有可用模板", error_code="NO_ENABLED_TEMPLATE")
        return {"reply_type": "card", "content": FeishuCardFactory.select_template_card(application.id, templates), "application_id": application.id}

    def set_template(self, application_id: int, template_id: int) -> ProofApplication:
        application = self._get_application(application_id)
        template = self.template_repository.get_by_id(template_id)
        if not template:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")
        application.template_id = template_id
        application = self.repository.save(application)
        self._log(application.id, "SELECT_TEMPLATE", f"用户选择模板: {template.name}")
        application = self._prepare_missing_fields(application)
        return application

    def select_template(self, application_id: int, template_id: int) -> dict:
        application = self.set_template(application_id, template_id)
        return self._build_next_step_reply(application)

    def apply_message_fill(self, application_id: int, message: str) -> ProofApplication:
        application = self._get_application(application_id)
        extraction = self.ai_service.extract_fields(message)
        selection = None
        if not application.proof_type_id or not application.template_id:
            selection = self.ai_service.select_proof_type_and_template(message, self._build_proof_catalog())

        if not application.proof_type_id:
            proof_type = self._resolve_selected_proof_type(selection) or self._resolve_proof_type(extraction)
            if proof_type:
                application = self.set_proof_type(application.id, proof_type.id)

        if application.proof_type_id and not application.template_id:
            template = self._resolve_selected_template(application.proof_type_id, selection)
            if template:
                application = self.set_template(application.id, template.id)

        if not application.template_id:
            application = self._merge_extracted_data(application, extraction)
            return application

        template_fields = self.template_repository.get_fields(application.template_id)
        template = self.template_repository.get_by_id(application.template_id)
        current = json_loads(application.collected_data, {})
        template_context = {
            "template_name": template.name if template else "",
            "template_file_name": Path(template.original_file_path).name if template else "",
            "template_text": self.document_service.ai_template_text(Path(template.original_file_path), max_length=2000) if template else "",
        }
        ai_result = self.ai_service.extract_template_fields(message, template_fields, current, template_context=template_context)
        current.update({field: value for field, value in ai_result.fields.items() if field in template_fields and value not in (None, "")})
        application.collected_data = json_dumps(current)
        application = self.repository.save(application)
        self._log(application.id, "AI_FILL", json_dumps({"message": message, "fields": ai_result.fields}, default=str))
        application = self._prepare_missing_fields(application)
        return application

    def fill_fields(self, application_id: int, fields: dict) -> dict:
        application = self.update_fields(application_id, fields)
        return self._build_next_step_reply(application)

    def update_fields(self, application_id: int, fields: dict, document_name: str | None = None) -> ProofApplication:
        application = self._get_application(application_id)
        current = json_loads(application.collected_data, {})
        for key, value in fields.items():
            if key in {"document_name", "_meta"}:
                continue
            if value not in (None, ""):
                current[key] = value
        application.collected_data = json_dumps(current)
        if document_name is not None:
            normalized_name = document_name.strip()
            application.document_name = normalized_name or application.document_name
        application = self.repository.save(application)
        self._log(application.id, "FILL_FIELDS", json_dumps({"fields": fields, "document_name": document_name}, default=str))
        application = self._prepare_missing_fields(application)
        return application

    def ensure_document_name(self, application_id: int) -> ProofApplication:
        return self._prepare_missing_fields(self._get_application(application_id))

    def confirm_generate(self, application_id: int, document_name: str | None = None) -> ProofApplicationVO:
        application = self._get_application(application_id)
        if document_name is not None and document_name.strip():
            application.document_name = document_name.strip()
            application = self.repository.save(application)
        missing = json_loads(application.missing_fields, [])
        if missing:
            raise BizException(f"字段未补齐，仍缺少: {', '.join(missing)}", error_code="APPLICATION_FIELDS_MISSING")
        template = self.template_repository.get_by_id(application.template_id)
        if not template:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")

        if document_name is None or not document_name.strip():
            current = json_loads(application.collected_data, {})
            application.document_name = self._build_default_document_name(template.name, current)
            application = self.repository.save(application)

        application.status = ProofApplicationStatus.GENERATING.value
        application = self.repository.save(application)
        self._log(application.id, "GENERATING", "开始生成证明文件")
        data = self._finalize_document_data(application)
        try:
            result = self.document_service.generate_from_template(
                Path(template.original_file_path),
                application.application_no,
                data,
                output_name=application.document_name,
            )
            application.generated_word_path = str(result["word_path"])
            application.generated_pdf_path = str(result["pdf_path"]) if result.get("pdf_path") else None
            application.generated_zip_path = str(result["zip_path"])
            application.status = ProofApplicationStatus.COMPLETED.value
            application = self.repository.save(application)
            self._log(application.id, "COMPLETED", json_dumps(result, default=str))
            return ProofApplicationVO.model_validate(application)
        except Exception as exc:
            application.status = ProofApplicationStatus.FAILED.value
            application = self.repository.save(application)
            self._log(application.id, "FAILED", str(exc))
            raise

    def get(self, application_id: int) -> ProofApplicationDetailVO:
        application = self._get_application(application_id)
        logs = [ProofApplicationLogVO.model_validate(item) for item in self.repository.list_logs(application_id)]
        return ProofApplicationDetailVO.model_validate(application).model_copy(update={"logs": logs})

    def list_by_user(self, applicant_user_id: str, status: str | None = None) -> list[ProofApplicationVO]:
        return [ProofApplicationVO.model_validate(item) for item in self.repository.list_by_user(applicant_user_id, status)]

    def _build_next_step_reply(self, application: ProofApplication) -> dict:
        missing = json_loads(application.missing_fields, [])
        template = self.template_repository.get_by_id(application.template_id) if application.template_id else None
        proof_type = self.proof_type_repository.get_by_id(application.proof_type_id) if application.proof_type_id else None
        if missing:
            application.status = ProofApplicationStatus.WAITING_INFO_FILL.value
            application = self.repository.save(application)
            ask_text = self.ai_service.build_follow_up_question(missing, json_loads(application.collected_data, {}))
            return {
                "reply_type": "card",
                "content": FeishuCardFactory.fill_missing_fields_card(application.id, missing, json_loads(application.collected_data, {}), ask_text),
                "application_id": application.id,
            }

        application.status = ProofApplicationStatus.WAITING_CONFIRM.value
        application = self.repository.save(application)
        return {
            "reply_type": "card",
            "content": FeishuCardFactory.confirm_generate_card(
                application.id,
                proof_type.name if proof_type else "",
                template.name if template else "",
                json_loads(application.collected_data, {}),
            ),
            "application_id": application.id,
        }

    def _prepare_missing_fields(self, application: ProofApplication) -> ProofApplication:
        current = json_loads(application.collected_data, {})
        profile = self.repository.get_employee_profile(application.applicant_user_id)
        if profile:
            current.setdefault("employee_name", profile.employee_name)
            current.setdefault("company_name", profile.company_name or settings.default_company_name)
            current.setdefault("entry_date", profile.entry_date)
            current.setdefault("leave_date", profile.leave_date)
            current.setdefault("position", profile.position)
            current.setdefault("salary_amount", profile.salary_amount)
        current.setdefault("issue_date", datetime.now().strftime(settings.default_issue_date_format))
        current.setdefault("language", settings.default_language)
        if application.target_employee_name:
            current.setdefault("employee_name", application.target_employee_name)
        missing: list[str] = []
        if application.template_id:
            template_fields = self.template_repository.get_fields(application.template_id)
            missing = [field for field in template_fields if not current.get(field)]
        application.collected_data = json_dumps(current)
        application.missing_fields = json_dumps(missing)
        return self.repository.save(application)

    def _merge_extracted_data(self, application: ProofApplication, extraction: AIExtractionResult) -> ProofApplication:
        current = json_loads(application.collected_data, {})
        payload = extraction.fields.copy()
        if extraction.target_employee_name:
            application.target_employee_name = extraction.target_employee_name
            payload["employee_name"] = extraction.target_employee_name
        current.update({k: v for k, v in payload.items() if v})
        application.collected_data = json_dumps(current)
        return self.repository.save(application)

    def _resolve_proof_type(self, extraction: AIExtractionResult):
        if extraction.proof_type_name:
            return self.proof_type_repository.get_by_name(extraction.proof_type_name)
        return None

    def _build_proof_catalog(self) -> list[dict]:
        catalog: list[dict] = []
        for proof_type in self.proof_type_repository.list_enabled():
            templates = self.template_repository.list_by_proof_type(proof_type.id)
            catalog.append(
                {
                    "proof_type_name": proof_type.name,
                    "templates": [
                        {
                            "name": template.name,
                            "fields": self.template_repository.get_fields(template.id),
                        }
                        for template in templates
                    ],
                }
            )
        return catalog

    def _resolve_selected_proof_type(self, selection) -> object | None:
        if not selection or not selection.proof_type_name:
            return None
        return self.proof_type_repository.get_by_name(selection.proof_type_name)

    def _resolve_selected_template(self, proof_type_id: int, selection) -> object | None:
        if not selection or not selection.template_name:
            return None
        template = self.template_repository.get_by_name_and_type(selection.template_name, proof_type_id)
        if template and template.status == "ENABLED":
            return template
        return None

    def _enabled_proof_types(self) -> list[dict]:
        return [{"id": item.id, "name": item.name, "code": item.code} for item in self.proof_type_repository.list_enabled()]

    def _get_application(self, application_id: int) -> ProofApplication:
        application = self.repository.get_by_id(application_id)
        if not application:
            raise BizException("申请单不存在", 404, "APPLICATION_NOT_FOUND")
        return application

    def _finalize_document_data(self, application: ProofApplication) -> dict:
        return json_loads(application.collected_data, {})

    @staticmethod
    def _build_default_document_name(template_name: str | None, data: dict) -> str:
        normalized_template_name = (template_name or "").strip()
        employee_name = ""
        for key in ("姓名", "employee_name", "target_employee_name", "员工姓名"):
            value = data.get(key)
            if value not in (None, ""):
                employee_name = str(value).strip()
                if employee_name:
                    break
        if normalized_template_name and employee_name:
            return f"{normalized_template_name}-{employee_name}"
        return normalized_template_name or employee_name or "证明文件"

    def _log(self, application_id: int, action: str, detail: str) -> None:
        self.repository.save_log(ProofApplicationLog(application_id=application_id, action=action, detail=detail))

    @staticmethod
    def _generate_application_no() -> str:
        return uuid.uuid4().hex[:8].upper()
