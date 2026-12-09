#!/usr/bin/env bash
# Запуск демо одной командой (Linux/macOS): сервер (FastAPI, порт 8000) + интерфейс (Vite, порт 5173).
#   ./run.sh            — запустить и открыть /demo в браузере
#   ./run.sh --no-open  — не открывать браузер
# Ctrl+C останавливает оба процесса. При первом запуске сам создаёт .venv и ставит зависимости.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
BACKEND_PORT=8000
FRONTEND_PORT=5173
OPEN_BROWSER=1
[[ "${1:-}" == "--no-open" ]] && OPEN_BROWSER=0

say()  { printf '\033[1;34m▶ %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m! %s\033[0m\n' "$*"; }
fail() { printf '\033[1;31m✗ %s\033[0m\n' "$*"; exit 1; }

port_busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

# ---------- проверки ----------
command -v python3 >/dev/null || fail "Нет python3. Ubuntu: sudo apt install python3 python3-venv"
command -v npm >/dev/null     || fail "Нет npm (Node.js). Ubuntu: sudo apt install nodejs npm"

branch="$(git branch --show-current 2>/dev/null || true)"
[[ -n "$branch" ]] && say "Ветка git: $branch"

if [[ ! -x .venv/bin/python ]]; then
  say "Первый запуск: создаю окружение .venv и ставлю зависимости (несколько минут)"
  python3 -m venv .venv || fail "Не удалось создать .venv. Ubuntu: sudo apt install python3-venv"
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -e "backend[dev]" \
    || .venv/bin/pip install -q pydantic pydantic-settings fastapi "uvicorn[standard]" httpx sqlalchemy fpdf2 pytest
fi
# Зависимости, добавленные позже (БД и PDF-протокол): доставляем в уже созданное окружение.
if ! .venv/bin/python -c "import sqlalchemy, fpdf" 2>/dev/null; then
  say "Доставляю новые зависимости (sqlalchemy, fpdf2)"
  .venv/bin/pip install -q "sqlalchemy>=2" "fpdf2>=2.7" || fail "Не удалось установить sqlalchemy и fpdf2"
fi

if [[ ! -d frontend/node_modules ]]; then
  say "Первый запуск интерфейса: npm install"
  (cd frontend && npm install --no-audit --no-fund)
fi

port_busy "$BACKEND_PORT"  && fail "Порт $BACKEND_PORT занят — сервер уже запущен? Остановить: fuser -k $BACKEND_PORT/tcp"
port_busy "$FRONTEND_PORT" && fail "Порт $FRONTEND_PORT занят — интерфейс уже запущен? Остановить: fuser -k $FRONTEND_PORT/tcp"

if [[ -f llm_keys.json ]]; then
  say "Облачные модели: llm_keys.json найден"
else
  warn "llm_keys.json нет — будет только локальная модель (образец: llm_keys.example.json)"
fi
port_busy 11434 || warn "Ollama не отвечает на :11434 — локальная модель работать не будет (запуск: ollama serve)"

# ---------- запуск ----------
# При выходе (Ctrl+C, ошибка) останавливаем всё, что запустили.
cleanup() { trap - EXIT INT TERM; echo; say "Останавливаю..."; kill 0 2>/dev/null || true; }
trap cleanup EXIT INT TERM

say "Сервер: http://127.0.0.1:$BACKEND_PORT"
( cd backend && DEMO_MODE=true exec ../.venv/bin/python -m uvicorn app.main:app --reload --port "$BACKEND_PORT" ) \
  2>&1 | sed -u 's/^/[сервер] /' &

say "Интерфейс: http://localhost:$FRONTEND_PORT/demo (демо), http://localhost:$FRONTEND_PORT/r (рекрутер: recruiter@demo.local / demo)"
( cd frontend && exec npm run dev -- --port "$FRONTEND_PORT" --strictPort ) \
  2>&1 | sed -u 's/^/[интерфейс] /' &

# Ждём, пока оба ответят, и открываем страницу.
for _ in $(seq 1 60); do
  port_busy "$BACKEND_PORT" && port_busy "$FRONTEND_PORT" && break
  sleep 1
done
if port_busy "$BACKEND_PORT" && port_busy "$FRONTEND_PORT"; then
  say "Готово: http://localhost:$FRONTEND_PORT/demo   (Ctrl+C — остановить)"
  if (( OPEN_BROWSER )) && command -v xdg-open >/dev/null; then
    xdg-open "http://localhost:$FRONTEND_PORT/demo" >/dev/null 2>&1 || true
  fi
else
  warn "За 60 с что-то не запустилось — смотрите сообщения [сервер] / [интерфейс] выше"
fi

wait
