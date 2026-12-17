# 目标模型提示词模板路由表

在 Stage 4 生成最终提示词时，根据用户指定的目标模型加载对应模板规范：

| 模型 / 模板代号 | 模板来源 | 说明 |
| :--- | :--- | :--- |
| **K2** / Krea 2 | 读取全局 Skill：`../krea2-image-prompt-generator/SKILL.md` | 使用 10 段式英文自然语言模板 + `Overall impression` + `Constraints`，严格遵循 K2 写作与冲突检查规则。 |
| **MOSS** / moss | [moss.md](./moss.md) | 按 MOSS 提示词模板规范生成（首次使用前若未配置，请向用户收集模板并写入 `moss.md`）。 |

## 扩展新模板

当用户引入新的生图模型模板（如 Flux、SDXL、Midjourney、即梦等）时：
1. 在本目录新建 `<model-name>.md`，记录该模型的语言要求（中/英）、段落结构、标签/自然语言风格、长度预算与注意事项。
2. 在上方路由表中新增一行映射。
