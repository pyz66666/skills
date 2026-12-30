# 本机协作式写锁

参与者必须使用同一台机器、用户主目录和规范化项目根。数据库在 ~/.local/state/codex-multi-agent/，按根目录区分。只锁列出的具体文件，包含新增文件及重命名两端。避免目录操作、链接别名、全仓格式化和共享生成目录。无法枚举写入范围、无法运行脚本或不共享锁库时使用隔离或串行。已有持有者状态不明时不得绕过锁继续写。

从 Skill 目录执行，替换示例路径、任务和 Agent 编号。由 Leader 持有返回的 token，不写入仓库、对话报告或任务文件。

```sh
ROOT=/absolute/project
python3 scripts/lock_manager.py acquire --root "$ROOT" --agent dev1 --task T01 --file src/a.kt --file test/a.kt
python3 scripts/lock_manager.py status --root "$ROOT"
python3 scripts/lock_manager.py check --root "$ROOT" --agent dev1 --task T01 --token "$TOKEN"
python3 scripts/lock_manager.py renew --root "$ROOT" --agent dev1 --task T01 --token "$TOKEN"
python3 scripts/lock_manager.py release --root "$ROOT" --agent dev1 --task T01 --token "$TOKEN"
```

1. 每个工作单元一次申请完整集合。失败不占部分锁，改做独立任务。禁止持锁等待追加资源，需变更范围时先停写、核对差异、释放原批次再整体申请。
2. TOKEN 取自 acquire 返回值。派发前 check 核对获取时的内容摘要。Worker 必须在授权后重读当前文件，写入前复核最新内容。check 也会检出自己的修改，仅用于首次写入前。后续写入对比自己上次结果。外部编辑或检查失败时先停止并协调。
3. 默认租约 900 秒，可用 --ttl 秒数调整。长任务到期前 renew，并给 Worker 明确停止时间；续约需通知 Worker。租约到期停止写入，不自动移交。确认 Worker 停止写入且无遗留写进程，复核差异再 release。切勿仅因等待超时就释放。
4. 若原进程异常终止且 token 遗失，先核实原写入者及子进程确实停止，检查遗留差异，使用 status 的当前批次 id 恢复。无法确认时保持阻塞。

```sh
python3 scripts/lock_manager.py recover --root "$ROOT" --agent dev1 --task T01 --id "$ID" --confirm-stopped
```

SQLite 只保证申请和释放事务原子性。脚本无法拦截编辑器或不遵守协议的写入，摘要检查与实际写入之间仍有时间窗口。需要强隔离时避免共享写入。
