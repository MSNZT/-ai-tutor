# Мобильный интерфейс AI Tutor

Единственный актуальный фронтенд: Svelte 5, TypeScript, Vite. Веб-приложение не зависит от SwiftUI. Общая инструкция установки и запуска находится в [README проекта](../README.md).

- `src/features/session/` — урок, ответы, транскрипт, состояние занятия.
- `src/audio/` — запись и отправка аудио, удержание микрофона, воспроизведение.
- `src/features/dashboard/`, `vocabulary/`, `settings/` — курс, словарь, профиль, память, прогресс.
- `src/shared/` — проверяемый протокол, API и общие компоненты.
- `tests/` — логика интерфейса, `e2e/` — проверки браузера.
- `dist/` — генерируемая сборка, не является исходником.

Обычный запуск из корня: `bash scripts/course_lan.sh`. Сервер сам собирает этот каталог и отдаёт `/ui/`; корневой HTTPS-адрес перенаправляет туда. Ручной режим разработки:

```bash
cd web-svelte
npm install
npm run dev
npm test
npm run check
npm run build
```

Сервер Vite слушает loopback, API проксирует на локальный Python HTTPS (порт 8443); на телефоне используй обычный HTTPS-адрес Mac. Не коммить `node_modules/`, `dist/`, отчёты Playwright.
