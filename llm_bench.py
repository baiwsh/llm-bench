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
import html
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

__version__ = "3.3"

# 允许的历史消息 role
VALID_ROLES = ("system", "user", "assistant")

# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------

@dataclass
class PromptItem:
    """一条提示词及其专属历史上下文（history 可为空列表）"""
    prompt: str
    history: list[dict] = field(default_factory=list)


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
    history_count: int = 0          # 本次请求附带的历史上下文消息条数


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
    model: str = ""                     # 测试模型名（报告页头展示）
    base_url: str = ""                  # API Base URL（报告页头展示）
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
        lines.append("| # | 模型 | API Key | 状态 | 上下文 | TTFT(ms) | 总耗时(ms) | 输入token | 输出token | 响应速度(tok/s) | 每token耗时(ms) |")
        lines.append("|---|------|---------|------|--------|----------|------------|-----------|-----------|-----------------|-----------------|")
        for r in self.records:
            lines.append(
                f"| {r.index} | {r.model} | {r.api_key_used or '-'} | "
                f"{r.status} | "
                f"{r.history_count if r.history_count else '-'} | "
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
            "total_tokens", "response", "timestamp", "history_count",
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

    # --- HTML 报告 ---

    _HTML_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  margin: 0; padding: 24px;
  font-family: "Segoe UI", "Microsoft YaHei", "PingFang SC", "Helvetica Neue", Arial, sans-serif;
  background: #f3f5f7; color: #1f2933; font-size: 14px; line-height: 1.6;
}
.container { max-width: 1200px; margin: 0 auto; }
.page-header {
  background: linear-gradient(135deg, #1e3a5f 0%, #2b5a8f 100%);
  color: #fff; border-radius: 10px; padding: 24px 28px; margin-bottom: 20px;
}
.page-header h1 { margin: 0 0 10px; font-size: 22px; font-weight: 600; }
.page-header .meta { display: flex; flex-wrap: wrap; gap: 6px 24px; font-size: 13px; opacity: .92; }
.page-header .meta b { font-weight: 600; }
section {
  background: #fff; border-radius: 10px; padding: 20px 24px; margin-bottom: 20px;
  box-shadow: 0 1px 3px rgba(15, 23, 42, .08);
}
h2 { margin: 0 0 14px; font-size: 17px; font-weight: 600; color: #1e3a5f;
     border-left: 4px solid #2b5a8f; padding-left: 10px; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 12px; }
.card { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px 14px; }
.card-label { font-size: 12px; color: #64748b; margin-bottom: 4px; }
.card-value { font-size: 19px; font-weight: 600; color: #0f172a; }
.table-wrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; white-space: nowrap; }
th, td { border: 1px solid #e2e8f0; padding: 7px 12px; text-align: left; font-size: 13px; }
th { background: #f1f5f9; color: #334155; font-weight: 600; }
tbody tr:nth-child(even) { background: #f8fafc; }
.st-ok { color: #15803d; font-weight: 600; }
.st-err { color: #b91c1c; font-weight: 600; }
code.k { background: #f1f5f9; border-radius: 4px; padding: 1px 5px; font-size: 12px; }
tr.resp-row > td { background: #fbfdff; white-space: normal; }
details summary { cursor: pointer; color: #2b5a8f; font-size: 13px; }
details pre {
  margin: 8px 0 4px; padding: 12px; background: #f8fafc; border: 1px solid #e2e8f0;
  border-radius: 6px; font-family: Consolas, "Courier New", monospace; font-size: 12.5px;
  white-space: pre-wrap; word-break: break-word; max-height: 480px; overflow-y: auto;
}
.chart-wrap { overflow-x: auto; }
.chart-wrap svg { min-width: 720px; }
svg text.lg { font-size: 11px; fill: #475569; }
svg text.lb { font-size: 11px; fill: #64748b; }
.footer { text-align: center; color: #94a3b8; font-size: 12px; margin: 8px 0 24px; }
"""

    def to_html(self) -> str:
        """生成完全自包含的单文件 HTML 报告（内联样式 + 内联 SVG，无外部资源）。

        所有动态内容均经过 html.escape，防止提示词/回复中的 HTML 注入。
        """
        esc = html.escape
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        key_list = self.api_keys()
        model_name = self.model or (self.records[0].model if self.records else "-")
        success_rate = self.successful / max(self.total_requests, 1) * 100

        # --- 概览卡片 ---
        cards: list[tuple[str, str]] = [
            ("总请求数", str(self.total_requests)),
            ("成功", str(self.successful)),
            ("失败", str(self.failed)),
            ("超时", str(self.timeout_count)),
            ("成功率", f"{success_rate:.1f}%"),
            ("平均 TTFT", f"{self.avg_ttft_ms:.0f} ms"),
            ("平均总耗时", f"{self.avg_total_ms:.0f} ms"),
            ("最小耗时", f"{self.min_total_ms:.0f} ms"),
            ("最大耗时", f"{self.max_total_ms:.0f} ms"),
        ]
        if self.avg_speed_tok_s > 0:
            cards.append(("平均响应速度", f"{self.avg_speed_tok_s:.2f} tok/s"))
        if self.avg_cost_per_token_ms > 0:
            cards.append(("平均每token耗时", f"{self.avg_cost_per_token_ms:.2f} ms/token"))
        cards_html = "\n".join(
            f'<div class="card"><div class="card-label">{esc(label)}</div>'
            f'<div class="card-value">{esc(value)}</div></div>'
            for label, value in cards
        )

        # --- 逐请求耗时堆叠条形图（内联 SVG，TTFT + 生成耗时两段堆叠） ---
        chart_html = self._build_svg_chart()

        # --- API Key 使用统计 ---
        key_section = ""
        if key_list or self.key_usage:
            rows = []
            for key_id, count in self.key_usage.items():
                pct = f"{count / max(self.total_requests, 1) * 100:.1f}%"
                rows.append(
                    f"<tr><td><code class=\"k\">{esc(key_id)}</code></td>"
                    f"<td>{count}</td><td>{esc(pct)}</td></tr>"
                )
            key_section = (
                "<section>\n<h2>API Key 使用统计</h2>\n"
                f"<p>共 {len(key_list)} 个 Key，随机轮询</p>\n"
                '<div class="table-wrap"><table>\n'
                "<thead><tr><th>Key（脱敏）</th><th>使用次数</th><th>占比</th></tr></thead>\n"
                "<tbody>\n" + "\n".join(rows) + "\n</tbody></table></div>\n</section>"
            )

        # --- Token 统计 ---
        token_rows = [
            ("总消耗 token", str(self.total_tokens)),
            ("总输入 token", str(self.total_input_tokens)),
            ("总输出 token", str(self.total_output_tokens)),
        ]
        if self.successful > 0:
            token_rows.extend([
                ("平均输入 token/成功请求", f"{self.total_input_tokens / self.successful:.0f}"),
                ("平均输出 token/成功请求", f"{self.total_output_tokens / self.successful:.0f}"),
                ("平均总 token/成功请求", f"{self.total_tokens / self.successful:.0f}"),
            ])
        token_html = "\n".join(
            f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>" for k, v in token_rows
        )

        # --- 各模型统计 ---
        models: dict[str, list[RequestRecord]] = {}
        for r in self.records:
            models.setdefault(r.model, []).append(r)
        model_sections: list[str] = []
        for mname, recs in models.items():
            mrows = [
                ("请求数", str(len(recs))),
                ("成功率", f"{sum(1 for r in recs if r.status == 'success') / len(recs) * 100:.1f}%"),
            ]
            ok = [r for r in recs if r.status == "success"]
            if ok:
                ttimes = [r.total_ms for r in ok]
                mrows.extend([
                    ("平均耗时", f"{sum(ttimes) / len(ttimes):.0f} ms"),
                    ("最小耗时", f"{min(ttimes):.0f} ms"),
                    ("最大耗时", f"{max(ttimes):.0f} ms"),
                ])
                ok_tokens = [r for r in ok if r.total_tokens > 0]
                if ok_tokens:
                    mrows.extend([
                        ("总输入 token", str(sum(r.input_tokens for r in ok_tokens))),
                        ("总输出 token", str(sum(r.output_tokens for r in ok_tokens))),
                        ("平均输入 token/请求", f"{sum(r.input_tokens for r in ok_tokens) / len(ok_tokens):.0f}"),
                        ("平均输出 token/请求", f"{sum(r.output_tokens for r in ok_tokens) / len(ok_tokens):.0f}"),
                    ])
            mrows_html = "\n".join(
                f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>" for k, v in mrows
            )
            model_sections.append(
                f"<h3>模型: <code class=\"k\">{esc(mname)}</code></h3>\n"
                f'<div class="table-wrap"><table>\n'
                f"<tbody>\n{mrows_html}\n</tbody></table></div>"
            )
        models_html = "\n".join(model_sections)

        # --- 逐条详情（含可折叠回复） ---
        detail_rows: list[str] = []
        for r in self.records:
            if r.status == "success":
                status_html = '<span class="st-ok">success</span>'
            else:
                status_html = f'<span class="st-err">{esc(r.status)}</span>'
            ctx = str(r.history_count) if r.history_count else "-"
            detail_rows.append(
                f"<tr><td>{r.index}</td><td>{esc(r.model)}</td>"
                f"<td>{esc(r.api_key_used) if r.api_key_used else '-'}</td>"
                f"<td>{ctx}</td><td>{status_html}</td>"
                f"<td>{r.ttft_ms:.0f}</td><td>{r.total_ms:.0f}</td>"
                f"<td>{r.input_tokens}</td><td>{r.output_tokens}</td>"
                f"<td>{esc(self._calc_speed(r))}</td><td>{esc(self._calc_cost(r))}</td></tr>"
            )
            # 回复 / 错误详情行（默认收起）
            if r.status == "success" and r.response:
                body = esc(r.response)
                label = f"查看回复（{len(r.response)} 字符）"
            elif r.error_msg:
                body = esc(r.error_msg)
                label = "查看错误信息"
            else:
                body = ""
                label = ""
            if body:
                detail_rows.append(
                    f'<tr class="resp-row"><td colspan="11">'
                    f"<details><summary>{esc(label)}</summary><pre>{body}</pre></details>"
                    f"</td></tr>"
                )
        details_html = "\n".join(detail_rows)

        parts = [
            "<!DOCTYPE html>",
            '<html lang="zh-CN">',
            "<head>",
            '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            "<title>LLM API 测试报告</title>",
            f"<style>{self._HTML_CSS}</style>",
            "</head>",
            "<body>",
            '<div class="container">',
            # 页头
            '<header class="page-header">',
            "<h1>LLM API 测试报告</h1>",
            '<div class="meta">',
            f"<span>生成时间: <b>{esc(now)}</b></span>",
            f"<span>测试时长: <b>{self.duration_s:.1f}s</b></span>",
            f"<span>模型: <b>{esc(model_name)}</b></span>",
            f"<span>Base URL: <b>{esc(self.base_url or '-')}</b></span>",
            f"<span>API Key: <b>{len(key_list)} 个</b></span>",
            "</div>",
            "</header>",
            # 概览
            "<section>",
            "<h2>概览</h2>",
            f'<div class="cards">\n{cards_html}\n</div>',
            "</section>",
            # 耗时图
            "<section>",
            "<h2>逐请求耗时对比</h2>",
            f'<div class="chart-wrap">{chart_html}</div>',
            "</section>",
            key_section,
            # Token 统计
            "<section>",
            "<h2>Token 统计</h2>",
            '<div class="table-wrap"><table>',
            f"<tbody>\n{token_html}\n</tbody></table></div>",
            "</section>",
            # 各模型统计
            "<section>",
            "<h2>各模型统计</h2>",
            models_html,
            "</section>",
            # 逐条详情
            "<section>",
            "<h2>逐条详情</h2>",
            '<div class="table-wrap"><table>',
            "<thead><tr><th>#</th><th>模型</th><th>API Key</th><th>上下文</th>"
            "<th>状态</th><th>TTFT(ms)</th><th>总耗时(ms)</th><th>输入token</th>"
            "<th>输出token</th><th>响应速度(tok/s)</th><th>每token耗时(ms)</th></tr></thead>",
            f"<tbody>\n{details_html}\n</tbody>",
            "</table></div>",
            "</section>",
            f'<div class="footer">由 llm_bench.py v{__version__} 生成 · 完全自包含单文件报告</div>',
            "</div>",
            "</body>",
            "</html>",
        ]
        return "\n".join(p for p in parts if p)

    def _build_svg_chart(self) -> str:
        """逐请求耗时堆叠条形图（内联 SVG：TTFT 段 + 生成耗时段，失败请求红色）"""
        if not self.records:
            return "<p>无数据</p>"
        esc = html.escape
        label_w = 56          # 左侧序号区宽度
        bar_area_w = 640      # 条形绘图区宽度
        bar_h = 16
        gap = 8
        top = 34              # 图例占用高度
        width = label_w + bar_area_w + 110   # 右侧数值留白
        height = top + len(self.records) * (bar_h + gap) + 8
        max_ms = max((r.total_ms for r in self.records), default=0) or 1.0

        parts = [
            f'<svg viewBox="0 0 {width} {height}" preserveAspectRatio="xMidYMid meet" '
            f'role="img" aria-label="逐请求耗时对比图" xmlns="http://www.w3.org/2000/svg">',
            # 图例
            f'<rect x="{label_w}" y="8" width="12" height="12" fill="#3b82f6" rx="2"/>',
            f'<text x="{label_w + 18}" y="18" class="lg">首字延迟 TTFT</text>',
            f'<rect x="{label_w + 140}" y="8" width="12" height="12" fill="#22c55e" rx="2"/>',
            f'<text x="{label_w + 158}" y="18" class="lg">生成耗时</text>',
            f'<rect x="{label_w + 250}" y="8" width="12" height="12" fill="#ef4444" rx="2"/>',
            f'<text x="{label_w + 268}" y="18" class="lg">失败请求</text>',
        ]
        for i, r in enumerate(self.records):
            y = top + i * (bar_h + gap)
            parts.append(
                f'<text x="{label_w - 8}" y="{y + bar_h - 4}" text-anchor="end" class="lb">#{r.index}</text>'
            )
            if r.status == "success":
                ttft_w = max(r.ttft_ms, 0) / max_ms * bar_area_w
                gen_ms = max(r.total_ms - r.ttft_ms, 0)
                gen_w = gen_ms / max_ms * bar_area_w
                parts.append(
                    f'<rect x="{label_w}" y="{y}" width="{ttft_w:.1f}" height="{bar_h}" '
                    f'fill="#3b82f6" rx="2"><title>#{r.index} TTFT={r.ttft_ms:.0f}ms</title></rect>'
                )
                parts.append(
                    f'<rect x="{label_w + ttft_w:.1f}" y="{y}" width="{gen_w:.1f}" height="{bar_h}" '
                    f'fill="#22c55e" rx="2"><title>#{r.index} 生成耗时={gen_ms:.0f}ms</title></rect>'
                )
                total_w = ttft_w + gen_w
            else:
                total_w = max(max(r.total_ms, 0) / max_ms * bar_area_w, 3.0)
                parts.append(
                    f'<rect x="{label_w}" y="{y}" width="{total_w:.1f}" height="{bar_h}" '
                    f'fill="#ef4444" rx="2"><title>#{r.index} 失败: {esc(r.error_msg[:60])}</title></rect>'
                )
            parts.append(
                f'<text x="{label_w + total_w + 6:.1f}" y="{y + bar_h - 4}" class="lb">{r.total_ms:.0f}ms</text>'
            )
        parts.append("</svg>")
        return "\n".join(parts)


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
        global_context: list[dict] | None = None,   # 全局历史上下文（拼到每次请求最前）
    ):
        self.base_url = base_url
        self.api_keys = list(api_keys) if api_keys else [""]
        self.model = model
        self.max_retries = max_retries
        self.timeout = timeout
        self.global_context = list(global_context) if global_context else []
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

    def run_single_prompt(
        self,
        prompt: str,
        idx: int,
        history: list[dict] | None = None,
    ) -> RequestRecord:
        """执行单次请求，返回记录。

        流程：
          1) 随机选择一个 API Key
          2) 用 stream=True 拿 TTFT + 完整回复
          3) 尝试从流式响应的 chunk 中提取 usage
          4) 如果流式没拿到 usage，才额外发一次非流式请求获取
        """
        # --- 组装 messages：全局上下文 + 条目历史 + 当前 prompt ---
        messages: list[dict] = (
            list(self.global_context)
            + list(history or [])
            + [{"role": "user", "content": prompt}]
        )

        # --- 随机选择 API Key ---
        selected_key = self._select_key()
        record = RequestRecord(
            index=idx,
            prompt=prompt,
            model=self.model,
            api_key_used=self._dekey(selected_key),
            timestamp=datetime.now().strftime("%H:%M:%S.%f")[:-3],
            history_count=len(messages) - 1,
        )

        request_start = time.time()
        first_token_time: float | None = None
        stream_usage = None
        client_for_req: Any = None

        try:
            # 为本次请求创建/获取 client（使用随机选中的 key）
            client_for_req = self._get_client(selected_key)
            if client_for_req is None:
                return self._request_via_http(record, messages, selected_key)

            # --- 流式请求：获取 TTFT 和完整回复 ---
            try:
                stream = client_for_req.chat.completions.create(
                    model=self.model,
                    messages=messages,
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
                    messages=messages,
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
                        messages=messages,
                        stream=False,
                    )
                    record.input_tokens = peek.usage.prompt_tokens or 0
                    record.output_tokens = peek.usage.completion_tokens or 0
                    record.total_tokens = peek.usage.total_tokens or 0
            except Exception as e:
                print(f"\n  [Token 统计失败: {e}]")

        return record

    def _request_via_http(self, record: RequestRecord, messages: list[dict], api_key: str) -> RequestRecord:
        """不使用 openai SDK 时，用 urllib 发请求"""
        import urllib.request
        import urllib.error

        url = f"{self.base_url.rstrip('/')}/chat/completions"
        payload = json.dumps({
            "model": self.model,
            "messages": messages,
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
        prompts: Sequence[PromptItem],
        rounds: int = 1,
        interval: float = 1.0,
    ) -> TestReport:
        """循环执行所有提示词（每轮全部跑完再开始下一轮），串行请求。"""
        key_list = [self._dekey(k) for k in self.api_keys]
        report = TestReport(
            start_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            model=self.model,
            base_url=self.base_url,
            _api_keys_info=key_list,
        )

        total = len(prompts) * rounds
        idx = 0
        for r in range(1, rounds + 1):
            for item in prompts:
                idx += 1
                ctx_count = len(self.global_context) + len(item.history)
                ctx_note = f" [ctx={ctx_count}]" if ctx_count else ""
                print(
                    f"[{idx}/{total}] (轮 {r}) {item.prompt[:60]}...{ctx_note}",
                    end="",
                    flush=True,
                )
                record = self.run_single_prompt(item.prompt, idx, history=item.history)
                report.records.append(record)

                if record.status == "success":
                    print(f" \u2705 TTFT={record.ttft_ms:.0f}ms  Total={record.total_ms:.0f}ms  Key={record.api_key_used}")
                else:
                    print(f" \u274c {record.error_msg[:80]}  Key={record.api_key_used}")

                # 请求间隔（避免过于密集）；最后一次请求后不再等待
                if interval > 0 and idx < total:
                    time.sleep(interval)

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


def _validate_messages(raw: Any, source: str) -> list[dict]:
    """校验消息列表，仅保留 role 为 system/user/assistant 且 content 为字符串的条目。

    非法条目打印警告并跳过，不抛异常。
    """
    messages: list[dict] = []
    if not isinstance(raw, list):
        print(f"警告: {source} 中的消息列表格式非法（应为数组），已忽略")
        return messages
    for i, m in enumerate(raw):
        if not isinstance(m, dict):
            print(f"警告: {source} 第 {i + 1} 条消息不是对象，已跳过")
            continue
        role = m.get("role")
        content = m.get("content")
        if role not in VALID_ROLES:
            print(f"警告: {source} 第 {i + 1} 条消息 role 非法（{role!r}），已跳过")
            continue
        if not isinstance(content, str):
            print(f"警告: {source} 第 {i + 1} 条消息 content 非法，已跳过")
            continue
        messages.append({"role": role, "content": content})
    return messages


def load_context_file(path: str | None) -> list[dict]:
    """加载 --context-file 全局历史上下文。

    文件不存在或格式非法时打印警告并返回空列表（不崩溃）。
    """
    if not path:
        return []
    fp = Path(path)
    if not fp.exists():
        print(f"警告: 上下文文件不存在: {fp}，已忽略")
        return []
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"警告: 上下文文件解析失败: {fp}（{e}），已忽略")
        return []
    if not isinstance(data, dict) or "messages" not in data:
        print(f"警告: 上下文文件格式非法（应包含 messages 字段）: {fp}，已忽略")
        return []
    return _validate_messages(data.get("messages"), f"上下文文件 {fp.name}")


def load_prompts(args: argparse.Namespace) -> list[PromptItem]:
    """从命令行参数或文件加载提示词列表（含条目级历史上下文）"""
    prompts: list[PromptItem] = []
    block_mode = getattr(args, "prompt_blocks", False)

    # 1. --prompt-file（支持单行模式与块模式，无历史上下文）
    pf = getattr(args, "prompt_file", None)
    if pf:
        pfp = Path(pf)
        if pfp.exists():
            content = pfp.read_text(encoding="utf-8")
            if block_mode:
                prompts.extend(PromptItem(p) for p in _parse_block_mode(content))
            else:
                prompts.extend(
                    PromptItem(line.strip())
                    for line in content.splitlines()
                    if line.strip()
                )
        else:
            print(f"警告: 提示词文件不存在: {pfp}")

    # 2. --json-prompts（JSON 文件）
    #    兼容格式: {"prompts": ["...", "..."]}
    #    扩展格式: 顶层可选 "context": [...]（文件级共享上下文）；
    #              prompts 条目可为 {"prompt": "...", "history": [...]}
    if getattr(args, "json_prompts", None):
        jf = Path(args.json_prompts)
        if jf.exists():
            try:
                data = json.loads(jf.read_text(encoding="utf-8"))
            except Exception as e:
                print(f"警告: JSON 提示词文件解析失败: {jf}（{e}），已跳过")
                data = None
            if isinstance(data, dict):
                file_context = _validate_messages(
                    data.get("context", []), f"文件 {jf.name} 的 context"
                )
                for i, p in enumerate(data.get("prompts", [])):
                    if isinstance(p, str):
                        # 旧格式：纯字符串，仅挂文件级 context
                        prompts.append(PromptItem(p, history=list(file_context)))
                    elif isinstance(p, dict) and isinstance(p.get("prompt"), str):
                        # 新格式：条目级 history 追加在文件级 context 之后
                        item_history = _validate_messages(
                            p.get("history", []),
                            f"文件 {jf.name} 第 {i + 1} 条 prompts 的 history",
                        )
                        prompts.append(
                            PromptItem(p["prompt"], history=list(file_context) + item_history)
                        )
                    else:
                        print(f"警告: 文件 {jf.name} 第 {i + 1} 条 prompts 格式非法，已跳过")
        else:
            print(f"警告: JSON 提示词文件不存在: {jf}")

    # 3. --prompt（命令行多次出现，无历史上下文）
    if getattr(args, "prompt", None):
        prompts.extend(PromptItem(p) for p in args.prompt)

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

  # 携带全局历史上下文（多轮对话背景）压测
  python llm_bench.py --api-key sk-xxx --context-file context.example.json --json-prompts prompts_with_history.example.json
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
    p.add_argument("--json-prompts", help="JSON 文件路径，包含 prompts: [...] 字段（条目可带 history，顶层可带 context）")
    p.add_argument(
        "--context-file",
        help="全局历史上下文 JSON 文件路径，格式: {\"messages\": [...]}，拼接到每次请求的 messages 最前",
    )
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
        "--html",
        default="llm_report.html",
        help="HTML 可视化报告输出路径（默认 llm_report.html）",
    )
    p.add_argument(
        "--timeout",
        type=float,
        default=600.0,
        help="请求超时时间（秒，默认 600）",
    )
    p.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="相邻两次请求之间的间隔秒数（默认 1.0，设为 0 表示无间隔）",
    )

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    prompts = load_prompts(args)
    if not prompts:
        print("错误: 未提供提示词，使用 --prompt 或 --prompt-file 或 --json-prompts 指定")
        sys.exit(1)

    # --- 加载全局历史上下文（--context-file） ---
    global_context = load_context_file(getattr(args, "context_file", None))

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
    if global_context:
        print(f"  上下文: 全局 {len(global_context)} 条")
    else:
        print(f"  上下文: 无")
    print(f"  循环:   {args.rounds} 轮")
    print(f"  串行:   是（等响应完毕再发下一请求）")
    print(f"  请求间隔: {args.interval:.1f} s")
    print(f"  超时:   {args.timeout}s")
    print("=" * 60)

    tester = LLMTester(
        base_url=args.base_url,
        api_keys=keys_list,
        model=args.model,
        timeout=args.timeout,
        global_context=global_context,
    )

    report = tester.run_all(prompts, rounds=args.rounds, interval=args.interval)

    # 写报告
    report_path = Path(args.report)
    md_content = report.to_markdown()
    report_path.write_text(md_content, encoding="utf-8")
    print(f"\nMarkdown 报告已保存: {report_path.resolve()}")

    csv_path = Path(args.csv)
    report.to_csv(csv_path)
    print(f"CSV 原始数据已保存: {csv_path.resolve()}")

    html_path = Path(args.html)
    html_path.write_text(report.to_html(), encoding="utf-8")
    print(f"HTML 报告已保存: {html_path.resolve()}")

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
