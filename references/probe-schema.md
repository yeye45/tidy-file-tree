# 两轮数据约定

## 第一轮

主代理发布到状态目录下的 `probe/`。每个节点、每种产物只允许一份。文件名用唯一任务编号，节点由绝对路径标识。写入同目录临时文件后原子改名。子代理分片和历史快照放在 `probe/` 以外。不要混入上一轮未核对的归组或旧回答。保留所有仍有效的排除和 `skip`。

`probe_01.json` 记录边界。完整的文件夹或根层散件写 `whole`，无需另写清单。

```json
{"path":"D:/资料/项目甲","action":"whole","is_unit":"whole","actual":{"what":"工程源文件及配套资源"},"unit_why":"工程文件通过相对路径引用资源","confidence":"high","version":1}
```

容器示例用 `probe_02.json` 和 `units_02.json` 同时交付。`total_units` 只计已确认的单元，一个多路径单元计一次，子容器和未知项单列。`path` 是成员之一，`members` 为全部绑定路径。持久化时优先用绝对路径，以便移动时同步更新引用。

```json
{"path":"D:/资料/收件箱","action":"split","is_unit":"container","actual":{"what":"下载暂存"},"unit_why":"直接子项互相独立"}
```

```json
{"schema":2,"path":"D:/资料/收件箱","total_units":2,
 "confirmed_units":[{"path":"D:/资料/收件箱/a.part1.rar","members":["D:/资料/收件箱/a.part1.rar","D:/资料/收件箱/a.part2.rar"],
 "type":"分卷包","verified_by":"分卷编号和归档标识匹配","dependencies":["缺一卷无法解包"],"confidence":"high"}],
 "loose_files_as_units":["D:/资料/收件箱/说明.pdf"],
 "sub_containers":[{"path":"D:/资料/收件箱/待查"}],
 "uncertain":[{"path":"D:/资料/收件箱/未知.bin","reason":"尚不清楚是否为程序数据"}]}
```

- 只下钻的容器写 `enter` 和 `enter_children`。所有直接子项均需交代。子容器另发独立任务，未调查的内容不能算完成。
- `uncertain` 和兼容旧名 `unclear` 暂缓。`ask` 表示需要用户选择。`skip` 用于明确排除，会持续阻止该路径参与整理和执行预检。模型限制或证据不足不得写成 `skip`。旧 `keep`、`merge`、`rename` 可读取，新的边界调查不提前填写去向。
- `actual.what`、`type`、`verified_by`、`guess`、`evidence`、`dependencies`、`reason`、`confidence` 和 `version` 等依据随单元交接。只写授权范围内的简短事实。`unitId` 由规范化成员路径确定，成员路径改变后重新导出。证据改变会更新版本并使旧回答失效。

## 第二轮

`decisions <根> --round-two` 输出全局单元索引 `units`、去向问题 `questions`、候选 `zones`、偏好 `preferences`、用户待定项 `userDecisions` 和冲突 `conflicts`。按 [第二轮模板](grouping-task.md) 回填关系和去向。没有显式归组时，已标明边界的单元独立出题。

兼容 `group_02.json`。可使用绝对路径、相对本节点的路径或 `{"unitId":"导出的完整 ID"}`。一个跨目录组只声明一次，保留每个成员的原节点。显式 S3 的 `groups`、`solo_units` 和 `uncertain` 要逐项覆盖清单。只给计数的旧产物无法证明逐项完整。多路径强依赖在第一轮用 `members`，旧组可用 `keep_together: true`。分散的绑定成员不得单独移动或改名。

```json
{"path":"D:/资料/收件箱","groups":[{"name":"交付文档","units":["D:/资料/收件箱/说明.pdf","D:/资料/其他/附录.pdf"],"relation":"theme","why":"同一项目编号"}],"solo_units":["D:/资料/收件箱/a.part1.rar"],"uncertain":[]}
```

显式归组调整后重新导出以获得新的问题标识。建议在新任务中直接用 `planningGroup` 记录跨目录关系，避免为归组单独发起一轮判断。
