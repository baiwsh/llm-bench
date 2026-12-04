# LLM API 请求测试程序 — 使用说明

## 一、功能简介

一款基于 Python 的 LLM API 基准测试工具，核心特性：

| 特性 | 说明 |
|------|------|
| **多提示词循环** | 支持逐条写提示词、从文件加载（单行/块模式）、JSON 文件导入 |
| **多 API Key 随机轮询** | 每次请求自动随机选取一个 Key，报告统计使用分布 |
| **版本控制** | 内置版本号（V3.3），`-V/--version` 快速查看 |
| **请求历史上下文** | 支持全局上下文（`--context-file`）、JSON 文件级 `context`、条目级 `history`，模拟多轮对话场景压测 |
| **串行执行** | 等上一个请求响应完毕后，才发下一个 |
| **首字延迟 (TTFT)** | 流式模式精准测量从请求到首个 token 的时间 |
| **完整 Token 统计** | 输入/输出/总 token 消耗（优先解析流式 usage，失败自动 fallback） |
| **性能指标** | 平均响应速度（tok/s）、每 token 耗时（ms/token） |
| **多报告导出** | Markdown 汇总报告 + CSV 原始数据，可直接导入 Excel / Pandas |
| **HTML 可视化报告** | 完全自包含的单文件 HTML（内联样式 + 内联 SVG 耗时堆叠图，零外部依赖，内网可用），指标卡片 + 可折叠回复详情 |

## 二、安装依赖

```bash
pip install openai    # 非流式请求和 Token 统计需要
# 若未安装 openai SDK，程序会自动降级为 urllib HTTP 请求（仅非流式）
```

## 三、快速开始

### 基础用法 — 一行命令跑起来

```cmd
python llm_bench.py ^
  --api-key "sk_key1,sk_key2,sk_key3" ^
  --base-url http://192.168.10.34:9999/v1 ^
  --model njet_ai_gw_9999 ^
  --prompt "你好" ^
  --prompt "用Python写快速排序" ^
  --rounds 3
```

### 帮助信息

```cmd
python llm_bench.py --help
```

## 四、参数详解

| 参数 | 简写 | 类型 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--api-key` / `-k` | - | 字符串（可多次） | 无 | API Key。**支持逗号分隔**，也支持多次出现。与 `--key-file` 合并去重 |
| `--key-file` | - | 文件路径 | 无 | API Key 文件路径，每行一个。自动跳过空行和 `#` 注释 |
| `--base-url` / `-u` | - | 字符串 | `https://api.openai.com/v1` | LLM API 的 Base URL（需含 `/v1`） |
| `--model` / `-m` | - | 字符串 | `gpt-4` | 要测试的模型名称 |
| `--prompt` / `-p` | - | 字符串（可多次） | 无 | 一条提示词，可以写多次 |
| `--prompt-file` | - | 文件路径 | 无 | 提示词文件，每行一条（默认单行模式） |
| `--prompt-blocks` | - | 标志位 | 关闭 | **块模式**：以空行分隔多条提示词，支持单条提示词包含多行文本（代码块、JSON、结构化指令等） |
| `--json-prompts` | - | 文件路径 | 无 | JSON 文件，格式：`{"prompts": ["...", "..."]}`；支持条目级 `history` 与文件级 `context`（见下文） |
| `--context-file` | - | 文件路径 | 无 | 全局历史上下文 JSON 文件，格式：`{"messages": [...]}`，拼接到每次请求的 messages 最前 |
| `--rounds` / `-r` | - | 整数 | 1 | 每个提示词循环测试的轮数 |
| `--report` | - | 文件路径 | `llm_report.md` | Markdown 报告输出路径 |
| `--csv` | - | 文件路径 | `llm_data.csv` | CSV 原始数据输出路径 |
| `--html` | - | 文件路径 | `llm_report.html` | HTML 可视化报告输出路径（完全自包含单文件，无外部资源） |
| `--timeout` | - | 浮点数 | 600.0 | 单次请求超时秒数（大模型 TTFT 高时建议加大） |
| `--interval` | - | 浮点数 | 1.0 | 相邻两次请求之间的间隔秒数，设为 0 表示无间隔（最后一次请求后不等待） |
| `-V`, `--version` | - | 标志位 | 无 | 显示版本号（当前 V3.3）并退出 |

### API Key 来源优先级

```
--key-file 文件 → --api-key 逗号分隔 → --api-key 多次出现
                    （全部合并，自动去重，保持顺序）
```

## 五、输入文件格式

### 1. API Key 文件（`keys.txt`）

每行一个 Key。支持空行和 `#` 注释：

```text
# 生产环境 key
sk_a1b2...c3d4

# 测试环境 key（跳过这行）
sk_e5f6...g7h8
sk_i9j0...k1l2
```

### 2. 提示词文件（`prompts.txt`）

#### 单行模式（默认）
每行一条 Prompt：

```text
你好，请做自我介绍。
用Python写一个快速排序算法。
解释量子计算的原理，适合高中生理解。
```

运行方式：
```cmd
python llm_bench.py --prompt-file prompts.txt ...
```

#### 块模式（`--prompt-blocks`）
以**空行**作为提示词分隔符，支持单条提示词内部包含换行。适用于：
- 带代码块的指令
- 结构化 JSON/YAML 模板
- 多轮对话指令集
- 复杂角色扮演设定

运行方式：
```cmd
python llm_bench.py --prompt-blocks --prompt-file prompts.txt ...
```

**文件示例：**

```text
你好，请做自我介绍。


你是资深程序员，请帮我完成以下任务：
1. 分析给定代码的性能瓶颈
2. 给出优化建议
3. 提供重构后的代码片段

注意使用 Python 语法。


解释量子计算的原理，适合高中生理解。请包含：
- 什么是叠加态
- 什么是纠缠
- 为什么量子计算机更快
```

**解析结果：**

| 序号 | 提示词内容（摘要） |
|------|-------------------|
| 1 | `你好，请做自我介绍。` |
| 2 | `你是资深程序员，请帮我完成以下任务：\n1. 分析给定代码的性能瓶颈\n2. 给出优化建议\n3. 提供重构后的代码片段\n\n注意使用 Python 语法。` |
| 3 | `解释量子计算的原理，适合高中生理解。请包含：\n- 什么是叠加态\n- 什么是纠缠\n- 为什么量子计算机更快` |

**注意事项：**
- 块与块之间必须至少有一个**空行**作为分隔
- 块内的首尾空行和多余空格会被自动 trim 掉（`strip()`）
- 块内部的缩进、换行符 `\n` 会原样保留并发送给模型
- 文件末尾的连续空行不会被当作额外提示词


### 3. JSON 提示词文件（`prompts.json`）

**基础格式（向后兼容）：**

```json
{
  "prompts": [
    "你好，请做自我介绍。",
    "用Python写一个快速排序算法。"
  ]
}
```

**扩展格式（V3.1 新增）— 携带历史上下文：**

- 顶层可选字段 `"context"`：消息列表，作为该文件内**所有提示词共享**的上下文
- `prompts` 条目可以是对象 `{"prompt": "...", "history": [...]}`，`history` 为该条提示词**专属**的历史上下文
- 消息 role 仅允许 `system` / `user` / `assistant`，非法条目会被警告并跳过
- 若同时使用 `--context-file`，最终 messages 拼接顺序为：
  **全局 context（--context-file） → 文件级 context → 条目级 history → 当前 user prompt**

```json
{
  "context": [
    {"role": "system", "content": "你是一位资深后端工程师，回答简洁专业。"}
  ],
  "prompts": [
    "用一句话介绍你自己。",
    {
      "prompt": "它有什么优缺点？",
      "history": [
        {"role": "user", "content": "什么是 Redis？"},
        {"role": "assistant", "content": "Redis 是一个开源的内存键值数据库，支持字符串、哈希、列表、集合等数据结构，常用作缓存、消息队列和分布式锁。"}
      ]
    }
  ]
}
```

配合全局上下文使用：

```cmd
python llm_bench.py ^
  --api-key "sk_xxx" ^
  --context-file context.example.json ^
  --json-prompts prompts_with_history.example.json
```

其中 `--context-file` 的全局上下文格式：

```json
{
  "messages": [
    {"role": "user", "content": "什么是 NGINX？"},
    {"role": "assistant", "content": "NGINX 是一款高性能的开源 Web 服务器，也常用作反向代理、负载均衡器和 HTTP 缓存。"}
  ]
}
```

文件不存在或格式非法时仅打印警告并忽略，不会中断测试。工作区附带示例文件 `context.example.json` 与 `prompts_with_history.example.json` 可参考。

## 六、使用场景示例

### 场景 1：命令行直接测试几个问题

```cmd
python llm_bench.py ^
  --api-key "sk_xxx,sk_yyy" ^
  --base-url http://192.168.10.34:9999/v1 ^
  --model njet_ai_gw_9999 ^
  --prompt "你好" ^
  --prompt "写一首诗" ^
  --rounds 2
```

### 场景 2：大批量测试 — 文件加载提示词 + Key

```cmd
python llm_bench.py ^
  --key-file keys.txt ^
  --base-url http://192.168.10.34:9999/v1 ^
  --model njet_ai_gw_9999 ^
  --prompt-file prompts.txt ^
  --rounds 5 ^
  --report result_5rounds.md ^
  --csv result_5rounds.csv ^
  --timeout 600
```

### 场景 3：混合模式 — 文件 Key + 命令行额外 Key

```cmd
python llm_bench.py ^
  --key-file keys.txt ^
  --api-key "***,***" ^
  --base-url http://192.168.10.34:9999/v1 ^
  --model njet_ai_gw_9999 ^
  --prompt-file prompts.txt ^
  --rounds 3
```

### 场景 5：复杂指令测试 — 块模式加载多行提示词

当提示词包含代码块、JSON 模板或结构化指令时，使用 `--prompt-blocks` 保留原始换行：

```cmd
python llm_bench.py ^
  --key-file keys.txt ^
  --base-url http://192.168.10.34:9999/v1 ^
  --model njet_ai_gw_9999 ^
  --prompt-blocks ^
  --prompt-file complex_prompts.txt ^
  --rounds 2
```

**`complex_prompts.txt` 示例：**
```text
你是资深 Python 工程师。请分析以下代码的性能问题并给出优化建议：

def merge_sort(arr):
    if len(arr) <= 1:
        return arr
    mid = len(arr) // 2
    left = merge_sort(arr[:mid])
    right = merge_sort(arr[mid:])
    return merge(left, right)

请从时间复杂度和空间复杂度角度分析。


你是一个 AI 助手，请将以下 JSON 数据转换为 Markdown 表格：

{
  "name": "张三",
  "age": 28,
  "role": "工程师"
}

直接输出表格即可，不要其他解释。


请扮演一位历史老师，用通俗的语言向中学生介绍：
- 秦始皇统一六国的过程
- 郡县制的意义
- 对后世的影响

要求语气亲切，多用比喻。
```

**效果：** 3 条复杂提示词会被完整保留格式发送给模型，每条块内的换行、缩进均不丢失。

### 场景 4：高延迟模型 — 加大超时

```cmd
python llm_bench.py ^
  --api-key "sk_abc" ^
  --base-url http://10.0.0.1:8000/v1 ^
  --model mistral-large ^
  --prompt-file big_prompts.txt ^
  --rounds 1 ^
  --timeout 1200
```

## 七、运行过程输出

测试进行时，命令行会实时打印进度：

```
[1/9] (轮 1) 你好...                                  ✅ TTFT=38500ms  Total=42300ms  Key=sk_b33f...e3fe
[2/9] (轮 1) 用Python写快速排序...                     ✅ TTFT=29100ms  Total=37600ms  Key=sk_0e63...6800
[3/9] (轮 1) 解释量子计算...                           ❌ Rate limit exceeded  Key=sk_c3e1...caaa

============================================================
  测试完成！概览
============================================================
  总请求: 9    成功: 7    失败: 2
  成功率: 77.8%
  平均耗时: 40500ms  |  首字延迟: 35600ms
  平均响应速度: 2.15 tok/s
  平均每token耗时: 465.20 ms/token
============================================================

Markdown 报告已保存: E:\Test\AI\llm_report.md
CSV 原始数据已保存: E:\Test\AI\llm_data.csv
```

## 八、输出报告内容

### Markdown 报告结构

```
# LLM API 测试报告
- 生成时间 / 测试时长

## 概览
| 总请求数 | ... |
| 成功率   | ...% |
| 平均首字延迟(TTFT) | ... ms |
| 平均响应速度    | ... tok/s |
| 平均每token耗时 | ... ms/token |

### API Key 使用统计          ← 多 Key 场景自动显示
| Key（脱敏） | 使用次数 | 占比 |
| sk_xxx...   | 45       | 33.3%|

### Token 统计
| 总消耗 token | ... |

## 各模型统计
（按模型分组，展示请求数、成功率、耗时范围、token 均值）

## 逐条详情
| # | 模型 | API Key | 状态 | 上下文 | TTFT(ms) | 总耗时(ms) | 输入token | 输出token | 响应速度(tok/s) | 每token耗时(ms) |
```

> `上下文` 列显示本次请求附带的历史消息条数（全局 context + 文件 context + 条目 history），无上下文时显示 `-`。

### CSV 原始数据字段

| 列名 | 说明 |
|------|------|
| `index` | 请求序号（从 1 开始） |
| `prompt` | 提示词原文 |
| `model` | 模型名称 |
| `api_key_used` | 本次使用的 Key（脱敏） |
| `status` | success / error |
| `error_msg` | 错误信息 |
| `ttft_ms` | 首字延迟（毫秒） |
| `total_ms` | 总耗时（毫秒） |
| `input_tokens` | 输入 token 数 |
| `output_tokens` | 输出 token 数 |
| `total_tokens` | 总 token 数 |
| `response` | 模型回复内容 |
| `timestamp` | 请求时间戳 |
| `history_count` | 本次请求附带的历史上下文消息条数（无上下文为 0） |
| `response_speed_tok_s` | 响应速度（tok/s） |
| `cost_per_token_ms` | 每 token 耗时（ms） |

### HTML 可视化报告

与 Markdown 报告同步生成（默认 `llm_report.html`，可用 `--html` 修改路径），内容与 Markdown 版信息对齐，额外提供可视化呈现：

- **页头**：报告标题、生成时间、测试时长、模型、Base URL、API Key 数量
- **概览**：卡片式指标布局（总请求数、成功/失败/超时、成功率、平均 TTFT、平均/最小/最大耗时、平均响应速度、平均每 token 耗时）
- **逐请求耗时对比图**：内联 SVG 堆叠条形图，每个请求一根条，区分「首字延迟 TTFT」与「生成耗时」两段，失败请求以红色标出，悬停可查看数值
- **逐条详情表**：状态 success/error 颜色区分，`上下文` 列显示附带的历史消息条数（无上下文为 `-`）；每条记录可折叠展开查看完整模型回复（等宽字体、保留换行，默认收起）
- **完全自包含**：内联 `<style>` 与内联 SVG，不加载任何外部 JS/CSS 资源，内网环境直接双击即可打开；所有动态内容均经 HTML 转义，防止提示词/回复中的标记注入

## 九、指标说明

| 指标 | 计算公式 | 含义 |
|------|----------|------|
| **TTFT** (Time To First Token) | `首次token时刻 - 请求发送时刻` | 用户感知到的"等待时间"，越小越好 |
| **总耗时** | `请求结束时刻 - 请求发送时刻` | 从发请求到完整收完的总时间 |
| **响应速度** | `输出token数 ÷ (总耗时ms / 1000)` | 模型生成 Token 的速度，越大越好（tok/s） |
| **每token耗时** | `总耗时ms ÷ 总token数` | 生成单个 token 的平均开销，越小越好 |

## 十、注意事项

1. **串行执行**：程序一次只发一个请求，等上一个响应完才发下一个。这是为了精确测量每个请求的独立性能。
2. **请求间隔**：默认相邻两次请求之间暂停 1 秒，以避免过于密集触发限流。可用 `--interval` 调整（单位秒，浮点数），设为 `--interval 0` 表示无间隔；最后一次请求之后不会再等待。
3. **Token 统计策略**：优先从流式响应的最后一个 chunk 中提取 `usage`（无额外请求开销）；若接口不返回，则自动发一次非流式请求获取准确值。
4. **高 TTFT 模型**：部分模型的 TTFT 可达 30-60 秒，建议将 `--timeout` 设到 600 秒或更高。
5. **Key 安全**：报告中 Key 均脱敏显示（前 8 位 + 后 4 位），不会泄露完整密钥。
