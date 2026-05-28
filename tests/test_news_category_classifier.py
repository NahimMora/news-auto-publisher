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


def _safe_classify(classifier, title):
    try:
        result = classifier.classify_title(title)
    except Exception as exc:  # pragma: no cover - explicit safety assertion
        pytest.fail(f"classify_title lanzo excepcion: {exc}")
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


def test_heuristic_entertainment_detection():
    client = _make_client(response={"choices": [{"message": {"content": '{"category":"Salta"}'}}]})
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(classifier, "Show de teatro y musica este viernes")

    assert result == ["a7c9b8d0-dd92-4041-af23-f8fbf8d91dc4"]
    assert client._completions.calls == 0


def test_heuristic_tech_detection():
    client = _make_client(response={"choices": [{"message": {"content": '{"category":"Salta"}'}}]})
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(classifier, "Curiosidad sobre tecnologia e inteligencia artificial")

    assert result == ["2306f9fa-5757-43c6-bca7-0d9f1d22e64d"]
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

    result = _safe_classify(classifier, "Anuncio oficial de la municipalidad para vecinos")

    assert result == ["0d80fe16-527a-4e1e-89e3-6a85d1dc22bd"]
    assert client._completions.calls == 1
    assert client._completions.last_kwargs["model"] == "gpt-4o-mini"
    assert client._completions.last_kwargs["temperature"] == 0
    assert client._completions.last_kwargs["max_tokens"] == 50
    assert client._completions.last_kwargs["timeout"] == 5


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

    result_1 = _safe_classify(classifier, "Anuncio oficial sobre obra publica")
    result_2 = _safe_classify(classifier, "Anuncio oficial sobre obra pública")

    assert result_1 == ["0d80fe16-527a-4e1e-89e3-6a85d1dc22bd"]
    assert result_2 == ["0d80fe16-527a-4e1e-89e3-6a85d1dc22bd"]
    assert client._completions.calls == 1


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

    assert result == []


def test_api_failure():
    client = _make_client(error=RuntimeError("OpenAI unavailable"))
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(classifier, "Reunion institucional sin categoria obvia")

    assert result == []


def test_timeout():
    client = _make_client(error=TimeoutError("request timeout"))
    classifier = NewsCategoryClassifier(client)

    result = _safe_classify(classifier, "Reunion institucional sin categoria obvia")

    assert result == []
