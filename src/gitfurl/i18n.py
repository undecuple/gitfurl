"""Stable keys for user-facing onboarding text, with English fallback."""
from __future__ import annotations

LANGUAGES = {"en": "English", "es": "Español", "ru": "Русский"}

# Each row is English, Spanish, Russian. None means use English.
_ROWS = {
    "title": ("Getting started", "Primeros pasos", "Начало работы"),
    "language": ("Choose your language", "Elige tu idioma", "Выберите язык"),
    "language_note": (
        "The guide is translated; the rest of the app is currently in English.",
        "La guía está traducida; el resto de la aplicación está en inglés.",
        "Руководство переведено; остальная часть приложения пока на английском."),
    "back": ("Back", "Atrás", "Назад"),
    "next": ("Next", "Siguiente", "Далее"),
    "skip": ("Skip guide", "Omitir guía", "Пропустить"),
    "finish": ("Finish", "Finalizar", "Готово"),
    "page": ("Page {page} of {total}", "Página {page} de {total}", "Страница {page} из {total}"),
    "purpose.title": ("Build on Linux", "Instala en Linux", "Установка в Linux"),
    "purpose.body": (
        "Gitfurl helps you install Windows software you already have. "
        "It does not find or download installers for you.",
        "Gitfurl te ayuda a instalar programas de Windows que ya tienes. "
        "No busca ni descarga instaladores.",
        "Gitfurl помогает установить программы Windows, которые у вас уже есть. "
        "Он не ищет и не загружает установщики."),
    "space.title": ("Prepare your build space", "Prepara tu espacio", "Подготовьте пространство"),
    "space.body": (
        "A Wine prefix is a separate folder for Windows files and settings. "
        "It is not a security sandbox. Only use installers you trust.",
        "Un prefijo de Wine es una carpeta separada para archivos y ajustes de Windows. "
        "No es un entorno aislado de seguridad. Usa solo instaladores de confianza.",
        "Префикс Wine — отдельная папка для файлов и настроек Windows. "
        "Это не защитная песочница. Используйте только доверенные установщики."),
    "installer.title": ("Choose your installer", "Elige tu instalador", "Выберите установщик"),
    "installer.body": (
        "Choose the installer file you already have. Keep any accompanying archives "
        "beside it. Gitfurl checks the files and proposes an installation method.",
        "Elige el archivo de instalación que ya tienes. Deja los archivos asociados "
        "junto a él. Gitfurl los comprueba y propone un método de instalación.",
        "Выберите имеющийся файл установщика. Оставьте сопутствующие архивы рядом. "
        "Gitfurl проверит файлы и предложит способ установки."),
    "pieces.title": ("Choose your pieces", "Elige los componentes", "Выберите компоненты"),
    "pieces.body": (
        "Some installers offer optional components. Gitfurl can control supported "
        "choices, but custom scripts may require the original installer wizard.",
        "Algunos instaladores ofrecen componentes opcionales. Gitfurl controla las "
        "opciones compatibles, pero los scripts personalizados pueden requerir el asistente original.",
        "Некоторые установщики предлагают дополнительные компоненты. Gitfurl управляет "
        "поддерживаемыми вариантами, но для особых сценариев может потребоваться исходный мастер."),
    "review.title": ("Review and build", "Revisa e instala", "Проверьте и установите"),
    "review.body": (
        "Review the plan before approving it. During installation you can follow the "
        "activity and logs or stop the run. A successful exit does not prove the program works. "
        "This guide never starts an installation.",
        "Revisa el plan antes de aprobarlo. Durante la instalación puedes seguir la "
        "actividad y los registros o detenerla. Un resultado correcto no garantiza que "
        "el programa funcione. Esta guía nunca inicia una instalación.",
        "Проверьте план перед подтверждением. Во время установки можно следить за "
        "ходом работы и журналами или остановить процесс. Успешное завершение не "
        "гарантирует работу программы. Это руководство не запускает установку."),
}

CATALOGS = {
    language: {key: row[i] for key, row in _ROWS.items() if row[i] is not None}
    for i, language in enumerate(LANGUAGES)
}


def tr(language: str, key: str, **values) -> str:
    """Look up a translated string, falling back to English for missing entries."""
    message = CATALOGS.get(language, {}).get(key, CATALOGS["en"].get(key, key))
    return message.format(**values)
