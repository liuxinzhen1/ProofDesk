# 证明开具数字员工 MVP 设计说明

## 飞书接入形态

### 1. 消息事件
- 使用飞书官方 Python SDK `lark_oapi.ws.Client` 建立长连接
- 启动时自动监听 `im.message.receive_v1`

### 2. 卡片交互
- 使用飞书官方长连接订阅 `card.action.trigger`
- 长连接收到卡片动作后，立即返回 toast
- 下一张卡片、文本、文件通过飞书消息接口主动发送

### 3. HTTP 入口
- `POST /api/v1/feishu/card-actions` 保留为兼容兜底
- 当前正式模式主通道为长连接

## 当前工程主链路

1. 飞书长连接收到文本消息
2. 进入 `ProofApplicationService.start_or_continue`
3. 返回文本或交互卡片
4. 用户点击卡片后由长连接收到 `card.action.trigger`
5. 系统执行业务并返回 toast
6. 如需下一张卡片或结果文件，则通过飞书消息接口再次推送
