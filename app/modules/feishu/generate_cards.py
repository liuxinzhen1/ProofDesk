class GenerateProofCardFactory:
    @staticmethod
    def workbench_card(
        session_id: int,
        application_id: int,
        proof_types: list[dict],
        selected_proof_type_id: int | None,
        templates: list,
        selected_template_id: int | None,
        proof_type_name: str,
        template_name: str,
        application_no: str,
        document_name: str,
        field_entries: list[dict],
        ask_text: str,
        image_keys: list[str] | None = None,
        current_page: int = 0,
    ) -> dict:
        proof_type_options = [{"text": {"tag": "plain_text", "content": item["name"]}, "value": str(item["id"])} for item in proof_types]
        template_options = [{"text": {"tag": "plain_text", "content": item.name}, "value": str(item.id)} for item in templates]
        image_keys = image_keys or []
        current_page = max(0, min(current_page, len(image_keys) - 1)) if image_keys else 0
        filled_count = sum(1 for item in field_entries if not item.get("is_missing"))
        missing_count = sum(1 for item in field_entries if item.get("is_missing"))
        progress_total = len(field_entries)
        progress_text = f"{filled_count}/{progress_total}" if progress_total else "0/0"

        field_columns: list[dict] = []
        for item in field_entries:
            field_name = str(item.get("label") or "")
            field_value = "" if item.get("value") in (None, "") else str(item.get("value"))
            display_value = field_value or "待补充"
            field_columns.append(GenerateProofCardFactory._field_column(field_name, display_value, bool(field_value)))

        body_elements = [
            {
                "tag": "column_set",
                "columns": [
                    GenerateProofCardFactory._metric_column("申请单号", application_no),
                    GenerateProofCardFactory._metric_column("证明类型", proof_type_name or "待选择"),
                    GenerateProofCardFactory._metric_column("模板", template_name or "待选择"),
                    GenerateProofCardFactory._metric_column("完成度", progress_text),
                ],
            },
            {"tag": "hr"},
            {"tag": "markdown", "content": f"**当前引导**\n{ask_text}"},
            {
                "tag": "column_set",
                "columns": [
                    {
                        "tag": "column",
                        "width": "weighted",
                        "weight": 1,
                        "elements": [
                            {
                                "tag": "select_static",
                                "placeholder": {"tag": "plain_text", "content": "选择证明类型"},
                                "options": proof_type_options,
                                "initial_option": str(selected_proof_type_id) if selected_proof_type_id is not None else "",
                                "value": {"action": "generate_proof_choose_type", "session_id": session_id, "application_id": application_id},
                            }
                        ],
                    },
                    {
                        "tag": "column",
                        "width": "weighted",
                        "weight": 1,
                        "elements": [
                            {
                                "tag": "select_static",
                                "placeholder": {"tag": "plain_text", "content": "选择模板"},
                                "options": template_options,
                                "initial_option": str(selected_template_id) if selected_template_id is not None else "",
                                "value": {"action": "generate_proof_choose_template", "session_id": session_id, "application_id": application_id},
                            }
                        ],
                    },
                ],
            },
        ]

        if image_keys:
            body_elements.extend(
                [
                    {"tag": "markdown", "content": f"**模板预览**  第 {current_page + 1}/{len(image_keys)} 页"},
                    {"tag": "img", "img_key": image_keys[current_page], "alt": {"tag": "plain_text", "content": "模板预览"}},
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
                                        "value": {"action": "generate_proof_preview_page", "session_id": session_id, "page_index": current_page - 1},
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
                                        "disabled": current_page >= len(image_keys) - 1,
                                        "value": {"action": "generate_proof_preview_page", "session_id": session_id, "page_index": current_page + 1},
                                    }
                                ],
                            },
                        ],
                    },
                ]
            )
        else:
            body_elements.append({"tag": "markdown", "content": "选择模板后会在这里展示模板预览。"})

        body_elements.extend(
            [
                {"tag": "hr"},
                GenerateProofCardFactory._progress_block(filled_count, missing_count, progress_text),
            ]
        )

        if field_columns:
            body_elements.extend(GenerateProofCardFactory._field_rows(field_columns))

        body_elements.extend(
            [
                {"tag": "hr"},
                {
                    "tag": "column_set",
                    "columns": [
                        GenerateProofCardFactory._action_column("确认生成", "primary", "generate_proof_confirm", session_id, application_id),
                        GenerateProofCardFactory._action_column("取消本次", "danger", "generate_proof_cancel", session_id, application_id),
                    ],
                },
            ]
        )

        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": "green",
                "title": {"tag": "plain_text", "content": "生成证明文件"},
                "subtitle": {"tag": "plain_text", "content": "变量只通过自然语言维护，确认后直接生成正式文件"},
            },
            "body": {"elements": body_elements},
        }

    @staticmethod
    def processed_card(application_no: str, document_name: str, status: str = "confirmed") -> dict:
        if status == "confirmed":
            template = "green"
            subtitle = "已确认生成，按钮已禁用"
            content = f"申请单 {application_no or '-'} 已开始生成。"
        else:
            template = "grey"
            subtitle = "本次生成已取消"
            content = "这张卡片已经处理完成，按钮已禁用。"
        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": template,
                "title": {"tag": "plain_text", "content": "生成证明文件"},
                "subtitle": {"tag": "plain_text", "content": subtitle},
            },
            "body": {
                "elements": [
                    {"tag": "markdown", "content": content},
                    {
                        "tag": "column_set",
                        "columns": [
                            GenerateProofCardFactory._disabled_column("确认生成"),
                            GenerateProofCardFactory._disabled_column("取消本次"),
                        ],
                    },
                ]
            },
        }

    @staticmethod
    def _metric_column(label: str, value: str) -> dict:
        return {
            "tag": "column",
            "width": "weighted",
            "weight": 1,
            "elements": [{"tag": "markdown", "content": f"**{label}**\n{value or '-'}"}],
        }

    @staticmethod
    def _field_column(label: str, value: str, is_filled: bool) -> dict:
        title = f"**{label}** <font color='green'>√</font>" if is_filled else f"**{label}**"
        return {
            "tag": "column",
            "width": "weighted",
            "weight": 1,
            "elements": [{"tag": "markdown", "content": f"{title}\n{value}"}],
        }

    @staticmethod
    def _field_rows(field_columns: list[dict]) -> list[dict]:
        rows: list[dict] = []
        for index in range(0, len(field_columns), 2):
            columns = field_columns[index:index + 2]
            if len(columns) == 1:
                columns.append({"tag": "column", "width": "weighted", "weight": 1, "elements": []})
            rows.append({"tag": "column_set", "columns": columns})
        return rows

    @staticmethod
    def _progress_block(filled_count: int, missing_count: int, progress_text: str) -> dict:
        return {
            "tag": "markdown",
            "content": (
                f"**完成度**  `{progress_text}`  "
                f"<font color='green'>已完成 {filled_count}</font>  "
                f"<font color='orange'>待补充 {missing_count}</font>"
            ),
        }

    @staticmethod
    def _action_column(text: str, button_type: str, action: str, session_id: int, application_id: int) -> dict:
        return {
            "tag": "column",
            "width": "weighted",
            "weight": 1,
            "elements": [
                {
                    "tag": "button",
                    "name": action,
                    "text": {"tag": "plain_text", "content": text},
                    "type": button_type,
                    "value": {"action": action, "session_id": session_id, "application_id": application_id},
                }
            ],
        }

    @staticmethod
    def _disabled_column(text: str) -> dict:
        return {
            "tag": "column",
            "width": "weighted",
            "weight": 1,
            "elements": [
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": text},
                    "type": "default",
                    "disabled": True,
                    "value": {"action": "noop"},
                }
            ],
        }
