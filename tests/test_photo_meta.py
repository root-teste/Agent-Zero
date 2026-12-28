"""Metadados de imagens e ampliação do DNS no OSINT."""
import io

import pytest
from PIL import ExifTags, Image, PngImagePlugin

from core.toolbox import file_tools
from core.recon import osint, photo_meta


def jpeg(base=None, sub=None, gps=None, **save) -> bytes:
    exif = Image.Exif()
    for tag, value in (base or {}).items():
        exif[ExifTags.Base[tag]] = value
    if sub:
        exif[ExifTags.IFD.Exif] = {ExifTags.Base[k]: v for k, v in sub.items()}
    if gps:
        exif[ExifTags.IFD.GPSInfo] = gps
    out = io.BytesIO()
    Image.new("RGB", (40, 30)).save(out, "JPEG", exif=exif, **save)
    return out.getvalue()


G = ExifTags.GPS


def test_reads_camera_date_and_south_west_gps():
    r = photo_meta.inspect(jpeg({"Make": "Canon", "Model": "R6"}, {"DateTimeOriginal": "2026:03:10 14:00:00"},
                                {G.GPSLatitudeRef: "S", G.GPSLatitude: (23.0, 33.0, 0.0), G.GPSLongitudeRef: "W",
                                 G.GPSLongitude: (46.0, 38.0, 0.0), G.GPSDateStamp: "2026:03:10"}))
    m = r["metadata"]
    assert (m["camera_make"], m["camera_model"], m["taken"]) == ("Canon", "R6", "2026:03:10 14:00:00")
    assert (m["gps"]["lat"], m["gps"]["lon"]) == (-23.55, -46.633333)
    assert r["signals"] == [] and (r["width"], r["height"]) == (40, 30)


def test_flags_editing_and_dates_that_do_not_match():
    r = photo_meta.inspect(jpeg({"Software": "Adobe Photoshop 27", "DateTime": "2026:05:01 10:00:00"},
                                {"DateTimeOriginal": "2026:03:10 14:00:00"},
                                {G.GPSLatitudeRef: "N", G.GPSLatitude: (10.0, 0.0, 0.0), G.GPSLongitudeRef: "E",
                                 G.GPSLongitude: (10.0, 0.0, 0.0), G.GPSDateStamp: "2025:01:01"}))
    text = " | ".join(r["signals"])
    assert "Photoshop" in text and "modificado depois" in text and "GPS não bate" in text


def test_future_date_and_missing_metadata():
    assert "futuro" in photo_meta.inspect(jpeg(sub={"DateTimeOriginal": "2099:01:01 00:00:00"}))["signals"][0]
    r = photo_meta.inspect(jpeg())
    assert r["metadata"] == {} and "não prova nada" in r["signals"][0]


def test_png_generator_and_xmp():
    info = PngImagePlugin.PngInfo()
    info.add_text("parameters", "a cat, Steps: 20")
    out = io.BytesIO()
    Image.new("RGB", (5, 5)).save(out, "PNG", pnginfo=info)
    assert any("IA" in s for s in photo_meta.inspect(out.getvalue())["signals"])
    xmp = b'<x><rdf:Description xmp:CreatorTool="GIMP 3" photoshop:DateCreated="2026-02-01T10:00:00"/></x>'
    r = photo_meta.inspect(jpeg(xmp=xmp))
    assert r["metadata"]["software"] == "GIMP 3" and any("editor" in s for s in r["signals"])


@pytest.mark.parametrize("data", [b"", b"nada", b"\xff\xd8\xff\xe0quebrado", b"<svg/>"])
def test_broken_files_give_a_clear_error(data):
    with pytest.raises(osint.OsintError, match="JPEG"):
        photo_meta.inspect(data)


def test_broken_gps_is_ignored():
    r = photo_meta.inspect(jpeg(gps={G.GPSLatitudeRef: "S", G.GPSLatitude: (0.0, 0.0, 0.0), G.GPSLongitudeRef: "W",
                                     G.GPSLongitude: (0.0, 0.0, 0.0)}))
    assert "gps" not in r["metadata"]


def test_local_photo_only_from_allowed_folders(tmp_path, monkeypatch):
    allowed = tmp_path / "ok"
    allowed.mkdir()
    (allowed / "a.jpg").write_bytes(jpeg({"Make": "Canon"}))
    (tmp_path / "fora.jpg").write_bytes(jpeg())
    monkeypatch.setenv("AGENT_FILE_ROOTS", str(allowed))
    assert photo_meta.photo("a.jpg")["metadata"]["camera_make"] == "Canon"
    with pytest.raises(file_tools.FileBlocked):
        photo_meta.photo(str(tmp_path / "fora.jpg"))


def test_photo_from_url_uses_the_guarded_request(monkeypatch):
    monkeypatch.setattr(osint, "_direct", lambda url, limit: (type("R", (), {"status_code": 200, "url": url}), jpeg()))
    assert photo_meta.photo("https://exemplo.com/a.jpg")["url"] == "https://exemplo.com/a.jpg"
    with pytest.raises(osint.OsintError):
        monkeypatch.undo()
        photo_meta.photo("http://10.20.0.90/a.jpg")


def test_dns_lists_services_and_dnssec(monkeypatch):
    answers = {("exemplo.com", "MX"): ["1 aspmx.l.google.com."], ("exemplo.com", "DS"): ["1 13 2 AB"],
               ("_mta-sts.exemplo.com", "TXT"): ["v=STSv1; id=1"]}
    monkeypatch.setattr(osint, "_doh", lambda name, rtype: answers.get((name, rtype), []))
    r = osint.dns_records("exemplo.com")
    assert r["services"] == ["Google Workspace"] and r["dnssec"] and r["mta_sts"]


def test_subdomains_separates_active_broken_and_internal(monkeypatch):
    names = ["exemplo.com", "www.exemplo.com", "velho.exemplo.com", "nas.exemplo.com", "nada.exemplo.com", "erro.exemplo.com"]
    monkeypatch.setattr(osint, "certs", lambda t: {"target": "exemplo.com", "names": [{"name": n} for n in names],
                                                   "names_total": 6, "url": "u"})
    answers = {("www.exemplo.com", "A"): ["8.8.8.8"], ("nas.exemplo.com", "A"): ["10.0.0.5"],
               ("velho.exemplo.com", "CNAME"): ["sumiu.servico.net."]}

    def doh(name, rtype):
        if name.startswith("erro"):
            raise osint.OsintError("fora")
        return answers.get((name, rtype), [])
    monkeypatch.setattr(osint, "_doh", doh)
    r = osint.subdomains("exemplo.com")
    assert [a["name"] for a in r["active"]] == ["www.exemplo.com", "nas.exemplo.com"]
    assert r["broken_alias"] == [{"name": "velho.exemplo.com", "alias": "sumiu.servico.net"}]
    assert r["lookup_failed"] == 1 and len(r["findings"]) == 2 and "nas.exemplo.com" in r["findings"][1]
