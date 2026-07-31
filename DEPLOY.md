# Деплой VK-бота «Родник»

Инструкция для того, кто поднимает бота на сервере. Бот работает через
**Bot Long Poll** — публичный IP/домен и открытые порты НЕ нужны, нужен только
исходящий доступ в интернет (к `api.vk.com`) и постоянно запущенный процесс.

## Требования

- Python **3.11+**
- Исходящий интернет к `api.vk.com` (входящие порты не нужны)
- ~200 МБ под зависимости (в основном matplotlib)
- Linux или Windows — подойдёт любой

## 1. Установка

```bash
git clone <URL-репозитория> rodnik-bot
cd rodnik-bot

python3 -m venv .venv
source .venv/bin/activate           # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

## 2. Настройки (файл `.env`)

Скопировать шаблон и заполнить:

```bash
cp .env.example .env
```

Заполнить в `.env`:

| Переменная | Что это |
|------------|---------|
| `VK_TOKEN` | токен сообщества ВК (см. ниже, какие права нужны) |
| `ADMIN_VK_IDS` | числовые ID организаторов через запятую |
| `DIGEST_INTERVAL` | период сводок админу в секундах (по умолчанию 60; `0` — выключить) |
| `ADMIN_PASSWORD`, `DB_PATH` | нужны только старому веб-интерфейсу; для бота можно не трогать |

**Права токена ВК** (Управление сообществом → Работа с API → Ключи доступа,
тип «бессрочный»), отметить галки:
**Сообщения сообщества**, **Управление**, **Фотографии**, **Документы**.
И включить: Работа с API → Long Poll API (ВКЛ, последняя версия) →
«Типы событий» → «Входящие сообщения»; Сообщения → включены + «Возможности ботов».

## 3. Проверка перед запуском

```bash
python diag_vk.py
```

Скрипт проверит токен, Long Poll и права на вложения и напишет «🎉 ВСЁ ГОТОВО»
либо укажет, что поправить. Только после зелёного статуса запускать бота.

## 4. Запуск

```bash
python run_bot.py
```

Должно появиться «✅ VK-бот запущен». Напишите сообществу «Начать» — бот ответит.
Для боевого режима процесс должен работать постоянно (варианты ниже).

---

## Постоянная работа

### Linux (systemd) — рекомендуется

Создать `/etc/systemd/system/rodnik-bot.service`:

```ini
[Unit]
Description=VK bot Rodnik
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=rodnik
WorkingDirectory=/home/rodnik/rodnik-bot
ExecStart=/home/rodnik/rodnik-bot/.venv/bin/python run_bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

(подставить свои `User` и пути). Затем:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now rodnik-bot
sudo systemctl status rodnik-bot     # проверить
journalctl -u rodnik-bot -f          # смотреть логи
```

### Linux (быстро, без systemd)

```bash
nohup .venv/bin/python run_bot.py > bot.log 2>&1 &
```

### Windows

- Простейше: `python run_bot.py` в открытом окне (пока окно живо — бот работает).
- Как служба: поставить **NSSM** (`nssm install RodnikBot`), указать
  `python.exe` из venv и аргумент `run_bot.py`, рабочую папку — папку проекта.
  Служба сама переживёт перезагрузку.

---

## База данных и бэкапы

- Вся информация (участники, голоса, записи) хранится в **`events.db`** —
  файл SQLite рядом с кодом. Он **создаётся автоматически** при первом запуске.
- `events.db` **не** в git (в `.gitignore`) — на сервере это боевая база,
  её не перезаписывать при обновлениях.
- **Бэкап** — просто копировать файл `events.db` (например, ежедневно cron'ом):
  ```bash
  cp events.db backups/events-$(date +%F).db
  ```

## Обновление версии

```bash
cd rodnik-bot
git pull
.venv/bin/pip install -r requirements.txt   # если менялись зависимости
sudo systemctl restart rodnik-bot            # или перезапустить процесс
```

`events.db` при этом не трогается — данные сохраняются.

## Если что-то пошло не так

- В переписке с ботом всегда работают команды `/reset` (сбросить застрявший
  диалог) и `/start` (главное меню).
- Ошибка `VK API Error 15` — у токена не хватает права; прогнать `python diag_vk.py`.
- Логи бота: `journalctl -u rodnik-bot -f` (systemd) или файл `bot.log`.

> Старый веб-интерфейс (`main.py`, `static/`) для бота **не нужен** — можно не
> запускать. Он лежит в репозитории как запасной вариант и работает с той же базой.
