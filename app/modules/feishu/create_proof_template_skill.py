import re
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exception import BizException
from app.modules.ai.service import AIService
from app.modules.document.service import DocumentService
from app.modules.feishu.cards import FeishuCardFactory
from app.modules.feishu.client import FeishuClient
from app.modules.feishu.session.entity import FeishuSession
from app.modules.feishu.session.repository import FeishuSessionRepository
from app.modules.proof_template.dto import ProofTemplateCreateDTO
from app.modules.proof_template.service import ProofTemplateService
from app.modules.proof_type.repository import ProofTypeRepository


class CreateProofTemplateSkill:
    SKILL_NAME = "create-proof-template"
    WAITING_PROOF_TYPE = "WAITING_PROOF_TYPE"
    WAITING_FILE_UPLOAD = "WAITING_FILE_UPLOAD"
    WAITING_CONFIRM = "WAITING_CONFIRM"
    EXIT_KEYWORDS = {"退出", "结束"}

    def __init__(
        self,
        db: Session,
        proof_type_repository: ProofTypeRepository,
        proof_template_service: ProofTemplateService,
        document_service: DocumentService,
        ai_service: AIService,
    ):
        self.proof_type_repository = proof_type_repository
        self.proof_template_service = proof_template_service
        self.document_service = document_service
        self.ai_service = ai_service
        self.session_repository = FeishuSessionRepository(db)
        self.feishu_client = FeishuClient()

    def handle_existing_session(self, open_id: str, chat_id: str, message: str) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME:
            return None

        if (message or "").strip() in self.EXIT_KEYWORDS:
            self.session_repository.finish(session)
            return {"reply_type": "text", "content": "已退出创建证明模板流程。"}

        if session.status == self.WAITING_FILE_UPLOAD:
            return {"reply_type": "text", "content": "请上传 .docx 模板文件。"}

        if session.status == self.WAITING_CONFIRM:
            return {"reply_type": "text", "content": "请在上一张确认卡片上点击确认保存或取消。"}

        return None

    def start_from_message(self, open_id: str, chat_id: str) -> dict:
        proof_types = self._enabled_proof_types()
        if not proof_types:
            return {"reply_type": "text", "content": "当前没有可用证明类型，请先创建并启用证明类型。"}

        self.session_repository.clear_active(open_id, chat_id)
        session = FeishuSession(
            open_id=open_id,
            chat_id=chat_id,
            skill_name=self.SKILL_NAME,
            status=self.WAITING_PROOF_TYPE,
            context_json=self.session_repository.dump_context({}),
        )
        session = self.session_repository.save(session)
        return {
            "reply_type": "card",
            "content": FeishuCardFactory.select_proof_type_for_template_card(session.id, proof_types),
        }

    def start_from_capability_click(self, open_id: str, chat_id: str) -> dict:
        return self.start_from_message(open_id, chat_id)

    def choose_proof_type(self, session_id: int, proof_type_id: int) -> tuple[dict, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return ({"reply_type": "text", "content": "当前会话已失效，请重新发起创建模板。"}, "warning")

        proof_type = self.proof_type_repository.get_by_id(proof_type_id)
        if not proof_type:
            return ({"reply_type": "text", "content": "所选证明类型不存在，请重新选择。"}, "error")

        context = self.session_repository.load_context(session)
        context["proof_type_id"] = proof_type.id
        context["proof_type_name"] = proof_type.name
        session.status = self.WAITING_FILE_UPLOAD
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)

        return (
            {"reply_type": "text", "content": f"已选择【{proof_type.name}】。请上传 .docx Word 模板。"},
            "success",
        )

    def handle_file_upload(self, open_id: str, chat_id: str, file_key: str, file_name: str, message_id: str | None = None) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status != self.WAITING_FILE_UPLOAD:
            return None

        if not file_name:
            detail = self.feishu_client.get_file_detail(file_key, message_id=message_id)
            file_name = detail.get("file_name", "")

        if Path(file_name).suffix.lower() != ".docx":
            return {"reply_type": "text", "content": "仅支持上传 .docx 文件，请重新上传。"}

        context = self.session_repository.load_context(session)
        proof_type_id = context.get("proof_type_id")
        proof_type_name = context.get("proof_type_name", "")
        if not proof_type_id:
            return {"reply_type": "text", "content": "会话上下文缺少证明类型，请重新发起创建模板。"}

        incoming_dir = settings.template_storage_path / "_incoming"
        incoming_dir.mkdir(parents=True, exist_ok=True)
        local_path = incoming_dir / f"{session.id}_{Path(file_name).name}"
        self.feishu_client.download_file(file_key, str(local_path), message_id=message_id)
        original_uploaded_path = local_path
        original_suffix = original_uploaded_path.suffix.lower()
        working_template_path = self.document_service.ensure_docx_template(
            local_path,
            incoming_dir / f"{session.id}_{Path(file_name).stem}.docx",
        )

        fields = self.document_service.scan_template_fields(working_template_path)
        preview = self.document_service.preview_template_text(working_template_path)
        ai_replacements: list[dict] = []
        inferred_fields: list[str] = []
        delivery_file_path = working_template_path if original_suffix == ".doc" else local_path
        if not fields:
            ai_replacements = self._extract_template_replacements_with_ai(preview, proof_type_name, file_name)
            if not ai_replacements:
                return {"reply_type": "text", "content": "未识别到可替换变量。请在模板中补充明确的变量值，或使用 {{变量名}} 占位符后重新上传。"}
            placeholder_source_path = working_template_path if original_suffix == ".doc" else original_uploaded_path
            placeholderized_path = incoming_dir / f"{session.id}_{Path(file_name).stem}_placeholderized.docx"
            if original_suffix == ".doc":
                local_path = self.document_service.replace_docx_texts_with_placeholders_preserve_xml(
                    placeholder_source_path,
                    placeholderized_path,
                    ai_replacements,
                )
            else:
                local_path = self.document_service.replace_texts_with_placeholders(
                    placeholder_source_path,
                    placeholderized_path,
                    ai_replacements,
                )
            delivery_file_path = local_path
            working_template_path = local_path
            fields = self.document_service.scan_template_fields(working_template_path)
            if not fields:
                return {"reply_type": "text", "content": "AI 已识别变量，但未能在 Word 中完成占位符替换。请检查模板原文是否清晰，或手动使用 {{变量名}} 后重新上传。"}
            preview = self.document_service.preview_template_text(working_template_path)
            inferred_fields = fields
        default_template_name = Path(file_name).stem
        preview_image_key = ""
        preview_image_keys: list[str] = []
        preview_image_paths: list[str] = []
        field_occurrence_map = self.document_service.count_template_field_occurrences(working_template_path, fields)
        try:
            preview_dir = settings.template_storage_path / "_preview"
            preview_template_path = Path(delivery_file_path)
            preview_paths = self.document_service.render_template_preview_images(
                preview_template_path,
                preview_dir,
                str(session.id),
                title=default_template_name,
                fields=fields,
                field_occurrence_map=field_occurrence_map,
                replacement_hints=ai_replacements,
                overlay_template_path=original_uploaded_path if ai_replacements else None,
                fallback_template_path=preview_template_path,
                max_pages=10,
            )
            preview_image_paths = [str(path) for path in preview_paths]
            for preview_path in preview_paths:
                image_key = self.feishu_client.upload_image(str(preview_path)).get("image_key", "")
                if image_key:
                    preview_image_keys.append(image_key)
            preview_image_key = preview_image_keys[0] if preview_image_keys else ""
        except Exception:
            preview_image_key = ""
            preview_image_keys = []
            preview_image_paths = []

        context.update(
            {
                "proof_type_id": int(proof_type_id),
                "proof_type_name": proof_type_name,
                "uploaded_file_path": str(local_path),
                "uploaded_delivery_file_path": str(delivery_file_path),
                "uploaded_working_file_path": str(working_template_path),
                "uploaded_original_file_path": str(original_uploaded_path),
                "uploaded_file_name": file_name,
                "detected_fields": fields,
                "inferred_fields": inferred_fields,
                "ai_replacements": ai_replacements,
                "preview_text": preview,
                "preview_image_key": preview_image_key,
                "preview_image_keys": preview_image_keys,
                "preview_image_paths": preview_image_paths,
                "preview_page_index": 0,
                "default_template_name": default_template_name,
            }
        )
        session.status = self.WAITING_CONFIRM
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)

        return {
            "reply_type": "card",
            "content": FeishuCardFactory.confirm_create_proof_template_card(
                session_id=session.id,
                proof_type_name=proof_type_name,
                default_template_name=default_template_name,
                fields=fields,
                preview_text=preview,
                preview_image_key=preview_image_key,
                preview_image_keys=preview_image_keys,
                current_preview_page=0,
                inferred_fields=inferred_fields,
                inferred_replacements=ai_replacements,
                file_name=file_name,
            ),
        }

    def preview_page(self, session_id: int, page_index: int, form_value: dict | None = None) -> tuple[dict, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status != self.WAITING_CONFIRM:
            return ({"reply_type": "text", "content": "当前模板确认卡片已失效，请重新发起创建模板。"}, "warning")

        context = self.session_repository.load_context(session)
        image_keys = context.get("preview_image_keys") or ([context.get("preview_image_key")] if context.get("preview_image_key") else [])
        if not image_keys:
            return ({"reply_type": "text", "content": "当前模板没有可翻页的预览图。"}, "warning")

        if form_value and form_value.get("template_name"):
            context["default_template_name"] = form_value.get("template_name")

        current_page = max(0, min(int(page_index), len(image_keys) - 1))
        context["preview_page_index"] = current_page
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)

        return (
            {
                "reply_type": "card",
                "content": FeishuCardFactory.confirm_create_proof_template_card(
                    session_id=session.id,
                    proof_type_name=context.get("proof_type_name", ""),
                    default_template_name=context.get("default_template_name", ""),
                    fields=context.get("detected_fields", []),
                    preview_text=context.get("preview_text", ""),
                    preview_image_key=image_keys[current_page],
                    preview_image_keys=image_keys,
                    current_preview_page=current_page,
                    inferred_fields=context.get("inferred_fields", []),
                    inferred_replacements=context.get("ai_replacements", []),
                    file_name=context.get("uploaded_file_name", ""),
                ),
            },
            "success",
        )

    def confirm(self, session_id: int, form_value: dict) -> tuple[dict, str, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return ({"reply_type": "text", "content": "当前会话已失效，请重新发起创建模板。"}, "warning", "")

        context = self.session_repository.load_context(session)
        template_name = (form_value.get("template_name") or context.get("default_template_name") or "").strip()
        if not template_name:
            return ({"reply_type": "text", "content": "模板名称不能为空。"}, "error", "")

        source_path = context.get("uploaded_delivery_file_path") or context.get("uploaded_file_path")
        proof_type_id = context.get("proof_type_id")
        proof_type_name = context.get("proof_type_name", "")
        detected_fields = context.get("detected_fields", [])
        if not source_path or not proof_type_id:
            return ({"reply_type": "text", "content": "会话上下文不完整，请重新发起创建模板。"}, "error", "")

        try:
            template = self.proof_template_service.create_from_local_file(
                ProofTemplateCreateDTO(name=template_name, proof_type_id=int(proof_type_id), status="ENABLED"),
                Path(source_path),
                detected_fields=detected_fields,
                preview_image_paths=context.get("preview_image_paths", []),
                processed_file_path=str(source_path),
            )
        except BizException as exc:
            return ({"reply_type": "text", "content": f"模板保存失败：{exc.message}"}, "error", template_name)

        self.session_repository.finish(session)
        return (
            {"reply_type": "text", "content": f"模板创建成功：{template.name}（{template.code}），已绑定【{proof_type_name}】。"},
            "success",
            template_name,
        )

    def get_processed_template_path(self, session_id: int) -> Path:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status != self.WAITING_CONFIRM:
            raise BizException("当前模板确认卡片已失效，请重新上传模板。")
        context = self.session_repository.load_context(session)
        file_path = context.get("uploaded_delivery_file_path") or context.get("uploaded_file_path") or context.get("uploaded_working_file_path")
        if not file_path:
            raise BizException("当前会话中没有可下载的模板文件，请重新上传模板。")
        path = Path(file_path)
        if not path.exists():
            raise BizException("处理后的模板文件不存在，请重新上传模板。")
        return path

    def cancel(self, session_id: int) -> tuple[dict, str, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return ({"reply_type": "text", "content": "当前会话已结束。"}, "warning", "")
        context = self.session_repository.load_context(session)
        template_name = context.get("default_template_name", "")
        self.session_repository.finish(session)
        return ({"reply_type": "text", "content": "已取消本次模板创建。"}, "warning", template_name)

    def _extract_template_replacements_with_ai(self, template_text: str, proof_type_name: str, file_name: str) -> list[dict]:
        normalized_template_text = self._normalize_template_text_for_ai(template_text)
        prompt = (
            "你是企业证明 Word 模板的变量识别器。"
            "当前模板没有使用 {{变量}} 占位符，需要你从模板正文中识别后续生成证明时需要替换的原文值。"
            "你必须返回每个变量的中文变量名、原文值、占位符和定位提示。"
            "变量名称必须是简洁中文，例如：姓名、身份证号、公司名称、岗位、入职日期、离职日期、证明用途、开具日期、薪资金额、收件单位。"
            "不要返回英文变量名、重复项、空值、明显异常值、固定标题、固定条款、标点或整句正文。"
            "original_text 必须是模板正文中真实存在、需要被替换成变量的具体原文值。"
            "placeholder 必须等于 {{中文变量名}}。"
            "occurrence_hint 必须包含 original_text 附近的一小段原文，便于系统确认位置。"
            "请只返回 JSON："
            "{\"replacements\":[{\"name\":\"姓名\",\"original_text\":\"张三\",\"placeholder\":\"{{姓名}}\",\"occurrence_hint\":\"兹证明张三同志\"}]}。"
            f"证明类型：{proof_type_name or '未知'}\n"
            f"文件名：{file_name or '未知'}\n"
            f"模板正文：{normalized_template_text[:4000]}"
        )
        result = self.ai_service._call_json(prompt)
        items = result.get("replacements", []) if isinstance(result, dict) else []
        replacements: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            name = self._clean_ai_text(item.get("name"))
            original_text = str(item.get("original_text") or "").strip()
            occurrence_hint = str(item.get("occurrence_hint") or "").strip()
            if not name or not original_text:
                continue
            key = (name, original_text)
            if key in seen:
                continue
            seen.add(key)
            replacements.append(
                {
                    "name": name,
                    "original_text": original_text,
                    "placeholder": f"{{{{{name}}}}}",
                    "occurrence_hint": occurrence_hint,
                }
            )
        if replacements:
            return replacements[:30]
        return self._fallback_extract_template_replacements(normalized_template_text)[:30]

    def _normalize_template_text_for_ai(self, template_text: str) -> str:
        text = (template_text or "").replace("\xa0", " ").replace("\u3000", " ")
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def _fallback_extract_template_replacements(self, template_text: str) -> list[dict]:
        text = self._normalize_template_text_for_ai(template_text)
        replacements: list[dict] = []
        seen: set[tuple[str, str]] = set()

        def add(name: str, original_text: str, occurrence_hint: str = "") -> None:
            value = (original_text or "").strip()
            if not value:
                return
            key = (name, value)
            if key in seen:
                return
            seen.add(key)
            replacements.append(
                {
                    "name": name,
                    "original_text": value,
                    "placeholder": f"{{{{{name}}}}}",
                    "occurrence_hint": (occurrence_hint or value).strip(),
                }
            )

        person_match = re.search(r"兹证明\s*([^\s（(，,。；;：:\n]{2,20})\s*[（(]", text)
        if person_match:
            add("姓名", person_match.group(1), person_match.group(0))

        id_match = re.search(r"(?:身份证号码|身份证号|证件号码|证件号)[:：]?\s*([0-9Xx]{15,18})", text)
        if id_match:
            add("身份证号", id_match.group(1), id_match.group(0))

        position_match = re.search(r"(?:担任|任)\s*(.+?)\s*(?:职务|岗位)", text)
        if position_match:
            add("岗位", position_match.group(1), position_match.group(0))

        company_name_label = re.search(r"单位名称[:：]\s*(.+?)(?:\n|单位地址[:：]|单位电话[:：]|经办人[:：]|$)", text)
        if company_name_label:
            add("公司名称", company_name_label.group(1), company_name_label.group(0))
        else:
            company_name_inline = re.search(r"(?:加入|于|在)\s*([^\n，。；;]{4,40}?公司)", text)
            if company_name_inline:
                add("公司名称", company_name_inline.group(1), company_name_inline.group(0))

        address_match = re.search(r"单位地址[:：]\s*(.+?)(?:\n|单位电话[:：]|经办人[:：]|$)", text)
        if address_match:
            add("单位地址", address_match.group(1), address_match.group(0))

        phone_match = re.search(r"单位电话[:：]\s*([-0-9 ]{7,20})", text)
        if phone_match:
            add("单位电话", phone_match.group(1), phone_match.group(0))

        handler_match = re.search(r"经办人[:：]\s*([^\s，。；;：:\n]{2,20})", text)
        if handler_match:
            add("经办人", handler_match.group(1), handler_match.group(0))

        income_match = re.search(r"平均月收入为人民币\s*([0-9,]+(?:\.[0-9]+)?)\s*元", text)
        if income_match:
            add("薪资金额", income_match.group(1), income_match.group(0))

        income_upper_match = re.search(r"大写[:：]?\s*人民币\s*([^\n。；;）)]{2,30})", text)
        if income_upper_match:
            add("薪资金额大写", income_upper_match.group(1), income_upper_match.group(0))

        date_matches = list(re.finditer(r"(20\d{2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)", text))
        if date_matches:
            add("开具日期", date_matches[-1].group(1), self._hint_window(text, date_matches[-1].start(), date_matches[-1].end()))
            if len(date_matches) >= 2:
                add("入职日期", date_matches[0].group(1), self._hint_window(text, date_matches[0].start(), date_matches[0].end()))
            if len(date_matches) >= 3:
                add("离职日期", date_matches[1].group(1), self._hint_window(text, date_matches[1].start(), date_matches[1].end()))

        return replacements

    def _hint_window(self, text: str, start: int, end: int, radius: int = 20) -> str:
        left = max(0, start - radius)
        right = min(len(text), end + radius)
        return text[left:right].strip()

    def _clean_ai_text(self, value: object) -> str:
        return "".join(ch for ch in str(value or "").strip() if ch not in "{}<>《》[]【】（）()：:，,。；; \t\r\n")

    def _enabled_proof_types(self) -> list[dict]:
        items = self.proof_type_repository.list_enabled()
        return [{"id": item.id, "name": item.name, "code": item.code} for item in items]
