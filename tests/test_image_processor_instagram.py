from PIL import Image

from utils.image_processor import normalize_for_instagram_safe_frame


def test_normalize_for_instagram_safe_frame_outputs_target_size(tmp_path):
    source_path = tmp_path / "wide.jpg"
    Image.new("RGB", (2000, 500), (255, 0, 0)).save(source_path)

    output_path = normalize_for_instagram_safe_frame(
        str(source_path),
        folder=str(tmp_path),
        target_size=(1080, 1350),
    )

    assert output_path is not None

    with Image.open(output_path) as img:
        assert img.size == (1080, 1350)
