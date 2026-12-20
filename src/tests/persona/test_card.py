from geralt.persona.card import card_html, image_for_state


def test_image_fallback_chain(tmp_path):
    assert image_for_state("dying", tmp_path) is None
    (tmp_path / "fine.svg").write_text("<svg/>", encoding="utf-8")
    assert image_for_state("dying", tmp_path) == tmp_path / "fine.svg"
    (tmp_path / "dying.png").write_bytes(b"\x89PNG")
    assert image_for_state("dying", tmp_path) == tmp_path / "dying.png"


def test_photo_wins_over_svg(tmp_path):
    (tmp_path / "happy.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "happy.jpg").write_bytes(b"\xff\xd8")
    assert image_for_state("happy", tmp_path) == tmp_path / "happy.jpg"


def test_card_html_applies_style(tmp_path):
    image = tmp_path / "sad.svg"
    image.write_text("<svg/>", encoding="utf-8")
    style = {"scale": 0.64, "grayscale": 0.8, "rotate_deg": -6, "opacity": 1.0}
    html = card_html(image, style, "sad", "I need <b>water</b>")
    assert "grayscale(0.8)" in html
    assert "scale(0.64)" in html
    assert "data:image/svg+xml;base64," in html
    assert ">Sad</div>" in html
    assert "&lt;b&gt;water&lt;/b&gt;" in html


def test_card_html_without_image_shows_emoji():
    style = {"scale": 1.0, "grayscale": 0.0, "rotate_deg": 0, "opacity": 1.0}
    assert "🌿" in card_html(None, style, "fine", "Hmm.")
