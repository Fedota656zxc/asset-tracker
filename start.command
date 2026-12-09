#!/bin/bash
# «Мои активы» для macOS: двойной клик запускает сервер и открывает браузер.
cd "$(dirname "$0")"
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
  python3 server/server.py
else
  echo "Нужен Python 3. Скачайте его с https://www.python.org/downloads/macos/ и установите,"
  echo "потом снова дважды нажмите start.command."
  open "https://www.python.org/downloads/macos/"
fi
echo
read -n 1 -s -r -p "Сервер остановлен. Нажмите любую клавишу, чтобы закрыть окно."
