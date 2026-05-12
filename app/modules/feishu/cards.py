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
                                    "tag": "column_set",
                                    "columns": [
                                        {
                                            "tag": "column",
                                            "width": "auto",
                                            "elements": [
                                                {
                                                    "tag": "button",
                                                    "type": "primary",
                                                    "text": {"tag": "plain_text", "content": "单笔生成"},
                                                    "value": {"action": "choose_capability", "capability": "generate_proof"},
                                                }
                                            ],
                                        },
                                        {
                                            "tag": "column",
                                            "width": "auto",
                                            "elements": [
                                                {
                                                    "tag": "button",
                                                    "type": "primary",
                                                    "text": {"tag": "plain_text", "content": "批量生成"},
                                                    "value": {"action": "choose_capability", "capability": "batch_generate_proof"},
                                                }
                                            ],
                                        },
                                        {"tag": "column", "width": "weighted", "weight": 1, "elements": []},
                                    ],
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
        title: str = "\u786e\u8ba4\u521b\u5efa\u8bc1\u660e\u7c7b\u578b",
        subtitle: str = "\u786e\u8ba4\u524d\u53ef\u76f4\u63a5\u4fee\u6539\u540d\u79f0",
        helper_text: str = "\u8bf7\u786e\u8ba4\u8981\u521b\u5efa\u7684\u8bc1\u660e\u7c7b\u578b\u540d\u79f0\u3002\u82e5\u9700\u8981\u8c03\u6574\uff0c\u53ef\u4ee5\u76f4\u63a5\u5728\u4e0b\u65b9\u4fee\u6539\u3002",
        input_label: str = "\u8bc1\u660e\u7c7b\u578b\u540d\u79f0",
        input_placeholder: str = "\u8bf7\u8f93\u5165\u8bc1\u660e\u7c7b\u578b\u540d\u79f0",
        confirm_text: str = "\u786e\u8ba4\u521b\u5efa",
        cancel_text: str = "\u53d6\u6d88\u672c\u6b21",
        confirm_action: str = "confirm_create_proof_type",
        cancel_action: str = "cancel_create_proof_type",
    ) -> dict:
        # Feishu 2.0 form container must include at least one form_submit button.
        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": "green",
                "title": {"tag": "plain_text", "content": title},
                "subtitle": {"tag": "plain_text", "content": subtitle},
            },
            "body": {
                "elements": [
                    {
                        "tag": "markdown",
                        "content": helper_text,
                    },
                    {
                        "tag": "markdown",
                        "content": f"**\u8bc6\u522b\u7ed3\u679c**\uff1a{proof_type_name}",
                    },
                    {
                        "tag": "form",
                        "name": "proof_type_form",
                        "elements": [
                            {
                                "tag": "input",
                                "name": "proof_type_name",
                                "label": {"tag": "plain_text", "content": input_label},
                                "label_position": "top",
                                "placeholder": {"tag": "plain_text", "content": input_placeholder},
                                "value": proof_type_name,
                                "default_value": proof_type_name,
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
                                                "tag": "button",
                                                "name": "confirm_create_proof_type",
                                                "text": {"tag": "plain_text", "content": confirm_text},
                                                "type": "primary",
                                                "action_type": "form_submit",
                                                "value": {"action": confirm_action, "session_id": session_id},
                                            }
                                        ],
                                    },
                                    {
                                        "tag": "column",
                                        "width": "weighted",
                                        "weight": 1,
                                        "elements": [
                                            {
                                                "tag": "button",
                                                "name": "cancel_create_proof_type",
                                                "text": {"tag": "plain_text", "content": cancel_text},
                                                "type": "default",
                                                "value": {"action": cancel_action, "session_id": session_id},
                                            }
                                        ],
                                    },
                                ],
                            },
                        ],
                    },
                ]
            },
        }

    @staticmethod
    def processed_create_proof_type_card(proof_type_name: str, status: str = "confirmed") -> dict:
        status_title = "\u5df2\u786e\u8ba4\u5e76\u521b\u5efa" if status == "confirmed" else "\u5df2\u53d6\u6d88"
        status_desc = "\u8fd9\u5f20\u5361\u7247\u5df2\u5904\u7406\u5b8c\u6210\uff0c\u6309\u94ae\u5df2\u7981\u7528\u3002" if status == "confirmed" else "\u672c\u6b21\u64cd\u4f5c\u5df2\u53d6\u6d88\uff0c\u6309\u94ae\u5df2\u7981\u7528\u3002"
        status_color = "green" if status == "confirmed" else "grey"
        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": status_color,
                "title": {"tag": "plain_text", "content": "\u786e\u8ba4\u521b\u5efa\u8bc1\u660e\u7c7b\u578b"},
                "subtitle": {"tag": "plain_text", "content": status_title},
            },
            "body": {
                "elements": [
                    {"tag": "markdown", "content": status_desc},
                    {"tag": "markdown", "content": f"**\u8bc6\u522b\u7ed3\u679c**\uff1a{proof_type_name or '-'}"},
                    {
                        "tag": "column_set",
                        "columns": [
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 1,
                                "elements": [
                                    {
                                        "tag": "button",
                                        "text": {"tag": "plain_text", "content": "\u786e\u8ba4\u521b\u5efa"},
                                        "type": "default",
                                        "disabled": True,
                                        "value": {"action": "noop"},
                                    }
                                ],
                            },
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 1,
                                "elements": [
                                    {
                                        "tag": "button",
                                        "text": {"tag": "plain_text", "content": "\u53d6\u6d88\u672c\u6b21"},
                                        "type": "default",
                                        "disabled": True,
                                        "value": {"action": "noop"},
                                    }
                                ],
                            },
                        ],
                    },
                ]
            },
        }

    @staticmethod
    def select_proof_type_for_template_card(session_id: int, proof_types: list[dict]) -> dict:
        options = [{"text": {"tag": "plain_text", "content": item["name"]}, "value": str(item["id"])} for item in proof_types]
        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": "green",
                "title": {"tag": "plain_text", "content": "创建证明模板"},
                "subtitle": {"tag": "plain_text", "content": "第 1 步：选择证明类型"},
            },
            "body": {
                "elements": [
                    {"tag": "markdown", "content": "请先选择模板要绑定的证明类型。"},
                    {
                        "tag": "select_static",
                        "placeholder": {"tag": "plain_text", "content": "选择证明类型"},
                        "options": options,
                        "value": {"action": "choose_template_proof_type", "session_id": session_id},
                    },
                ]
            },
        }

    @staticmethod
    def confirm_create_proof_template_card(
        session_id: int,
        proof_type_name: str,
        default_template_name: str,
        fields: list[str],
        preview_text: str,
        preview_image_key: str,
        file_name: str,
        preview_image_keys: list[str] | None = None,
        current_preview_page: int = 0,
        inferred_fields: list[str] | None = None,
        inferred_replacements: list[dict] | None = None,
    ) -> dict:
        image_keys = preview_image_keys or ([preview_image_key] if preview_image_key else [])
        total_pages = len(image_keys)
        current_preview_page = max(0, min(current_preview_page, total_pages - 1)) if total_pages else 0
        elements = [
            {"tag": "markdown", "content": f"**证明类型**：{proof_type_name}\n**上传文件**：{file_name}"},
        ]
        if image_keys:
            elements.extend(
                [
                    {"tag": "markdown", "content": f"**模板可视化预览**  ·  第 {current_preview_page + 1} / {total_pages} 页"},
                    {
                        "tag": "img",
                        "img_key": image_keys[current_preview_page],
                        "alt": {"tag": "plain_text", "content": "模板预览图"},
                    },
                ]
            )
            if total_pages > 1:
                elements.append(
                    {
                        "tag": "column_set",
                        "columns": [
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 1,
                                "elements": [
                                    {
                                        "tag": "button",
                                        "text": {"tag": "plain_text", "content": "上一页"},
                                        "type": "primary",
                                        "disabled": current_preview_page <= 0,
                                        "value": {
                                            "action": "template_preview_page",
                                            "session_id": session_id,
                                            "page_index": current_preview_page - 1,
                                        },
                                    }
                                ],
                            },
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 1,
                                "elements": [
                                    {
                                        "tag": "button",
                                        "text": {"tag": "plain_text", "content": "下一页"},
                                        "type": "primary",
                                        "disabled": current_preview_page >= total_pages - 1,
                                        "value": {
                                            "action": "template_preview_page",
                                            "session_id": session_id,
                                            "page_index": current_preview_page + 1,
                                        },
                                    }
                                ],
                            },
                        ],
                    }
                )
        else:
            elements.append(
                {
                    "tag": "markdown",
                    "content": "> 预览暂时不可用。可先点击下方的 `下载处理后模板` 查看当前处理结果。",
                }
            )
        if inferred_replacements:
            replacement_lines = []
            for item in inferred_replacements[:12]:
                name = item.get("name", "")
                original_text = item.get("original_text", "")
                if name and original_text:
                    replacement_lines.append(f"- {original_text} → {{{{{name}}}}}")
            if replacement_lines:
                elements.append(
                    {
                        "tag": "markdown",
                        "content": "**AI 已转换变量**\n" + "\n".join(replacement_lines),
                    }
                )
        elif inferred_fields:
            elements.append(
                {
                    "tag": "markdown",
                    "content": "**AI 识别变量**：" + "、".join(inferred_fields),
                }
            )
        elements.append(
            {
                "tag": "form",
                "name": "create_template_confirm_form",
                "elements": [
                    {
                        "tag": "input",
                        "name": "template_name",
                        "label": {"tag": "plain_text", "content": "模板名称"},
                        "label_position": "top",
                        "value": default_template_name,
                        "default_value": default_template_name,
                        "placeholder": {"tag": "plain_text", "content": "请输入模板名称"},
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
                                        "tag": "button",
                                        "name": "confirm_create_proof_template",
                                        "text": {"tag": "plain_text", "content": "确认保存"},
                                        "type": "primary",
                                        "action_type": "form_submit",
                                        "value": {"action": "confirm_create_proof_template", "session_id": session_id},
                                    }
                                ],
                            },
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 1,
                                "elements": [
                                    {
                                        "tag": "button",
                                        "name": "download_processed_template",
                                        "text": {"tag": "plain_text", "content": "下载处理后模板"},
                                        "type": "default",
                                        "value": {"action": "download_processed_template", "session_id": session_id},
                                    }
                                ],
                            },
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 1,
                                "elements": [
                                    {
                                        "tag": "button",
                                        "name": "cancel_create_proof_template",
                                        "text": {"tag": "plain_text", "content": "取消"},
                                        "type": "default",
                                        "value": {"action": "cancel_create_proof_template", "session_id": session_id},
                                    }
                                ],
                            },
                        ],
                    },
                ],
            }
        )
        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": "green",
                "title": {"tag": "plain_text", "content": "确认创建模板"},
                "subtitle": {"tag": "plain_text", "content": "第 2 步：确认并保存"},
            },
            "body": {"elements": elements},
        }

    @staticmethod
    def processed_create_proof_template_card(template_name: str, status: str = "confirmed") -> dict:
        normalized = (template_name or "-").strip() or "-"
        is_confirmed = status == "confirmed"
        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": "green" if is_confirmed else "grey",
                "title": {"tag": "plain_text", "content": "创建证明模板"},
                "subtitle": {"tag": "plain_text", "content": "已完成" if is_confirmed else "已取消"},
            },
            "body": {
                "elements": [
                    {
                        "tag": "markdown",
                        "content": f"{normalized} 已创建成功" if is_confirmed else f"{normalized} 已取消创建",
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
                                        "tag": "button",
                                        "text": {"tag": "plain_text", "content": "确认保存"},
                                        "type": "default",
                                        "disabled": True,
                                        "value": {"action": "noop"},
                                    }
                                ],
                            },
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 1,
                                "elements": [
                                    {
                                        "tag": "button",
                                        "text": {"tag": "plain_text", "content": "取消"},
                                        "type": "default",
                                        "disabled": True,
                                        "value": {"action": "noop"},
                                    }
                                ],
                            },
                        ],
                    },
                ]
            },
        }

    @staticmethod
    def query_proof_template_browser_card(
        session_id: int,
        proof_types: list[dict],
        selected_proof_type_id: int,
        templates: list,
        thumbnail_keys: dict[int, str],
    ) -> dict:
        options = [{"text": {"tag": "plain_text", "content": item["name"]}, "value": str(item["id"])} for item in proof_types]
        selected_type_name = next((item["name"] for item in proof_types if item["id"] == selected_proof_type_id), "")
        body_elements: list[dict] = [
            {
                "tag": "markdown",
                "content": "**查询证明模板**\n按证明类型查看可用模板，支持预览与下载。",
            },
            {
                "tag": "column_set",
                "columns": [
                    {
                        "tag": "column",
                        "width": "weighted",
                        "weight": 2,
                        "elements": [
                            {"tag": "markdown", "content": f"**当前类型**\n{selected_type_name or '-'}"},
                            {"tag": "markdown", "content": f"模板数量\n**{len(templates)} 个**"},
                        ],
                    },
                    {
                        "tag": "column",
                        "width": "weighted",
                        "weight": 3,
                        "elements": [
                            {"tag": "markdown", "content": "**切换证明类型**"},
                            {
                                "tag": "select_static",
                                "placeholder": {"tag": "plain_text", "content": "切换证明类型"},
                                "options": options,
                                "initial_option": str(selected_proof_type_id),
                                "value": {"action": "query_template_choose_type", "session_id": session_id},
                            }
                        ],
                    },
                ],
            },
            {"tag": "hr"},
            {"tag": "markdown", "content": "**模板列表**"},
        ]

        if not templates:
            body_elements.append(
                {
                    "tag": "markdown",
                    "content": "> 当前证明类型下还没有启用中的模板。",
                }
            )
        else:
            for index, template in enumerate(templates, start=1):
                body_elements.append(
                    {
                        "tag": "column_set",
                        "columns": [
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 3,
                                "elements": [
                                    {"tag": "markdown", "content": f"**{FeishuCardFactory._query_template_title(template.name)}**"},
                                    {"tag": "markdown", "content": f"`模板 {index:02d}`  `变量 {len(getattr(template, 'fields', []))} 项`"},
                                ],
                            },
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 2,
                                "elements": [
                                    {
                                        "tag": "column_set",
                                        "columns": [
                                            {
                                                "tag": "column",
                                                "width": "weighted",
                                                "weight": 1,
                                                "elements": [
                                                    {
                                                        "tag": "button",
                                                        "text": {"tag": "plain_text", "content": "查看"},
                                                        "type": "primary",
                                                        "value": {
                                                            "action": "query_template_open_preview",
                                                            "session_id": session_id,
                                                            "template_id": template.id,
                                                        },
                                                    }
                                                ],
                                            },
                                            {
                                                "tag": "column",
                                                "width": "weighted",
                                                "weight": 1,
                                                "elements": [
                                                    {
                                                        "tag": "button",
                                                        "text": {"tag": "plain_text", "content": "下载"},
                                                        "type": "default",
                                                        "value": {
                                                            "action": "query_template_download",
                                                            "session_id": session_id,
                                                            "template_id": template.id,
                                                        },
                                                    }
                                                ],
                                            },
                                        ],
                                    },
                                ],
                            },
                        ],
                    }
                )
                if index < len(templates):
                    body_elements.append({"tag": "hr"})

        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": "green",
                "title": {"tag": "plain_text", "content": "查询证明模板"},
                "subtitle": {"tag": "plain_text", "content": "按证明类型浏览模板，支持预览与下载"},
            },
            "body": {"elements": body_elements},
        }

    @staticmethod
    def query_proof_template_preview_card(session_id: int, template, image_keys: list[str], current_page: int = 0) -> dict:
        total_pages = len(image_keys)
        current_page = max(0, min(current_page, total_pages - 1)) if total_pages else 0
        field_items = FeishuCardFactory._query_template_field_items(getattr(template, "fields", []), max_items=16)
        elements: list[dict] = [
            {"tag": "markdown", "content": f"**模板名称**\n{template.name}"},
            {
                "tag": "column_set",
                "columns": [
                    {
                        "tag": "column",
                        "width": "weighted",
                        "weight": 1,
                        "elements": [{"tag": "markdown", "content": f"`变量 {len(getattr(template, 'fields', []))} 项`"}],
                    },
                    {
                        "tag": "column",
                        "width": "weighted",
                        "weight": 2,
                        "elements": [{"tag": "markdown", "content": "字段："}, *field_items],
                    },
                ],
            },
            {"tag": "hr"},
        ]
        if image_keys:
            elements.extend(
                [
                    {"tag": "markdown", "content": f"**模板预览**\n第 {current_page + 1} / {total_pages} 页"},
                    {
                        "tag": "img",
                        "img_key": image_keys[current_page],
                        "alt": {"tag": "plain_text", "content": template.name},
                        "preview": True,
                    },
                ]
            )
            if total_pages > 1:
                elements.append(
                    {
                        "tag": "column_set",
                        "columns": [
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 1,
                                "elements": [
                                    {
                                        "tag": "button",
                                        "text": {"tag": "plain_text", "content": "上一页"},
                                        "type": "default",
                                        "disabled": current_page <= 0,
                                        "value": {
                                            "action": "query_template_preview_page",
                                            "session_id": session_id,
                                            "page_index": current_page - 1,
                                        },
                                    }
                                ],
                            },
                            {
                                "tag": "column",
                                "width": "weighted",
                                "weight": 1,
                                "elements": [
                                    {
                                        "tag": "button",
                                        "text": {"tag": "plain_text", "content": "下一页"},
                                        "type": "default",
                                        "disabled": current_page >= total_pages - 1,
                                        "value": {
                                            "action": "query_template_preview_page",
                                            "session_id": session_id,
                                            "page_index": current_page + 1,
                                        },
                                    }
                                ],
                            },
                        ],
                    }
                )
        else:
            elements.append({"tag": "markdown", "content": "> 当前模板暂无可用预览图。"})

        elements.append(
            {
                "tag": "column_set",
                "columns": [
                    {
                        "tag": "column",
                        "width": "weighted",
                        "weight": 1,
                        "elements": [
                            {
                                "tag": "button",
                                "text": {"tag": "plain_text", "content": "下载模板"},
                                "type": "primary",
                                "value": {"action": "query_template_download", "session_id": session_id, "template_id": template.id},
                            }
                        ],
                    },
                    {
                        "tag": "column",
                        "width": "weighted",
                        "weight": 1,
                        "elements": [
                            {
                                "tag": "button",
                                "text": {"tag": "plain_text", "content": "返回列表"},
                                "type": "default",
                                "value": {"action": "query_template_back_to_list", "session_id": session_id},
                            }
                        ],
                    },
                ],
            }
        )

        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": "green",
                "title": {"tag": "plain_text", "content": "模板预览"},
                "subtitle": {"tag": "plain_text", "content": "查看模板缩略图并下载处理后模板"},
            },
            "body": {"elements": elements},
        }

    @staticmethod
    def _query_template_field_summary(fields: list[str], max_items: int = 6, multiline: bool = False) -> str:
        if not fields:
            return "暂无字段说明"
        normalized = [str(item) for item in fields if item]
        if multiline and len(normalized) <= max_items:
            return "\n".join(f"- {item}" for item in normalized)
        visible = normalized[:max_items]
        remaining = max(len(fields) - len(visible), 0)
        summary = "、".join(visible)
        if remaining > 0:
            return f"{summary} 等 {remaining} 项"
        return summary

    @staticmethod
    def _query_template_field_items(fields: list[str], max_items: int = 12) -> list[dict]:
        normalized = [str(item) for item in fields if item]
        if not normalized:
            return [{"tag": "markdown", "content": "暂无字段说明"}]

        if len(normalized) > max_items:
            visible = normalized[:max_items]
            remaining = len(normalized) - len(visible)
            rows = FeishuCardFactory._query_template_field_rows(visible)
            rows.append({"tag": "markdown", "content": f"其余 {remaining} 项"})
            return rows

        if len(normalized) == 1:
            return [{"tag": "markdown", "content": f"- {normalized[0]}"}]

        return FeishuCardFactory._query_template_field_rows(normalized)

    @staticmethod
    def _query_template_field_rows(fields: list[str]) -> list[dict]:
        if not fields:
            return []
        rows: list[dict] = []
        pair_count = len(fields) // 2
        for index in range(pair_count):
            left = fields[index * 2]
            right = fields[index * 2 + 1]
            rows.append(
                {
                    "tag": "column_set",
                    "columns": [
                        {
                            "tag": "column",
                            "width": "weighted",
                            "weight": 1,
                            "elements": [{"tag": "markdown", "content": f"- {left}"}],
                        },
                        {
                            "tag": "column",
                            "width": "weighted",
                            "weight": 1,
                            "elements": [{"tag": "markdown", "content": f"- {right}"}],
                        },
                    ],
                }
            )

        if len(fields) % 2 == 1:
            rows.append({"tag": "markdown", "content": f"- {fields[-1]}"})

        return rows

    @staticmethod
    def _query_template_title(name: str, max_length: int = 18) -> str:
        normalized = (name or "").strip()
        if len(normalized) <= max_length:
            return normalized or "-"
        return normalized[: max_length - 1] + "…"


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
                        "content": f"请确认以下信息后生成证明\\n- 证明类型: {proof_type_label}\\n- 模板: {template_label}\\n" + "\\n".join(lines),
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
                        "content": f"- 申请单号: {application_no}\\n- 证明类型: {proof_type_name}\\n- 模板名称: {template_name}\\n- 生成时间: {generated_at}\\n- 文件名: {file_name}",
                    },
                }
            ],
        }

