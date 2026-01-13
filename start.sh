#!/bin/bash

# Call Transcriber - Start Script
# Запускает whisper-server и Python server

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WHISPER_DIR="$SCRIPT_DIR/whisper.cpp"
SERVER_DIR="$SCRIPT_DIR/server"
LOG_DIR="$SCRIPT_DIR/logs"
PID_DIR="$SCRIPT_DIR/.pids"

# Цвета
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

# Создаём директории
mkdir -p "$LOG_DIR" "$PID_DIR"

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}   Call Transcriber - Starting...${NC}"
echo -e "${GREEN}========================================${NC}"

# Проверяем что whisper-server существует
if [ ! -f "$WHISPER_DIR/build/bin/whisper-server" ]; then
    echo -e "${RED}Error: whisper-server not found${NC}"
    echo "Run: cd whisper.cpp && cmake -B build && cmake --build build"
    exit 1
fi

# Проверяем модель
if [ ! -f "$WHISPER_DIR/models/ggml-large-v3.bin" ]; then
    echo -e "${RED}Error: Whisper model not found${NC}"
    echo "Run: cd whisper.cpp && bash ./models/download-ggml-model.sh large-v3"
    exit 1
fi

# Проверяем venv
if [ ! -d "$SERVER_DIR/venv" ]; then
    echo -e "${RED}Error: Python venv not found${NC}"
    echo "Run: cd server && python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt"
    exit 1
fi

# Останавливаем старые процессы если есть
"$SCRIPT_DIR/stop.sh" --quiet 2>/dev/null

# Запускаем whisper-server
echo -e "${YELLOW}Starting whisper-server...${NC}"
"$WHISPER_DIR/build/bin/whisper-server" \
    -m "$WHISPER_DIR/models/ggml-large-v3.bin" \
    --host 127.0.0.1 \
    --port 8178 \
    > "$LOG_DIR/whisper-server.log" 2>&1 &
WHISPER_PID=$!
echo $WHISPER_PID > "$PID_DIR/whisper-server.pid"

# Ждём пока whisper-server загрузит модель
echo -e "${YELLOW}Waiting for whisper-server to load model...${NC}"
sleep 5

# Проверяем что whisper-server запустился
if ! kill -0 $WHISPER_PID 2>/dev/null; then
    echo -e "${RED}Error: whisper-server failed to start${NC}"
    echo "Check logs: $LOG_DIR/whisper-server.log"
    osascript -e 'display notification "Whisper server не запустился" with title "Wishper" subtitle "Ошибка" sound name "Basso"'
    exit 1
fi
echo -e "${GREEN}✓ whisper-server running (PID: $WHISPER_PID)${NC}"

# Запускаем Python server
echo -e "${YELLOW}Starting Python server...${NC}"
cd "$SERVER_DIR"
source venv/bin/activate
python server.py > "$LOG_DIR/python-server.log" 2>&1 &
PYTHON_PID=$!
echo $PYTHON_PID > "$PID_DIR/python-server.pid"

# Ждём запуска
sleep 2

# Проверяем что Python server запустился
if ! kill -0 $PYTHON_PID 2>/dev/null; then
    echo -e "${RED}Error: Python server failed to start${NC}"
    echo "Check logs: $LOG_DIR/python-server.log"
    osascript -e 'display notification "Python server не запустился" with title "Wishper" subtitle "Ошибка" sound name "Basso"'
    exit 1
fi
echo -e "${GREEN}✓ Python server running (PID: $PYTHON_PID)${NC}"

# Запускаем Dashboard
echo -e "${YELLOW}Starting Dashboard...${NC}"
python dashboard.py > "$LOG_DIR/dashboard.log" 2>&1 &
DASHBOARD_PID=$!
echo $DASHBOARD_PID > "$PID_DIR/dashboard.pid"

sleep 1

if ! kill -0 $DASHBOARD_PID 2>/dev/null; then
    echo -e "${YELLOW}Warning: Dashboard failed to start (optional)${NC}"
else
    echo -e "${GREEN}✓ Dashboard running (PID: $DASHBOARD_PID)${NC}"
fi

echo ""
echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}   All services started!${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo "Whisper server: http://127.0.0.1:8178"
echo "WebSocket server: ws://localhost:9847"
echo "Dashboard: http://localhost:9849"
echo ""
echo "Logs:"
echo "  - $LOG_DIR/whisper-server.log"
echo "  - $LOG_DIR/python-server.log"
echo "  - $LOG_DIR/dashboard.log"
echo ""
echo -e "To stop: ${YELLOW}./stop.sh${NC}"

# macOS notification
osascript -e 'display notification "Wishper запущен" with title "Wishper" subtitle "Dashboard открыт" sound name "Glass"'

# Открываем Dashboard в браузере
open "http://localhost:9849"
