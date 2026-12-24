### 构建与测试

- 项目的依赖和开发工具可能仅安装在 Mac。
- 用 ToolSearch 查找 `mcp__mac-check__`。先确认本地同步，再按需使用 typecheck、test、build。package 是包目录相对路径，test 可传包内相对文件 file。操作须 Mac 确认，串行执行，调用 result 核实退出码和输出，running 时不要重复启动。项目脚本具有本机权限，未获授权或项目不可信时不要执行。
- 缺少对应执行能力时，明确说明尚未完成验证。
- 不得将静态分析结果描述为测试通过。
