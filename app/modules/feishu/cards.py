class FeishuCardFactory:
    @staticmethod
    def capability_chooser_card() -> dict:
        return {
            "config": {"wide_screen_mode": True},
            "header": {
                "template": "green",
                "title": {"tag": "plain_text", "content": "证明开具数字员工"},
                "subtitle": {"tag": "plain_text", "content": "对话识别需求，卡片完成关键操作"},
            },
            "elements": [
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "**我可以帮你完成以下 4 类事项。** 如果你不想输入完整指令，也可以直接点击下面的入口。",
                    },
                },
                {"tag": "hr"},
                {
                    "tag": "column_set",
                    "columns": [
                        {
                            "tag": "column",
                            "width": "weighted",
                            "weight": 1,
                            "elements": [
                                {
                                    "tag": "markdown",
                                    "content": "**创建证明类型**\n新增一个可用的证明类型，例如在职证明、离职证明。",
                                },
                                {
                                    "tag": "button",
                                    "type": "primary",
                                    "text": {"tag": "plain_text", "content": "进入创建证明类型"},
                                    "value": {"action": "choose_capability", "capability": "create_proof_type"},
                                },
                            ],
                        },
                        {
                            "tag": "column",
                            "width": "weighted",
                            "weight": 1,
                            "elements": [
                                {
                                    "tag": "markdown",
                                    "content": "**创建证明模板**\n上传并绑定 Word 模板，为后续生成证明做准备。",
                                },
                                {
                                    "tag": "button",
                                    "type": "primary",
                                    "text": {"tag": "plain_text", "content": "进入创建证明模板"},
                                    "value": {"action": "choose_capability", "capability": "create_proof_template"},
                                },
                            ],
                        },
                    ],
                },
                {
                    "tag": "column_set",
                    "columns": [
                        {
                            "tag": "column",
                            "width": "weighted",
                            "weight": 1,
                            "elements": [
                                {
                                    "tag": "markdown",
                                    "content": "**查询证明模板**\n查看已有模板，确认绑定关系和当前可用状态。",
                                },
                                {
                                    "tag": "button",
                                    "type": "primary",
                                    "text": {"tag": "plain_text", "content": "进入查询证明模板"},
                                    "value": {"action": "choose_capability", "capability": "query_proof_template"},
                                },
                            ],
                        },
                        {
                            "tag": "column",
                            "width": "weighted",
                            "weight": 1,
                            "elements": [
                                {
                                    "tag": "markdown",
                                    "content": "**生成证明文件**\n选择类型与模板，补齐字段后生成 Word、PDF 和压缩包。",
                                },
                                {
                                    "tag": "button",
                                    "type": "primary",
                                    "text": {"tag": "plain_text", "content": "进入生成证明文件"},
                                    "value": {"action": "choose_capability", "capability": "generate_proof"},
                                },
                            ],
                        },
                    ],
                },
                {
                    "tag": "note",
                    "elements": [
                        {
                            "tag": "plain_text",
                            "content": "示例：新增证明类型 在职证明 ｜ 查看证明模板 ｜ 我要开在职证明",
                        }
                    ],
                },
            ],
        }

    @staticmethod
    def confirm_create_proof_type_card(
        session_id: int,
        proof_type_name: str,
        title: str = "确认创建证明类型",
        subtitle: str = "确认前可直接修改名称",
        helper_text: str = "请确认要创建的证明类型名称。若需要调整，可以直接在下方修改。",
        input_label: str = "证明类型名称",
        input_placeholder: str = "请输入证明类型名称",
        confirm_text: str = "确认",
        cancel_text: str = "取消",
        confirm_action: str = "confirm_create_proof_type",
        cancel_action: str = "cancel_create_proof_type",
    ) -> dict:
        return {
            "config": {"wide_screen_mode": True},
            "header": {
                "template": "green",
                "title": {"tag": "plain_text", "content": title},
                "subtitle": {"tag": "plain_text", "content": subtitle},
            },
            "elements": [
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": helper_text,
                    },
                },
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": f"**识别结果**：{proof_type_name}",
                    },
                },
                {
                    "tag": "note",
                    "elements": [
                        {
                            "tag": "plain_text",
                            "content": "如识别结果不对，可直接在下方输入框中修改后再点击确认。",
                        }
                    ],
                },
                {
                    "tag": "input",
                    "label": {"tag": "plain_text", "content": input_label},
                    "name": "proof_type_name",
                    "value": proof_type_name,
                    "placeholder": {"tag": "plain_text", "content": input_placeholder},
                },
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "button",
                            "type": "primary",
                            "text": {"tag": "plain_text", "content": confirm_text},
                            "value": {"action": confirm_action, "session_id": session_id},
                        },
                        {
                            "tag": "button",
                            "type": "danger",
                            "text": {"tag": "plain_text", "content": cancel_text},
                            "value": {"action": cancel_action, "session_id": session_id},
                        },
                    ],
                },
            ],
        }

    @staticmethod
    def select_proof_type_card(application_id: int, proof_types: list[dict]) -> dict:
        options = [{"text": {"tag": "plain_text", "content": item["name"]}, "value": str(item["id"])} for item in proof_types]
        return {
            "config": {"wide_screen_mode": True},
            "header": {"title": {"tag": "plain_text", "content": "证明开具数字员工"}},
            "elements": [
                {"tag": "div", "text": {"tag": "lark_md", "content": "请选择要开具的证明类型"}},
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "select_static",
                            "placeholder": {"tag": "plain_text", "content": "选择证明类型"},
                            "options": options,
                            "value": {"action": "select_proof_type", "application_id": application_id},
                        }
                    ],
                },
            ],
        }

    @staticmethod
    def select_template_card(application_id: int, templates: list) -> dict:
        options = [{"text": {"tag": "plain_text", "content": item.name}, "value": str(item.id)} for item in templates]
        return {
            "config": {"wide_screen_mode": True},
            "header": {"title": {"tag": "plain_text", "content": "选择模板"}},
            "elements": [
                {"tag": "div", "text": {"tag": "lark_md", "content": "当前证明类型下存在多个启用模板，请选择要使用的模板。"}},
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "select_static",
                            "placeholder": {"tag": "plain_text", "content": "选择模板"},
                            "options": options,
                            "value": {"action": "select_template", "application_id": application_id},
                        }
                    ],
                },
            ],
        }

    @staticmethod
    def fill_missing_fields_card(application_id: int, missing_fields: list[str], collected_data: dict, ask_text: str) -> dict:
        inputs = []
        for field in missing_fields:
            inputs.append(
                {
                    "tag": "input",
                    "label": {"tag": "plain_text", "content": field},
                    "name": field,
                    "value": collected_data.get(field, ""),
                    "placeholder": {"tag": "plain_text", "content": f"请输入 {field}"},
                }
            )
        return {
            "config": {"wide_screen_mode": True},
            "header": {"title": {"tag": "plain_text", "content": "补充证明信息"}},
            "elements": [
                {"tag": "div", "text": {"tag": "lark_md", "content": ask_text}},
                *inputs,
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "button",
                            "text": {"tag": "plain_text", "content": "提交信息"},
                            "type": "primary",
                            "value": {"action": "fill_fields", "application_id": application_id},
                        }
                    ],
                },
            ],
        }

    @staticmethod
    def confirm_generate_card(application_id: int, proof_type_label: str, template_label: str, collected_data: dict) -> dict:
        lines = [f"- **{key}**: {value}" for key, value in collected_data.items()]
        return {
            "config": {"wide_screen_mode": True},
            "header": {"title": {"tag": "plain_text", "content": "确认生成"}},
            "elements": [
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": f"请确认以下信息后生成证明\n- 证明类型: {proof_type_label}\n- 模板: {template_label}\n" + "\n".join(lines),
                    },
                },
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "button",
                            "text": {"tag": "plain_text", "content": "确认生成"},
                            "type": "primary",
                            "value": {"action": "confirm_generate", "application_id": application_id},
                        },
                        {
                            "tag": "button",
                            "text": {"tag": "plain_text", "content": "取消"},
                            "type": "danger",
                            "value": {"action": "cancel_application", "application_id": application_id},
                        },
                    ],
                },
            ],
        }

    @staticmethod
    def success_card(application_no: str, proof_type_name: str, template_name: str, generated_at: str, file_name: str) -> dict:
        return {
            "config": {"wide_screen_mode": True},
            "header": {"title": {"tag": "plain_text", "content": "证明生成成功"}},
            "elements": [
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": f"- 申请单号: {application_no}\n- 证明类型: {proof_type_name}\n- 模板名称: {template_name}\n- 生成时间: {generated_at}\n- 文件名: {file_name}",
                    },
                }
            ],
        }
