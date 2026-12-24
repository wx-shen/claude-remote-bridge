---
name: orca-agent-dispatch
description: 用户要求让 Codex、OpenCode、agy 审阅、接手、新开或复用 Orca 会话时使用。
---
仅经 ToolSearch 查找 mcp__mac-orca__ 工具。只讨论能力时不派发。禁止循环转派、跨工作区、向自己派发，禁止在容器安装 Orca 或直接启动其他 Agent。
串行调用 installed 和 list。已有会话先 show 再 send(sessionId,prompt,mode)，明确新开时用 launch(agent,prompt)，agy 为 antigravity。任务限 900 字，写明范围和权限。发送前需用户明确要求，Mac 会弹窗确认。
独立或后续任务用 queue（默认）。补充当前轮、纠正旧要求、改变方向或要求暂停时用 steer，明确替代哪些内容。steer 请求立即送入当前轮，不会撤销已排队的消息，也不能强制停止命令。requestedMode 仅表示请求模式，不能据此宣称已经生效。失败时不要自动改用 queue 重发。
launch 返回 sessionId，delivery=journaled 后用 show/read 跟进，messageId 不能用于 wait。仅 send 返回 requestId，需结果时用 wait(requestId)。timed_out 继续等待，done 核对 outcome 后 read(sessionId)。read 是最新回复，需核对对应任务。取消、结果未知或工具不可用时停止并报告，禁止重复派发。
