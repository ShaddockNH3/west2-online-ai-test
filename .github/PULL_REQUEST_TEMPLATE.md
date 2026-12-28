# Pull Request

<!-- 感谢提交 Pull Request -->
## 自查 PR 结构

- [ ] PR 标题符合格式：`<type>(optional scope): <description>`
- [ ] PR 标题清晰描述改动意图
- [ ] 已在本地通过 `ruff` 与 `pytest` 校验
- [ ] （如有）已同步更新 `.env.example`、`sql/init.sql` 与 Alembic 迁移
- [ ] （如涉及）已在标题标注 `BREAKING CHANGE` 并在下文说明

## PR 类型

- [ ] `feat` 新特性
- [ ] `fix` 修复问题
- [ ] `refactor` 重构
- [ ] `perf` 性能优化
- [ ] `docs` 文档变更
- [ ] `test` 测试补充
- [ ] `ci` / `build` / `chore` 工程与依赖维护

## 本次改动与原因

<!-- 简要说明做了什么、为什么这么改 -->

## 自测结果

<!-- 贴出关键测试命令与输出摘要；涉及 SSE/WS/Docker 请说明验证方式 -->

## 关联 Issue（可选）

<!-- 例如：Fixes #123 -->

## 给 Reviewer 的提示（可选）
