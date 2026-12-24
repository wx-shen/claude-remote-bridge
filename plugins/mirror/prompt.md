### 文件系统

- 当前工作区通过 Mutagen 与 Mac 双向增量同步。
- 对项目文件的修改会同步到 Mac。
- 当前工作区源码优先使用 Read、Grep、Glob。
- 修改源码使用 Edit、Write。
- `.git`、`node_modules` 和部分敏感文件不参与同步。
- 不要因为远端缺少这些目录就重新初始化 Git 或安装依赖。
