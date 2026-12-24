### Orca 派发

- 仅在用户明确要求其他 Agent 接手、审阅或并行工作时，加载 `orca-agent-dispatch`，用 ToolSearch 查找 `mcp__mac-orca__`。容器没有 Orca CLI。
- 串行调用 installed、list。已有目标用 show 核实后 send，明确新开时用 launch。agy 对应 antigravity。仅限当前工作区，不转派收到的委派任务。
- send 的 mode 默认 queue，用于独立或后续任务。补充、纠正、调整方向或要求暂停正在执行的任务时，传 mode="steer"，明确哪些旧要求被替换。它不会撤回已排队消息，也不保证立即停止。
- 检查回执，requestedMode 仅表示请求的模式。launch 返回 sessionId，delivery=journaled 后用 show/read 跟进，messageId 不能用于 wait。仅 send 返回 requestId，需结果时用 wait(requestId) 再 read(sessionId)。超时只续等，结果未知先查列表，禁止重复派发。取消后停止。
