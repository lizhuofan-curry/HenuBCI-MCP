# 交付判断和配对恢复

用户问“我现在能做什么”时，调用 `get_delivery_plan`。先给出任务编号、轮次、修订号、可验收版本，再列建议。closed 表示本轮已结束或撤销，refresh_roster 表示名单待同步，wait 表示暂时没有建议动作。不要自动生成草稿或重开任务。

涉及提交、重交、验收、调整分工时，重新查看 get_task_actions。轮次、名单、修订号或目标版本变化时停止沿用旧预览。验收只选本人明确指定的待验收版本。回执为 done 后再查任务状态，核实本轮是否自动完成。

## 原生表单

先在原服务查询 `get_confirmation_status`。DSH 专用插件的工具名前加 `henubci_inline_`。反重力 ACP 由本人使用 `/henubci-status` 或 `/henubci-disconnect`。若缺少该工具，按该服务提供的能力处理。busy 时等待现有请求结束。formSupported 只说明客户端声明了表单能力。已配对且范围符合时直接复用，不延长有效期。只有本人要求时才用 `disconnect_confirmation_client` 断开本会话，断开不撤销草稿。

遇到 unverified_receipt、pair_expired、超时或窗口关闭，按原编号查 get_operation_status。操作不明时不重复生成、不代为补交。若仍为 pending，让本人选择是否继续核对同一份草稿。如果状态已经是 declined，停止该操作。
