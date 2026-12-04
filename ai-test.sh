#!/bin/bash

# ai-test.sh - 管理 llm_bench.py 压测进程的启动与停止
# 用法: ./ai-test.sh start | stop | status | restart

# 脚本所在目录（保证在任何路径下调用都能找到 llm_bench.py）
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR" || exit 1

LOG_FILE="$SCRIPT_DIR/llm_bench.log"
PID_FILE="$SCRIPT_DIR/llm_bench.pid"

# 匹配该压测进程的标识（用于 stop 时兜底查找）
PROC_PATTERN="llm_bench.py --prompt-blocks --prompt-file prompts.txt"

start() {
    # 防止重复启动
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
        echo "进程已在运行，PID: $(cat "$PID_FILE")"
        exit 0
    fi

    echo "正在启动 llm_bench.py ..."
    nohup python llm_bench.py \
        --prompt-blocks \
        --prompt-file prompts.txt \
        --key-file keys.txt \
        --base-url http://192.168.10.34:9998/v1 \
        --model njet_ai_gw_9998 \
        --rounds 100000 \
        >> "$LOG_FILE" 2>&1 &

    echo $! > "$PID_FILE"
    echo "启动成功，PID: $(cat "$PID_FILE")"
    echo "日志文件: $LOG_FILE （可用 tail -f 查看）"
}

stop() {
    local pid=""

    # 优先使用 PID 文件
    if [ -f "$PID_FILE" ]; then
        pid="$(cat "$PID_FILE")"
        if ! kill -0 "$pid" 2>/dev/null; then
            pid=""
            rm -f "$PID_FILE"
        fi
    fi

    # 兜底：按命令行特征查找
    if [ -z "$pid" ]; then
        pid="$(pgrep -f "$PROC_PATTERN" | head -n 1)"
    fi

    if [ -z "$pid" ]; then
        echo "未发现正在运行的 llm_bench.py 进程"
        exit 0
    fi

    echo "正在停止进程 PID: $pid ..."
    kill "$pid"

    # 最多等待 10 秒优雅退出，超时则强制杀死
    for _ in $(seq 1 10); do
        if ! kill -0 "$pid" 2>/dev/null; then
            break
        fi
        sleep 1
    done

    if kill -0 "$pid" 2>/dev/null; then
        echo "进程未响应，强制杀死 PID: $pid"
        kill -9 "$pid"
    fi

    rm -f "$PID_FILE"
    echo "已停止"
}

status() {
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
        echo "运行中，PID: $(cat "$PID_FILE")"
    else
        local pid
        pid="$(pgrep -f "$PROC_PATTERN" | head -n 1)"
        if [ -n "$pid" ]; then
            echo "运行中，PID: $pid（未由本脚本启动或 PID 文件丢失）"
        else
            echo "未运行"
        fi
    fi
}

case "$1" in
    start)
        start
        ;;
    stop)
        stop
        ;;
    restart)
        stop
        sleep 1
        start
        ;;
    status)
        status
        ;;
    *)
        echo "用法: $0 {start|stop|restart|status}"
        exit 1
        ;;
esac
