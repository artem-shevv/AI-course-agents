"""Один реальный запрос: проверка tool_calls и usage перед практикой."""

from __future__ import annotations

import asyncio
import json

from openai import APIConnectionError, APIStatusError

from practice_config import create_client, load_provider_settings


async def main() -> None:
    settings = load_provider_settings()
    schema = {
        "type": "function",
        "function": {
            "name": "count_places",
            "description": "Количество мест Ростова указанного вида.",
            "parameters": {
                "type": "object",
                "properties": {"kind": {"type": "string", "enum": ["pharmacy"]}},
                "required": ["kind"],
                "additionalProperties": False,
            },
        },
    }
    print("Модель:", settings.model)
    print("API:", settings.base_url)
    print("Провайдер:", settings.provider, "; fallback выключен")
    async with create_client(settings) as client:
        answer = await client.chat.completions.create(
            model=settings.model,
            messages=[
                {"role": "system", "content": "Для ответа обязательно запроси count_places(kind='pharmacy'). Число не придумывай."},
                {"role": "user", "content": "Сколько в Ростове аптек?"},
            ],
            tools=[schema],
            # streamlake/fp8 не поддерживает принудительный function/required.
            tool_choice="auto",
            max_tokens=256,
            **settings.chat_options,
        )

    calls = answer.choices[0].message.tool_calls
    if not calls or calls[0].function.name != "count_places":
        raise RuntimeError("Провайдер не вернул ожидаемый tool_call.")
    if json.loads(calls[0].function.arguments) != {"kind": "pharmacy"}:
        raise RuntimeError("Аргументы инструмента не соответствуют проверочному запросу.")
    if answer.usage is None or answer.usage.prompt_tokens <= 0:
        raise RuntimeError("Провайдер не вернул корректный usage; учёт расхода невозможен.")
    print("tool_calls: OK; функция только запрошена, ещё не исполнена")
    print("usage:", answer.usage.prompt_tokens, "вход;", answer.usage.completion_tokens, "выход")
    print("Проверка провайдера пройдена.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except APIStatusError as exc:
        hints = {
            401: "Проверьте ключ и соответствие выбранному провайдеру.",
            403: "Проверьте доступ аккаунта, проекта и региона к API.",
            404: "Проверьте доступность закреплённой модели и провайдера в Polza.",
            429: "Проверьте баланс и ограничения частоты запросов.",
        }
        raise SystemExit(
            f"API вернул HTTP {exc.status_code}. "
            + hints.get(exc.status_code, "Проверьте поддержку параметров и состояние провайдера.")
        ) from None
    except APIConnectionError:
        raise SystemExit("Не удалось соединиться с API; проверьте адрес и доступность сервиса.") from None
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
