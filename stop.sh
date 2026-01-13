#!/bin/bash

# Call Transcriber - Stop Script
# Останавливает все сервисы
# Использование: ./stop.sh [--quiet]

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PID_DIR="$SCRIPT_DIR/.pids"
QUIET=false

if [ "$1" == "--quiet" ]; then
    QUIET=true
fi

# Цвета
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo -e "${YELLOW}========================================${NC}"
echo -e "${YELLOW}   Call Transcriber - Stopping...${NC}"
echo -e "${YELLOW}========================================${NC}"

stopped=0

# Останавливаем Dashboard
if [ -f "$PID_DIR/dashboard.pid" ]; then
    PID=$(cat "$PID_DIR/dashboard.pid")
    if kill -0 $PID 2>/dev/null; then
        kill $PID 2>/dev/null
        echo -e "${GREEN}✓ Dashboard stopped (PID: $PID)${NC}"
        stopped=1
    fi
    rm -f "$PID_DIR/dashboard.pid"
fi

# Останавливаем Python server
if [ -f "$PID_DIR/python-server.pid" ]; then
    PID=$(cat "$PID_DIR/python-server.pid")
    if kill -0 $PID 2>/dev/null; then
        kill $PID 2>/dev/null
        echo -e "${GREEN}✓ Python server stopped (PID: $PID)${NC}"
        stopped=1
    fi
    rm -f "$PID_DIR/python-server.pid"
fi

# Останавливаем whisper-server
if [ -f "$PID_DIR/whisper-server.pid" ]; then
    PID=$(cat "$PID_DIR/whisper-server.pid")
    if kill -0 $PID 2>/dev/null; then
        kill $PID 2>/dev/null
        echo -e "${GREEN}✓ whisper-server stopped (PID: $PID)${NC}"
        stopped=1
    fi
    rm -f "$PID_DIR/whisper-server.pid"
fi

# Проверяем есть ли ещё процессы по портам
WHISPER_PID=$(lsof -ti:8178 2>/dev/null)
if [ -n "$WHISPER_PID" ]; then
    kill $WHISPER_PID 2>/dev/null
    echo -e "${GREEN}✓ Killed process on port 8178${NC}"
    stopped=1
fi

PYTHON_PID=$(lsof -ti:9847 2>/dev/null)
if [ -n "$PYTHON_PID" ]; then
    kill $PYTHON_PID 2>/dev/null
    echo -e "${GREEN}✓ Killed process on port 9847${NC}"
    stopped=1
fi

DASHBOARD_PID=$(lsof -ti:9849 2>/dev/null)
if [ -n "$DASHBOARD_PID" ]; then
    kill $DASHBOARD_PID 2>/dev/null
    echo -e "${GREEN}✓ Killed process on port 9849${NC}"
    stopped=1
fi

if [ $stopped -eq 0 ]; then
    echo -e "${YELLOW}No running services found${NC}"
    if [ "$QUIET" = false ]; then
        osascript -e 'display notification "Сервисы не были запущены" with title "Wishper" sound name "Basso"'
    fi
else
    echo ""
    echo -e "${GREEN}All services stopped${NC}"
    if [ "$QUIET" = false ]; then
        osascript -e 'display notification "Все сервисы остановлены" with title "Wishper" subtitle "Выключено" sound name "Blow"'
    fi
fi
