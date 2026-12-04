# ai-test.sh — LLM 压测进程管理脚本

用于在 Linux 上以守护方式启动、停止、查看 `llm_bench.py` 大模型压测任务。

## 功能

- **后台启动**：通过 `nohup ... &` 启动压测进程，终端关闭后任务持续运行
- **防重复启动**：启动前检测进程是否已存在，避免误开多个实例
- **PID 管理**：启动后自动写入 `llm_bench.pid`，停止时精确杀进程
- **优雅停止**：先发送 `TERM` 信号等待 10 秒优雅退出，超时后自动 `kill -9` 强杀
- **兜底查找**：PID 文件丢失时，按命令特征（`pgrep -f`）自动找回进程
- **路径自适应**：脚本自动切换到自身所在目录执行，支持任意路径调用
- **日志归集**：标准输出与错误统一追加到 `llm_bench.log`

## 环境要求

- Linux + bash
- 已安装 Python（脚本中命令为 `python`，如环境使用 `python3` 请修改脚本）
- 同目录下存在以下文件：
  - `llm_bench.py` — 压测主程序
  - `prompts.txt` — 提示词文件
  - `keys.txt` — API Key 文件

## 部署

```bash
# 1. 将 ai-test.sh 放到 llm_bench.py 所在目录
# 2. 赋予执行权限（首次）
chmod +x ai-test.sh
```

## 使用方法

```bash
./ai-test.sh start      # 后台启动压测任务
./ai-test.sh stop       # 停止压测任务
./ai-test.sh restart    # 重启压测任务
./ai-test.sh status     # 查看任务运行状态
```

### 查看实时日志

```bash
tail -f llm_bench.log
```

## 启动命令说明

`start` 实际执行的核心命令为：

```bash
nohup python llm_bench.py \
    --prompt-blocks \
    --prompt-file prompts.txt \
    --key-file keys.txt \
    --base-url http://192.168.10.34:9998/v1 \
    --model njet_ai_gw_9998 \
    --rounds 100000 &
```

| 参数 | 说明 |
| --- | --- |
| `--prompt-blocks` | 按块模式读取提示词 |
| `--prompt-file` | 提示词文件路径 |
| `--key-file` | API Key 文件路径 |
| `--base-url` | 模型服务地址 |
| `--model` | 模型名称 |
| `--rounds` | 压测轮数 |

如需调整服务地址、模型或轮数，直接编辑 `ai-test.sh` 中 `start()` 函数内的命令即可。

## 生成的文件

| 文件 | 说明 |
| --- | --- |
| `llm_bench.log` | 压测进程的全部输出日志（追加写入） |
| `llm_bench.pid` | 运行中的进程 PID，进程停止后自动删除 |

## 常见问题

- **提示 `python: command not found`**：将脚本中的 `python` 改为 `python3`，或激活对应虚拟环境后再启动。
- **stop 后进程仍在**：脚本会先等待 10 秒再强杀，请稍等；也可执行 `./ai-test.sh status` 确认。
- **日志文件越来越大**：可定期执行 `: > llm_bench.log` 清空，或自行接入 logrotate。
