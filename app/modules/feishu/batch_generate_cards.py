class BatchGenerateProofCardFactory:
    @staticmethod
    def workbench_card(
        session_id: int,
        batch,
        proof_types: list[dict],
        selected_proof_type_id: int | None,
        templates: list,
        selected_template_id: int | None,
        proof_type_name: str,
        template_name: str,
        image_keys: list[str] | None = None,
        current_page: int = 0,
        items: list | None = None,
        ask_text: str = "",
    ) -> dict:
        proof_type_options = [{"text": {"tag": "plain_text", "content": item["name"]}, "value": str(item["id"])} for item in proof_types]
        template_options = [{"text": {"tag": "plain_text", "content": item.name}, "value": str(item.id)} for item in templates]
        image_keys = image_keys or []
        items = items or []
        current_page = max(0, min(current_page, len(image_keys) - 1)) if image_keys else 0
        ready_count = sum(1 for item in items if item.status == "READY")
        missing_count = sum(1 for item in items if item.status == "MISSING")
        can_confirm = len(items) > 0 and missing_count == 0

        elements = [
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
                                "value": {"action": "batch_generate_choose_type", "session_id": session_id},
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
                                "value": {"action": "batch_generate_choose_template", "session_id": session_id},
                            }
                        ],
                    },
                ],
            },
        ]

        if image_keys:
            elements.extend(
                [
                    {"tag": "markdown", "content": f"**模板预览**  第 {current_page + 1}/{len(image_keys)} 页"},
                    {"tag": "img", "img_key": image_keys[current_page], "alt": {"tag": "plain_text", "content": "模板预览"}},
                ]
            )
            if len(image_keys) > 1:
                elements.append(
                    {
                        "tag": "column_set",
                        "columns": [
                            BatchGenerateProofCardFactory._button_column("上一页", "default", "batch_generate_preview_page", session_id, {"page_index": current_page - 1}, current_page <= 0),
                            BatchGenerateProofCardFactory._button_column("下一页", "default", "batch_generate_preview_page", session_id, {"page_index": current_page + 1}, current_page >= len(image_keys) - 1),
                        ],
                    }
                )
        else:
            pass

        elements.extend(
            [
                {"tag": "hr"},
                {
                    "tag": "markdown",
                    "content": (
                        f"**识别结果**  共 `{len(items)}` 条 "
                        f"<font color='green'>可生成 {ready_count}</font>  "
                        f"<font color='orange'>待补充 {missing_count}</font>"
                    ),
                },
            ]
        )

        if not items:
            elements.append({"tag": "markdown", "content": "> 暂无识别结果。发送文字、截图，或上传已修正的 xlsx。"})
        elif missing_count:
            elements.append({"tag": "markdown", "content": f"> 有 {missing_count} 条记录缺少变量，请下载 Excel 查看并补充。"})

        elements.extend(
            [
                {"tag": "hr"},
                {
                    "tag": "column_set",
                    "columns": [
                        BatchGenerateProofCardFactory._button_column("确认生成", "primary", "batch_generate_confirm", session_id, disabled=not can_confirm),
                        BatchGenerateProofCardFactory._button_column("下载识别 Excel", "default", "batch_generate_download_excel", session_id),
                        BatchGenerateProofCardFactory._button_column("取消本次", "danger", "batch_generate_cancel", session_id),
                        {"tag": "column", "width": "weighted", "weight": 1, "elements": []},
                    ],
                },
            ]
        )

        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": "green",
                "title": {"tag": "plain_text", "content": "批量生成证明文件"},
                "subtitle": {"tag": "plain_text", "content": "同一模板下识别多条信息，确认后批量生成"},
            },
            "body": {"elements": elements},
        }

    @staticmethod
    def processed_card(batch_no: str, status: str = "confirmed") -> dict:
        if status == "cancelled":
            header_template = "grey"
            title = "批量生成已取消"
            subtitle = "本次流程已结束"
            body_text = "本次批量生成流程已取消，已识别的数据不会继续生成文件。"
        else:
            header_template = "green"
            title = "批量生成证明文件"
            subtitle = "已开始生成"
            body_text = f"批次 `{batch_no or '-'}` 已开始处理，请等待结果回传。"
        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": header_template,
                "title": {"tag": "plain_text", "content": title},
                "subtitle": {"tag": "plain_text", "content": subtitle},
            },
            "body": {"elements": [{"tag": "markdown", "content": body_text}]},
        }

    @staticmethod
    def progress_card(batch, items: list | None = None) -> dict:
        items = items or []
        total_count = len(items) or getattr(batch, "total_count", 0)
        completed_count = sum(1 for item in items if getattr(item, "status", "") == "COMPLETED")
        failed_count = sum(1 for item in items if getattr(item, "status", "") == "FAILED")
        generating_items = [item for item in items if getattr(item, "status", "") == "GENERATING"]
        pending_count = sum(1 for item in items if getattr(item, "status", "") in {"READY", "MISSING", "SKIPPED"})
        processed_count = completed_count + failed_count
        progress_percent = int(processed_count * 100 / total_count) if total_count else 0
        status = getattr(batch, "status", "")
        is_done = status in {"COMPLETED", "PARTIAL_FAILED", "FAILED"}
        current_names = [getattr(item, "document_name", "") for item in generating_items[:2] if getattr(item, "document_name", "")]
        header_template = "green" if is_done and failed_count == 0 else "red" if status in {"FAILED", "PARTIAL_FAILED"} else "blue"
        title = "批量生成完成" if is_done and failed_count == 0 else "批量生成部分失败" if status == "PARTIAL_FAILED" else "批量生成中"
        status_line = "已完成" if is_done else "正在生成"

        elements = [
            {"tag": "markdown", "content": f"**批次** `{getattr(batch, 'batch_no', '-')}`  {status_line}"},
            {"tag": "markdown", "content": f"**进度** {processed_count}/{total_count}，{progress_percent}%"},
            {
                "tag": "column_set",
                "columns": [
                    BatchGenerateProofCardFactory._metric_column("总数", str(total_count)),
                    BatchGenerateProofCardFactory._metric_column("已完成", str(completed_count)),
                    BatchGenerateProofCardFactory._metric_column("生成中", str(len(generating_items))),
                    BatchGenerateProofCardFactory._metric_column("失败", str(failed_count)),
                ],
            },
        ]
        if pending_count and not is_done:
            elements.append({"tag": "markdown", "content": f"> 排队中：{pending_count} 条"})
        if current_names:
            elements.append({"tag": "markdown", "content": f"> 当前处理：{'、'.join(current_names)}"})
        if is_done:
            elements.append({"tag": "markdown", "content": "> 结果文件生成后会自动发送。"})

        return {
            "schema": "2.0",
            "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {
                "template": header_template,
                "title": {"tag": "plain_text", "content": title},
                "subtitle": {"tag": "plain_text", "content": "批量生成证明文件"},
            },
            "body": {"elements": elements},
        }

    @staticmethod
    def _metric_column(label: str, value: str) -> dict:
        return {"tag": "column", "width": "weighted", "weight": 1, "elements": [{"tag": "markdown", "content": f"**{label}**\n{value or '-'}"}]}

    @staticmethod
    def _item_rows(items: list) -> list[dict]:
        rows = []
        for item in items:
            data = getattr(item, "data_json", "{}")
            name = getattr(item, "document_name", "") or "-"
            missing = getattr(item, "missing_fields_json", "[]") or "[]"
            error = getattr(item, "error_message", "") or ""
            rows.append(
                {
                    "tag": "markdown",
                    "content": f"`{getattr(item, 'row_no', '-')}` **{name}**  `{getattr(item, 'status', '-')}`\n缺失字段：{missing} {error}",
                }
            )
        return rows

    @staticmethod
    def _button_column(text: str, button_type: str, action: str, session_id: int, extra: dict | None = None, disabled: bool = False) -> dict:
        value = {"action": action, "session_id": session_id}
        value.update(extra or {})
        return {
            "tag": "column",
            "width": "auto",
            "elements": [{"tag": "button", "text": {"tag": "plain_text", "content": text}, "type": button_type, "disabled": disabled, "value": value}],
        }
