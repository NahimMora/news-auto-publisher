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


def test_normalize_locality_title_omits_hashtags_for_multiple_localities():
    normalized = _normalize_locality_title(
        "Conciertos gratuitos de la Sinfonica en Salta Capital y Rosario de Lerma",
        "Conciertos gratuitos de la Sinfonica en Salta Capital y Rosario de Lerma",
        "",
    )

    assert normalized == "Conciertos gratuitos de la Sinfonica en Salta Capital y Rosario de Lerma"


def test_normalize_locality_title_drops_hashtag_lists_for_provincial_operations():
    normalized = _normalize_locality_title(
        "#Capital #Oran #Metan #Tartagal #JoaquinVGonzalez #Cafayate #GeneralGuemes #Pichanal #LasLajitas #RosarioDeLerma #RosarioDeLaFrontera #Embarcacion 7 capturados y 100 demorados en operativos provinciales",
        "7 capturados y 100 demorados en operativos provinciales",
        "Los procedimientos se realizaron en Capital, Oran, Metan, Tartagal, Joaquin V. Gonzalez, Cafayate, General Guemes, Pichanal, Las Lajitas, Rosario de Lerma, Rosario de la Frontera y Embarcacion.",
    )

    assert normalized == "7 capturados y 100 demorados en operativos provinciales"


def test_normalize_locality_title_does_not_trim_by_word_count():
    normalized = _normalize_locality_title(
        "Detuvieron a un hombre acusado de robar herramientas en una vivienda de zona norte",
        "Detuvieron a un hombre acusado de robar herramientas en una vivienda de zona norte",
        "",
    )

    assert normalized == "Detuvieron a un hombre acusado de robar herramientas en una vivienda de zona norte"
