# 分支策略与开发流程

## 分支结构

| 分支 | 用途 | 规则 |
| --- | --- | --- |
| `main` | 稳定版本，仅接受来自 `dev` 的 Pull Request | 受保护：禁止直接 push、禁止 force push |
| `dev` | 日常开发集成分支 | 可自由提交、推送 |

## 日常开发流程

```bash
# 1. 确保在 dev 分支并同步最新代码
git checkout dev
git pull

# 2. 开发、提交
git add -A
git commit -m "feat: 描述你的改动"

# 3. 推送 dev
git push

# 4. 在 GitHub 上发起 PR：dev → main，审查后合并
#    https://github.com/baiwsh/llm-bench/compare/main...dev

# 5. 合并后同步本地
git checkout main && git pull
git checkout dev && git merge main
```

## 提交信息规范

格式：`<类型>: <简要说明>`

- `feat` 新功能
- `fix` 问题修复
- `docs` 文档
- `refactor` 重构
- `perf` 性能优化
- `test` 测试相关
- `chore` 构建/工具/杂项

## 说明

- 本仓库为私有仓库，GitHub 免费版不支持服务端分支保护，因此 `main` 的保护通过本地 `pre-push` 钩子实现（随仓库配置，禁止直接推送到 main）。
- 紧急情况可用 `git push --no-verify` 绕过，但应在事后补齐 PR 记录。
- 若日后升级 GitHub Pro 或将仓库转为公开，可再开启服务端保护规则。
