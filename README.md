# ProofDesk

ProofDesk 是一个基于 FastAPI + SQLite + 飞书 App Bot + DeepSeek 的“证明开具数字员工”后端项目。

## 已实现的正式 MVP 范围

- 证明类型管理
- 证明模板管理与标准占位符扫描
- 证明申请单状态流转
- 飞书长连接消息事件接入
- 飞书长连接卡片交互接入
- DeepSeek 意图识别 / 信息抽取 / 补问文案
- Word 模板填充
- PDF 转换
- ZIP 导出与飞书文件回传

## 启动

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

## 飞书接入方式

- 消息事件: 官方长连接
- 卡片交互: 官方长连接 `card.action.trigger`
- HTTP `POST /api/v1/feishu/card-actions` 仅保留为兼容兜底入口

## 关键配置

- `FEISHU_APP_ID`
- `FEISHU_APP_SECRET`
- `FEISHU_ENABLE_LONG_CONNECTION=true`
- `DEEPSEEK_API_KEY`

## 部署注意事项

- 文档 PDF 转换统一依赖 LibreOffice，请在运行环境安装 `soffice`/`libreoffice`
- 当前实现以飞书长连接为主，不依赖消息事件公网回调
