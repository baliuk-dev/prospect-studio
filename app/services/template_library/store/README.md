# Demo Studio 2.0 — сховище бібліотеки шаблонів

Дані бібліотеки (код — у `app/services/template_library/`). Стара Demo Studio сюди не дивиться.

```
library.lock.json                 випущені пакети: мітка -> {render, media} хеші
templates/<id>/<x.y.z>/           одна незмінна версія шаблону, маніфест template.json
shared/engine/<id>/<x.y.z>/       рушій руху й 3D (scroll-driven + JS fallback, завантажувач сцен)
shared/vendor/<id>/<x.y.z>/       сторонній код точних версій (погоджено: three 0.187.0)
shared/fonts/<id>/<x.y.z>/        веб-шрифти з Ґ Є І Ї ₴ (OFL), маніфест package.json
```

Усередині версії шаблону дозволені лише теки:
`sections/ components/ config/ styles/ scripts/ animations/ scene/ images/ models/` (роль render),
`previews/` (media — прев'ю вітрини, можна перезняти без нової версії), `licenses/` (тексти ліцензій).
Усередині спільного пакета: `files/`, `licenses/`, `source/`.

Правила:
- кожен файл записано в маніфесті з sha256 і розміром; незадекларованих файлів, посилань і `..` немає;
- жодних CDN і зовнішніх адрес; кожне зображення, шрифт, модель має запис про ліцензію;
- випущена версія незмінна: будь-яка зміна — нова версія (`library.lock.json` це перевіряє);
- демо закріплює `template + version + package_hash` і відтворюється точно (`snapshot.take`).

Команди: `python -m app.services.template_library status | seal <тека-чернетки> | release | snapshot <id> <version> <файл.zip>`.
