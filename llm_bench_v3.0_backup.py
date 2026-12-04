#!/usr/bin/env python3
"""
LLM API 请求测试程序
===================
支持：
  - 多种提示词循环测试
  - 多 API Key 随机轮询（每次请求随机选一个 key）
  - 串行请求（等响应完毕再发下一个）
  - 统计：耗时、token、错误率、首字延迟(TTFT)、响应速度
  - 生成 Markdown 报告 + CSV 原始数据
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import time
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

try:
    import openai
except ImportError:
    openai = None

__version__ = "3.0"

# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------

@dataclass
class RequestRecord:
    """单次请求记录"""
    index: int
    prompt: str
    model: str
    api_key_used: str = ""          # 使用的API key ID（脱敏后）
    status: str = "pending"         # success / timeout / error
    error_msg: str = ""
    ttft_ms: float = 0.0            # time to first token
    total_ms: float = 0.0           # total time
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    response: str = ""
    timestamp: str = ""


@dataclass
class TestReport:
    """汇总报告"""
    start_time: str = ""
    end_time: str = ""
    duration_s: float = 0.0
    total_requests: int = 0
    successful: int = 0
    failed: int = 0
    timeout_count: int = 0
    avg_ttft_ms: float = 0.0
    avg_total_ms: float = 0.0
    min_total_ms: float = 0.0
    max_total_ms: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    avg_speed_tok_s: float = 0.0        # 平均响应速度（tokens/s）
    avg_cost_per_token_ms: float = 0.0  # 平均每token耗时（ms）
    _api_keys_info: list[str] = field(default_factory=list)   # API Key 列表（脱敏后展示）
    key_usage: dict[str, int] = field(default_factory=dict)   # {脱敏key: 使用次数}
    records: list[RequestRecord] = field(default_factory=list)

    def api_keys(self) -> list[str]:
        """兼容属性，返回 _api_keys_info"""
        return self._api_keys_info

    # --- 报告生成 ---

    def _calc_speed(self, r: RequestRecord) -> str:
        """计算响应速度（tokens/s）"""
        if r.status == "success" and r.total_ms > 0 and r.output_tokens > 0:
            return f"{r.output_tokens / (r.total_ms / 1000):.2f}"
        return "-"

    def _calc_cost(self, r: RequestRecord) -> str:
        """计算每token耗时（ms）"""
        if r.status == "success" and r.total_ms > 0 and r.total_tokens > 0:
            return f"{r.total_ms / r.total_tokens:.2f}"
        return "-"

    def to_markdown(self) -> str:
        lines: list[str] = []
        lines.append("# LLM API 测试报告\n")
        lines.append(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append(f"测试时长: {self.duration_s:.1f}s\n")

        # 概览
        lines.append("## 概览\n")
        lines.append("| 指标 | 值 |")
        lines.append("|------|-----|")
        lines.append(f"| 总请求数 | {self.total_requests} |")
        lines.append(f"| 成功 | {self.successful} |")
        lines.append(f"| 失败 | {self.failed} |")
        lines.append(f"| 超时 | {self.timeout_count} |")
        lines.append(f"| 成功率 | {self.successful / max(self.total_requests, 1) * 100:.1f}% |")
        lines.append(f"| 平均首字延迟(TTFT) | {self.avg_ttft_ms:.0f} ms |")
        lines.append(f"| 平均总耗时 | {self.avg_total_ms:.0f} ms |")
        lines.append(f"| 最小耗时 | {self.min_total_ms:.0f} ms |")
        lines.append(f"| 最大耗时 | {self.max_total_ms:.0f} ms |")
        if self.avg_speed_tok_s > 0:
            lines.append(f"| 平均响应速度 | {self.avg_speed_tok_s:.2f} tok/s |")
        if self.avg_cost_per_token_ms > 0:
            lines.append(f"| 平均每token耗时 | {self.avg_cost_per_token_ms:.2f} ms/token |")
        lines.append("")

        # API Key 使用统计
        key_list = self.api_keys()
        if key_list or self.key_usage:
            lines.append("### API Key 使用统计\n")
            lines.append("| Key（脱敏） | 使用次数 | 占比 |")
            lines.append("|------------|----------|------|")
            for key_id, count in self.key_usage.items():
                pct = f"{count / max(self.total_requests, 1) * 100:.1f}%"
                lines.append(f"| `{key_id}` | {count} | {pct} |")
            lines.append("")

        # Token 统计
        lines.append("### Token 统计\n")
        lines.append("| 指标 | 值 |")
        lines.append("|------|-----|")
        lines.append(f"| 总消耗 token | {self.total_tokens} |")
        lines.append(f"| 总输入 token | {self.total_input_tokens} |")
        lines.append(f"| 总输出 token | {self.total_output_tokens} |")
        if self.successful > 0:
            lines.append(f"| 平均输入 token/成功请求 | {self.total_input_tokens / self.successful:.0f} |")
            lines.append(f"| 平均输出 token/成功请求 | {self.total_output_tokens / self.successful:.0f} |")
            lines.append(f"| 平均总 token/成功请求 | {self.total_tokens / self.successful:.0f} |")
        lines.append("")

        # 各模型统计
        models = {}
        for r in self.records:
            models.setdefault(r.model, []).append(r)
        if models:
            lines.append("## 各模型统计\n")
            for mname, recs in models.items():
                lines.append(f"### 模型: `{mname}`\n")
                lines.append("| 指标 | 值 |")
                lines.append("|------|-----|")
                lines.append(f"| 请求数 | {len(recs)} |")
                lines.append(f"| 成功率 | {sum(1 for r in recs if r.status == 'success') / len(recs) * 100:.1f}% |")
                ok = [r for r in recs if r.status == "success"]
                if ok:
                    ttimes = [r.total_ms for r in ok]
                    lines.append(f"| 平均耗时 | {sum(ttimes) / len(ttimes):.0f} ms |")
                    lines.append(f"| 最小耗时 | {min(ttimes):.0f} ms |")
                    lines.append(f"| 最大耗时 | {max(ttimes):.0f} ms |")
                    ok_tokens = [r for r in ok if r.total_tokens > 0]
                    if ok_tokens:
                        inp_tokens = [r.input_tokens for r in ok_tokens]
                        out_tokens = [r.output_tokens for r in ok_tokens]
                        tot_tokens = [r.total_tokens for r in ok_tokens]
                        lines.append(f"| 总输入 token | {sum(inp_tokens)} |")
                        lines.append(f"| 总输出 token | {sum(out_tokens)} |")
                        lines.append(f"| 平均输入 token/请求 | {sum(inp_tokens) / len(ok_tokens):.0f} |")
                        lines.append(f"| 平均输出 token/请求 | {sum(out_tokens) / len(ok_tokens):.0f} |")
                lines.append("")

        # 逐条详情
        lines.append("## 逐条详情\n")
        if key_list:
            lines.append(f"**API Key: {len(key_list)} 个，随机轮询**\n")
        lines.append("| # | 模型 | API Key | 状态 | TTFT(ms) | 总耗时(ms) | 输入token | 输出token | 响应速度(tok/s) | 每token耗时(ms) |")
        lines.append("|---|------|---------|------|----------|------------|-----------|-----------|-----------------|-----------------|")
        for r in self.records:
            lines.append(
                f"| {r.index} | {r.model} | {r.api_key_used or '-'} | "
                f"{r.status} | "
                f"{r.ttft_ms:.0f} | {r.total_ms:.0f} | "
                f"{r.input_tokens} | {r.output_tokens} | "
                f"{self._calc_speed(r)} | {self._calc_cost(r)} |"
            )
        lines.append("")
        return "\n".join(lines)

    def to_csv(self, path: Path) -> None:
        if not self.records:
            return
        fieldnames = [
            "index", "prompt", "model", "api_key_used", "status", "error_msg",
            "ttft_ms", "total_ms", "input_tokens", "output_tokens",
            "total_tokens", "response", "timestamp",
            "response_speed_tok_s", "cost_per_token_ms",
        ]
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in self.records:
                row = asdict(r)
                # 计算衍生指标
                if r.status == "success" and r.total_ms > 0:
                    if r.output_tokens > 0:
                        row["response_speed_tok_s"] = round(
                            r.output_tokens / (r.total_ms / 1000), 2
                        )
                    else:
                        row["response_speed_tok_s"] = ""
                    if r.total_tokens > 0:
                        row["cost_per_token_ms"] = round(
                            r.total_ms / r.total_tokens, 3
                        )
                    else:
                        row["cost_per_token_ms"] = ""
                else:
                    row["response_speed_tok_s"] = ""
                    row["cost_per_token_ms"] = ""
                writer.writerow(row)


# ---------------------------------------------------------------------------
# 测试执行器
# ---------------------------------------------------------------------------

class LLMTester:
    def __init__(
        self,
        base_url: str,
        api_keys: list[str],   # 支持多个 API Key
        model: str,
        max_retries: int = 1,
        timeout: float = 600.0,
    ):
        self.base_url = base_url
        self.api_keys = list(api_keys) if api_keys else [""]
        self.model = model
        self.max_retries = max_retries
        self.timeout = timeout
        # 缓存 client，避免重复创建（key -> client）
        self._client_cache: dict[str, Any] = {}

    def _select_key(self) -> str:
        """随机选择一个 API Key"""
        return random.choice(self.api_keys)

    def _get_client(self, api_key: str) -> Any | None:
        """获取或创建 OpenAI client（带缓存）"""
        if api_key not in self._client_cache:
            if openai is None:
                self._client_cache[api_key] = None
            else:
                try:
                    self._client_cache[api_key] = openai.OpenAI(
                        api_key=api_key,
                        base_url=self.base_url,
                        timeout=self.timeout,
                    )
                except Exception:
                    self._client_cache[api_key] = None
        return self._client_cache[api_key]

    def _dekey(self, key: str) -> str:
        """将 API Key 脱敏（显示前8位 + 后4位）"""
        if len(key) > 12:
            return f"{key[:8]}...{key[-4:]}"
        return key

    def run_single_prompt(self, prompt: str, idx: int) -> RequestRecord:
        """执行单次请求，返回记录。

        流程：
          1) 随机选择一个 API Key
          2) 用 stream=True 拿 TTFT + 完整回复
          3) 尝试从流式响应的 chunk 中提取 usage
          4) 如果流式没拿到 usage，才额外发一次非流式请求获取
        """
        # --- 随机选择 API Key ---
        selected_key = self._select_key()
        record = RequestRecord(
            index=idx,
            prompt=prompt,
            model=self.model,
            api_key_used=self._dekey(selected_key),
            timestamp=datetime.now().strftime("%H:%M:%S.%f")[:-3],
        )

        request_start = time.time()
        first_token_time: float | None = None
        stream_usage = None
        client_for_req: Any = None

        try:
            # 为本次请求创建/获取 client（使用随机选中的 key）
            client_for_req = self._get_client(selected_key)
            if client_for_req is None:
                return self._request_via_http(record, prompt, selected_key)

            # --- 流式请求：获取 TTFT 和完整回复 ---
            try:
                stream = client_for_req.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "user", "content": prompt}],
                    stream=True,
                )
                full_resp = []
                for chunk in stream:
                    # 1) 记录第一个 token 的时间
                    if (
                        first_token_time is None
                        and chunk.choices
                        and chunk.choices[0].delta.content
                    ):
                        first_token_time = time.time()
                        record.ttft_ms = (first_token_time - request_start) * 1000

                    # 2) 收集回复内容
                    if chunk.choices and chunk.choices[0].delta.content:
                        full_resp.append(chunk.choices[0].delta.content)

                    # 3) 尝试从 chunk 中获取 usage（某些 API 在最后 chunk 携带）
                    if stream_usage is None and chunk.usage is not None:
                        stream_usage = chunk.usage

                record.response = "".join(full_resp)
                record.status = "success"
                using_stream = True

            except Exception:
                # 非流式 fallback
                resp = client_for_req.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "user", "content": prompt}],
                )
                record.response = resp.choices[0].message.content or ""
                record.status = "success"
                using_stream = False

        except Exception as exc:
            record.status = "error"
            record.error_msg = str(exc)
            using_stream = False

        elapsed = (time.time() - request_start) * 1000
        record.total_ms = elapsed

        # --- token 统计 ---
        if record.status != "success":
            return record

        if client_for_req is not None:
            try:
                if stream_usage is not None:
                    record.input_tokens = stream_usage.prompt_tokens or 0
                    record.output_tokens = stream_usage.completion_tokens or 0
                    record.total_tokens = stream_usage.total_tokens or 0
                elif not using_stream:
                    record.input_tokens = resp.usage.prompt_tokens or 0
                    record.output_tokens = resp.usage.completion_tokens or 0
                    record.total_tokens = resp.usage.total_tokens or 0
                else:
                    peek = client_for_req.chat.completions.create(
                        model=self.model,
                        messages=[{"role": "user", "content": prompt}],
                        stream=False,
                    )
                    record.input_tokens = peek.usage.prompt_tokens or 0
                    record.output_tokens = peek.usage.completion_tokens or 0
                    record.total_tokens = peek.usage.total_tokens or 0
            except Exception as e:
                print(f"\n  [Token 统计失败: {e}]")

        return record

    def _request_via_http(self, record: RequestRecord, prompt: str, api_key: str) -> RequestRecord:
        """不使用 openai SDK 时，用 urllib 发请求"""
        import urllib.request
        import urllib.error

        url = f"{self.base_url.rstrip('/')}/chat/completions"
        payload = json.dumps({
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
        }).encode()
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        request_start = time.time()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode())
                content = (
                    body.get("choices", [{}])[0].get("message", {}).get("content", "")
                )
                record.response = content
                record.status = "success"
                usage = body.get("usage", {})
                record.input_tokens = usage.get("prompt_tokens", 0)
                record.output_tokens = usage.get("completion_tokens", 0)
                record.total_tokens = usage.get("total_tokens", 0)
        except Exception as exc:
            record.status = "error"
            record.error_msg = str(exc)

        record.total_ms = (time.time() - request_start) * 1000
        return record

    def run_all(
        self,
        prompts: Sequence[str],
        rounds: int = 1,
    ) -> TestReport:
        """循环执行所有提示词（每轮全部跑完再开始下一轮），串行请求。"""
        key_list = [self._dekey(k) for k in self.api_keys]
        report = TestReport(
            start_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            _api_keys_info=key_list,
        )

        total = len(prompts) * rounds
        idx = 0
        for r in range(1, rounds + 1):
            for prompt in prompts:
                idx += 1
                print(
                    f"[{idx}/{total}] (轮 {r}) {prompt[:60]}...",
                    end="",
                    flush=True,
                )
                record = self.run_single_prompt(prompt, idx)
                report.records.append(record)

                if record.status == "success":
                    print(f" \u2705 TTFT={record.ttft_ms:.0f}ms  Total={record.total_ms:.0f}ms  Key={record.api_key_used}")
                else:
                    print(f" \u274c {record.error_msg[:80]}  Key={record.api_key_used}")

                # 请求间隔（避免过于密集）
                time.sleep(1)

        report.end_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        report.duration_s = (
            datetime.fromisoformat(report.end_time) - datetime.fromisoformat(report.start_time)
        ).total_seconds()
        report.total_requests = idx
        report.successful = sum(1 for r in report.records if r.status == "success")
        report.failed = sum(1 for r in report.records if r.status == "error")
        report.timeout_count = sum(
            1 for r in report.records if "timeout" in r.error_msg.lower()
        )

        # API Key 使用次数统计
        for rec in report.records:
            key_id = rec.api_key_used or ""
            if key_id:
                report.key_usage[key_id] = report.key_usage.get(key_id, 0) + 1

        ok_records = [r for r in report.records if r.status == "success"]
        if ok_records:
            ttimes = [r.ttft_ms for r in ok_records]
            totals = [r.total_ms for r in ok_records]
            report.avg_ttft_ms = sum(ttimes) / len(ttimes)
            report.avg_total_ms = sum(totals) / len(totals)
            report.min_total_ms = min(totals)
            report.max_total_ms = max(totals)
            report.total_input_tokens = sum(r.input_tokens for r in ok_records)
            report.total_output_tokens = sum(r.output_tokens for r in ok_records)
            report.total_tokens = sum(r.total_tokens for r in ok_records)

            speeds = []
            costs = []
            for r in ok_records:
                if r.output_tokens > 0 and r.total_ms > 0:
                    speeds.append(r.output_tokens / (r.total_ms / 1000))
                if r.total_tokens > 0 and r.total_ms > 0:
                    costs.append(r.total_ms / r.total_tokens)
            if speeds:
                report.avg_speed_tok_s = sum(speeds) / len(speeds)
            if costs:
                report.avg_cost_per_token_ms = sum(costs) / len(costs)

        return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _parse_block_mode(text: str) -> list[str]:
    """按空行分隔解析多行提示词"""
    lines = text.splitlines()
    blocks, current = [], []
    for line in lines:
        if line.strip():
            current.append(line)
        else:
            if current:
                blocks.append("\n".join(current).strip())
                current = []
    if current:
        blocks.append("\n".join(current).strip())
    return blocks


def load_prompts(args: argparse.Namespace) -> list[str]:
    """从命令行参数或文件加载提示词列表"""
    prompts: list[str] = []
    block_mode = getattr(args, "prompt_blocks", False)

    # 1. --prompt-file（支持单行模式与块模式）
    pf = getattr(args, "prompt_file", None)
    if pf:
        pfp = Path(pf)
        if pfp.exists():
            content = pfp.read_text(encoding="utf-8")
            if block_mode:
                prompts.extend(_parse_block_mode(content))
            else:
                prompts.extend([line.strip() for line in content.splitlines() if line.strip()])
        else:
            print(f"警告: 提示词文件不存在: {pfp}")

    # 2. --json-prompts（JSON 文件，包含 prompts: [...]）
    if getattr(args, "json_prompts", None):
        jf = Path(args.json_prompts)
        if jf.exists():
            data = json.loads(jf.read_text(encoding="utf-8"))
            for p in data.get("prompts", []):
                prompts.append(str(p))

    # 3. --prompt（命令行多次出现）
    if getattr(args, "prompt", None):
        prompts.extend(args.prompt)

    return prompts


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="LLM API 请求测试程序",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
示例:
  # 基本用法（多个 key，随机轮询）
  python llm_bench.py --api-key sk-xxx,sk-yyy --base-url https://api.openai.com --model gpt-4

  # 从文件加载提示词 + 从文件加载 API Key
  python llm_bench.py --prompt-file prompts.txt --key-file keys.txt --rounds 3

  # 在命令行直接写提示词
  python llm_bench.py --model claude-sonnet-4 --prompt "你好" --prompt "写一首诗"
""",
    )
    p.add_argument(
        "-V", "--version", action="version", version=f"%(prog)s {__version__}", help="显示版本号并退出"
    )
    p.add_argument(
        "-k", "--api-key",
        action="append",
        default=[],
        help="API Key（可多次出现，或用逗号分隔多个）",
    )
    p.add_argument("--key-file", help="API Key 文件路径，每行一个")
    p.add_argument("-u", "--base-url", default="https://api.openai.com/v1", help="API Base URL")
    p.add_argument("-m", "--model", default="gpt-4", help="要测试的模型名")
    p.add_argument(
        "-p", "--prompt",
        action="append",
        default=[],
        help="一条提示词（可多次出现）",
    )
    p.add_argument("--prompt-file", help="提示词文件路径，每行一条（默认单行模式）")
    p.add_argument(
        "--prompt-blocks", action="store_true",
        help="提示词块模式：以空行分隔多条提示词，支持单条提示词包含多行文本",
    )
    p.add_argument("--json-prompts", help="JSON 文件路径，包含 prompts: [...] 字段")
    p.add_argument(
        "-r", "--rounds",
        type=int,
        default=1,
        help="每个提示词循环测试的次数（默认 1）",
    )
    p.add_argument(
        "--report",
        default="llm_report.md",
        help="Markdown 报告输出路径（默认 llm_report.md）",
    )
    p.add_argument(
        "--csv",
        default="llm_data.csv",
        help="CSV 原始数据输出路径（默认 llm_data.csv）",
    )
    p.add_argument(
        "--timeout",
        type=float,
        default=600.0,
        help="请求超时时间（秒，默认 600）",
    )

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    prompts = load_prompts(args)
    if not prompts:
        print("错误: 未提供提示词，使用 --prompt 或 --prompt-file 或 --json-prompts 指定")
        sys.exit(1)

    # --- 解析多 API Key（文件 + 逗号分隔 + 多次 --api-key）---
    keys_list: list[str] = []
    # 1. --key-file（每行一个 key，自动去空行和注释）
    if getattr(args, "key_file", None):
        kf = Path(args.key_file)
        if kf.exists():
            for line in kf.read_text(encoding="utf-8").splitlines():
                k = line.strip()
                # 跳过空行和注释行（以 # 开头）
                if k and not k.startswith("#"):
                    keys_list.append(k)
        else:
            print(f"警告: API Key 文件不存在: {kf}")

    # 2. --api-key（命令行传入，支持逗号分隔 + 多次出现）
    for val in args.api_key:
        for k in val.split(","):
            k = k.strip()
            if k and k not in keys_list:
                keys_list.append(k)

    if not keys_list:
        print("错误: 未提供 API Key，使用 --api-key 或 --key-file 指定")
        sys.exit(1)

    # 去重（保持顺序）
    seen = set()
    unique_keys: list[str] = []
    for k in keys_list:
        if k not in seen:
            seen.add(k)
            unique_keys.append(k)
    keys_list = unique_keys

    print("=" * 60)
    print("  LLM API 请求测试程序")
    print("=" * 60)
    print(f"  模型:   {args.model}")
    print(f"  Base:   {args.base_url}")
    print(f"  API Key: {len(keys_list)} 个（随机轮询）")
    for i, k in enumerate(keys_list, 1):
        print(f"    [{i}] {k[:8]}...{k[-4:] if len(k) > 8 else ''}")
    print(f"  提示词: {len(prompts)} 条")
    print(f"  循环:   {args.rounds} 轮")
    print(f"  串行:   是（等响应完毕再发下一请求）")
    print(f"  超时:   {args.timeout}s")
    print("=" * 60)

    tester = LLMTester(
        base_url=args.base_url,
        api_keys=keys_list,
        model=args.model,
        timeout=args.timeout,
    )

    report = tester.run_all(prompts, rounds=args.rounds)

    # 写报告
    report_path = Path(args.report)
    md_content = report.to_markdown()
    report_path.write_text(md_content, encoding="utf-8")
    print(f"\nMarkdown 报告已保存: {report_path.resolve()}")

    csv_path = Path(args.csv)
    report.to_csv(csv_path)
    print(f"CSV 原始数据已保存: {csv_path.resolve()}")

    # 控制台打印概览
    print("\n" + "=" * 60)
    print("  测试完成！概览")
    print("=" * 60)
    print(f"  总请求: {report.total_requests}  成功: {report.successful}  失败: {report.failed}")
    print(f"  成功率: {report.successful / max(report.total_requests, 1) * 100:.1f}%")
    if report.avg_total_ms:
        print(f"  平均耗时: {report.avg_total_ms:.0f}ms  |  首字延迟: {report.avg_ttft_ms:.0f}ms")
    if report.avg_speed_tok_s > 0:
        print(f"  平均响应速度: {report.avg_speed_tok_s:.2f} tok/s")
    if report.avg_cost_per_token_ms > 0:
        print(f"  平均每token耗时: {report.avg_cost_per_token_ms:.2f} ms/token")
    print("=" * 60)


if __name__ == "__main__":
    main()
