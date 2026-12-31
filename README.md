# Skills · 个人工具库

10 个技能 · 6 个功能分类 · 1 份 **仅限 Codex** 的全局配置

## 一键安装到 Codex

1. 安装 Python 3.10 或更高版本。在 GitHub 点击 **Code → Download ZIP**，完整解压到较短的本地路径。
2. Windows 双击根目录的 **install.cmd**。macOS / Linux 在解压目录执行 `python3 -I install.py`。只装技能可运行 `python -I install.py --skills-only`。
3. 看到 Verified 或 Already up to date 后，新建 Codex 会话。PPT 模板文件较多，首次解压可能需要几分钟。

默认安装到当前用户的 `~/.codex/skills/` 和 `~/.codex/AGENTS.md`，设置了 CODEX_HOME 时以该目录为准。不需要管理员权限。安装过程离线运行，不修改 Gemini、模型、Hook 或系统设置。

## 按功能查找

| 分类 | 技能 | 用途 |
| --- | --- | --- |
| [图片提示词](skills/image-prompts/) | [image-prompt-designer](skills/image-prompts/image-prompt-designer/SKILL.md) | 从角色和场景生成中文概念稿，对接模型模板 |
| 图片提示词 | [krea2-image-prompt-generator](skills/image-prompts/krea2-image-prompt-generator/SKILL.md) | Krea 2 结构化提示词与本地图册 |
| [图像工作流](skills/image-workflows/) | [comfyui](skills/image-workflows/comfyui/SKILL.md) | 查询模型、运行本地工作流和放大图像 |
| [品牌与界面](skills/design/) | [brand-guidelines](skills/design/brand-guidelines/SKILL.md) | 应用 Anthropic 品牌配色和字体 |
| 品牌与界面 | [frontend-design](skills/design/frontend-design/SKILL.md) | 设计网页和应用界面 |
| [演示文稿](skills/presentations/) | [ppt-master](skills/presentations/ppt-master/) | 生成和编辑 PPTX、复刻页面、应用模板 |
| [开发与工程](skills/dev/) | [context-engineering](skills/dev/context-engineering/SKILL.md) | 分层维护项目上下文，按需定位代码 |
| 开发与工程 | [spec-driven-development](skills/dev/spec-driven-development/SKILL.md) | 制定项目规格、拆解任务并逐项验收 |
| 开发与工程 | [multi-agent](skills/dev/multi-agent/SKILL.md) | 协调多智能体分工、文件写锁和集成验证 |
| [学习与总结](skills/learning/) | [video-summary](skills/learning/video-summary/SKILL.md) | 跨平台视频抓取与总结（学习/英语/知识/观点四类），输出单文件 HTML |

## 仅限 Codex · [默认工作方式](codex/AGENTS.md)

全局指令让 Codex 自主选择方案、持续执行、纠错并验证结果。保留本机审批规则，按需调用 Antigravity。其他电脑没有该工具时由 Codex 完成可独立处理的工作。此配置不会打开客户端的 ∞ 开关。已有 AGENTS.override.md 或项目指令可能影响实际行为。

## 更新与恢复

重新下载最新版或在干净的仓库中执行 `git pull --ff-only`，再运行安装器。文件相同则跳过。有差异时会列出变更，输入 y 后整项备份并替换，不自动合并本地修改。需要保留自定义规则时先比较内容。仅处理上表技能和所选全局指令。

备份位于 Codex 主目录下的 `skills-sync-backups/<编号>`。在包根目录执行 `python -I install.py --restore 编号` 可还原该次更新前的状态，编号使用安装时显示的 Backup ID。恢复时当前版本也会备份。请将个人收藏另存到技能目录外。

## 依赖与来源

- 安装器只部署文件。ComfyUI 需自行安装服务、节点和模型。COMFYUI_ROOT 默认为用户目录下的 ComfyUI，COMFYUI_URL 默认为 http://127.0.0.1:8188 。工作流中的个人提示词已清空，请填写自己的内容。
- KREA_GALLERY 可指定图册目录，默认使用用户目录下的 Pictures/Krea。预设和收藏仅保留空模板。MOSS 模板需另行配置。
- PPT Master 7.0.0 来自 [Hugo He 的固定版本](https://github.com/hugohe3/ppt-master/tree/956771fd2206b4ee111d7d2adac6555627f965d8/skills/ppt-master)，以 ZIP 保存，安装时自动解压。使用前按其中的 requirements.txt 和 SKILL.md 配置依赖。
- 两项设计技能源自 Anthropic，许可证随各技能提供。发行文件使用 manifest.json 中的 SHA-256 校验，修改源码后需同步更新清单。
