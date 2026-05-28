from openIA.rewrite_news import _find_locality_hashtags, _normalize_locality_title


def test_find_locality_hashtags_detects_new_localities():
    hashtags = _find_locality_hashtags(
        "Capturan a profugo de 35 anos en Salvador Mazza",
        "El operativo fue en barrio San Martin de Salvador Mazza",
    )

    assert hashtags == ["#SalvadorMazza"]


def test_find_locality_hashtags_distinguishes_both_rosarios():
    hashtags = _find_locality_hashtags(
        "Habra conciertos en Rosario de Lerma y Rosario de la Frontera",
        "",
    )

    assert hashtags == ["#RosarioDeLerma", "#RosarioDeLaFrontera"]


def test_normalize_locality_title_moves_hashtag_to_front():
    normalized = _normalize_locality_title(
        "Detenido en Villa Lavalle por robo #Capital",
        "Detenido en Villa Lavalle por robo en Capital",
        "",
    )

    assert normalized == "#Capital Detenido en Villa Lavalle por robo"


def test_normalize_locality_title_removes_repeated_leading_locality():
    normalized = _normalize_locality_title(
        "Cafayate: Detienen a dos hombres con droga #Cafayate",
        "Procedimiento por microtrafico en Cafayate",
        "",
    )

    assert normalized == "#Cafayate Detienen a dos hombres con droga"


def test_normalize_locality_title_prefixes_multiple_localities():
    normalized = _normalize_locality_title(
        "Conciertos gratuitos de la Sinfonica en Salta Capital y Rosario de Lerma",
        "Conciertos gratuitos de la Sinfonica en Salta Capital y Rosario de Lerma",
        "",
    )

    assert normalized == "#Capital #RosarioDeLerma Conciertos gratuitos de la Sinfonica en Salta Capital y Rosario de Lerma"
