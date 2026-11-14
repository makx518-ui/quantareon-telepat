# Как выкладывать живого аватара (14.11.2026)

**main = то, что работает на Modal.** Здесь живой код аватара (снят с сервера 13.11 и сверен файл в файл),
переключатель призрака (`telepat/core/ghost_switch.py`) и карта входа для аватара
(`telepat/astro/entry_notes.py`).

Над аватаром работают несколько сессий. Правило, чтобы никто не затирал чужое:

1. Перед правкой — взять свежий main.
2. Свои изменения — сначала в GitHub (main или ветка → main).
3. Выкладывать на Modal **только из main**, задачей **Deploy live avatar from main** (`deploy-live.yml`):
   запуск вручную (Actions → Run workflow) или правкой файла `.github/deploy-live-trigger`.
   Она делает только `modal deploy` и ключи на Modal не трогает.
4. **Не выкладывать из своей рабочей папки** (`modal deploy` локально) — это затирает чужие правки.
5. **Не использовать `modal-deploy.yml`** — перед деплоем он переписывает ключи на Modal значениями из GitHub.

Проверка, что ничего не затёрто: в коде есть `telepat/astro/entry_notes.py` и `telepat/core/ghost_switch.py`,
а `/health` отдаёт `build_sha` того коммита main, который выкладывали.

Откат: `modal app rollback quantareon-telepat <версия>` (история: `modal app history quantareon-telepat`).
Модель судьи паузы `telepat/voice/models/smart-turn-v3.2-cpu.onnx` (8,7 МБ) лежит в репозитории — не удалять.
