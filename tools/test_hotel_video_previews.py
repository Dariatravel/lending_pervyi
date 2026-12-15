from bs4 import BeautifulSoup
from prepare_hotel_video_previews import prepare


def test_first_paint_badges_and_versioned_assets():
    versions = {"scripts.min.js": "newjs", "styles.min.css": "newcss"}
    source = """<link rel="stylesheet" href="../../styles.min.css?v=old"/>
    <section class="hotel-media-section"><div class="media-grid">
    <img src="photo.webp"><video><source src="one.mp4"></video><video src="two.webm"></video>
    <div class="video-embed"><video src="three.mov"></video></div></div></section>
    <video id="other"></video><script src="../../scripts.min.js?gallery=1&amp;v=old"></script>"""
    result = prepare(source, versions)
    assert prepare(result, versions) == result
    doc = BeautifulSoup(result, "html.parser")
    assert len(doc.select(".media-grid > .hotel-video-tile > video")) == 3
    assert not doc.select(".hotel-video-tile > img, .hotel-video-tile #other")
    assert doc.script["src"] == "../../scripts.min.js?gallery=1&v=newjs"
    assert doc.link["href"] == "../../styles.min.css?v=newcss"
