from types import SimpleNamespace

import pytest

from pipeline.categorization.news_category_classifier import NewsCategoryClassifier


class _FakeCompletions:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = 0
        self.last_kwargs = None

    def create(self, **kwargs):
        self.calls += 1
        self.last_kwargs = kwargs
        if self.error is not None:
            raise self.error
        return self.response


def _make_client(response=None, error=None):
    completions = _FakeCompletions(response=response, error=error)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    client._completions = completions
    return client


def _safe_classify(classifier, title, excerpt=None):
    try:
        result = classifier.classify_news(title, excerpt)
    except Exception as exc:  # pragma: no cover - explicit safety assertion
        pytest.fail(f"classify_news lanzo excepcion: {exc}")
    assert isinstance(result, list)
    assert len(result) <= 1
    return result


def test_heuristic_police_detection():
    client = _make_client(response={"choices": [{"message": {"content": '{"category":"Salta"}'}}]})
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(classifier, "Detuvieron a un hombre por homicidio en Oran")

    assert result == ["e278b6f7-9daf-41e1-8498-7f1a812990cc"]
    assert client._completions.calls == 0


def test_heuristic_sports_detection():
    client = _make_client(response={"choices": [{"message": {"content": '{"category":"Salta"}'}}]})
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(classifier, "Gran partido de futbol por el campeonato local")

    assert result == ["54430c17-c623-4df7-ae39-8c99152b6389"]
    assert client._completions.calls == 0


def test_operativo_descacharrado_is_salta():
    client = _make_client(response={"choices": [{"message": {"content": '{"category":"Salta"}'}}]})
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(
        classifier,
        "Con buena respuesta vecinal se realizo el operativo de descacharrado en J.M. de Rosas",
    )

    assert result == ["0d80fe16-527a-4e1e-89e3-6a85d1dc22bd"]
    assert client._completions.calls == 0


def test_ai_fallback():
    response = {
        "choices": [
            {
                "message": {
                    "content": "Sure! Here is the result:\n\n{\"category\":\"Salta\"}\n"
                }
            }
        ]
    }
    client = _make_client(response=response)
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(
        classifier,
        "Presentaron nuevos detalles del programa",
        "La actividad se realizara esta semana con agenda abierta.",
    )

    assert result == ["0d80fe16-527a-4e1e-89e3-6a85d1dc22bd"]
    assert client._completions.calls == 1
    assert client._completions.last_kwargs["model"] == "gemini-3.1-flash-lite"
    assert client._completions.last_kwargs["temperature"] == 0
    assert client._completions.last_kwargs["max_tokens"] == 50
    assert client._completions.last_kwargs["timeout"] == 5
    user_message = client._completions.last_kwargs["messages"][1]["content"]
    assert "Titulo:" in user_message
    assert "Extracto:" in user_message


def test_cache_hit():
    response = {
        "choices": [
            {
                "message": {
                    "content": '{"category":"Salta"}'
                }
            }
        ]
    }
    client = _make_client(response=response)
    classifier = NewsCategoryClassifier(client)

    result_1 = _safe_classify(classifier, "Presentaron balance para jovenes")
    result_2 = _safe_classify(classifier, "Presentaron balance para jóvenes")

    assert result_1 == ["0d80fe16-527a-4e1e-89e3-6a85d1dc22bd"]
    assert result_2 == ["0d80fe16-527a-4e1e-89e3-6a85d1dc22bd"]
    assert client._completions.calls == 1


def test_ai_uses_excerpt_for_ambiguous_police_news():
    response = {
        "choices": [
            {
                "message": {
                    "content": '{"category":"Policiales"}'
                }
            }
        ]
    }
    client = _make_client(response=response)
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(
        classifier,
        "Avanza una investigacion en el norte provincial",
        "La causa sumo nuevas pruebas y se esperan medidas judiciales.",
    )

    assert result == ["e278b6f7-9daf-41e1-8498-7f1a812990cc"]
    assert client._completions.calls == 1
    assert "La causa sumo nuevas pruebas" in client._completions.last_kwargs["messages"][1]["content"]


def test_invalid_ai_json():
    response = {
        "choices": [
            {
                "message": {
                    "content": "Resultado:\n\n{category: Policiales}\n"
                }
            }
        ]
    }
    client = _make_client(response=response)
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(classifier, "Reunion institucional sin categoria obvia")

    assert result == ["0d80fe16-527a-4e1e-89e3-6a85d1dc22bd"]


def test_api_failure():
    client = _make_client(error=RuntimeError("OpenAI unavailable"))
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(classifier, "Reunion institucional sin categoria obvia")

    assert result == ["0d80fe16-527a-4e1e-89e3-6a85d1dc22bd"]


def test_timeout():
    client = _make_client(error=TimeoutError("request timeout"))
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(classifier, "Reunion institucional sin categoria obvia")

    assert result == ["0d80fe16-527a-4e1e-89e3-6a85d1dc22bd"]


def test_old_categories_are_not_valid_ai_results():
    response = {
        "choices": [
            {
                "message": {
                    "content": '{"category":"Sabias Que"}'
                }
            }
        ]
    }
    client = _make_client(response=response)
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(classifier, "Curiosidad sobre tecnologia e inteligencia artificial")

    assert result == ["0d80fe16-527a-4e1e-89e3-6a85d1dc22bd"]


def test_classify_title_wrapper_remains_available():
    classifier = NewsCategoryClassifier(openai_client=None)

    result = classifier.classify_title("Gran partido de futbol por el campeonato local")

    assert result == ["54430c17-c623-4df7-ae39-8c99152b6389"]
