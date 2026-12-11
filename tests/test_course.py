from pathlib import Path

from ai_web_scraper.document.course import (
    CourseEntry,
    course_title,
    prefixed_slug,
    write_course_index,
)


def test_prefixed_slug_keeps_input_order() -> None:
    assert prefixed_slug("http-caching", 1, 12) == "01-http-caching"
    assert prefixed_slug("images", 12, 12) == "12-images"
    assert prefixed_slug("page", 3, 100) == "003-page"


def test_course_index_concatenates_in_url_order(tmp_path: Path) -> None:
    md_dir = tmp_path / "MD"
    md_dir.mkdir()
    (md_dir / "01-alpha.md").write_text("# Alpha\n\nKeep alpha wording.\n", encoding="utf-8")
    (md_dir / "02-beta.md").write_text(
        "# Beta\n\n![Schema](../assets/02-beta/image_001.png)\n\nKeep beta wording.\n",
        encoding="utf-8",
    )
    entries = [
        CourseEntry(order=2, url="https://example.com/b", slug="02-beta", title="Beta"),
        CourseEntry(order=1, url="https://example.com/a", slug="01-alpha", title="Alpha"),
        CourseEntry(order=3, url="https://example.com/gone", error="404"),
    ]
    index = write_course_index(tmp_path, entries, pdf=False, title="Course pack")
    assert index is not None
    text = index.read_text(encoding="utf-8")
    assert text.startswith("# Course pack")
    assert text.index("Alpha") < text.index("Beta")
    assert text.index("Keep alpha wording.") < text.index("Keep beta wording.")
    assert "[Alpha](#01-alpha)" in text
    assert "[Beta](#02-beta)" in text
    assert "*Failed:* `https://example.com/gone`" in text
    assert "](../assets/02-beta/image_001.png)" in text
    meta = (tmp_path / "JSON" / "index.json").read_text(encoding="utf-8")
    assert "https://example.com/a" in meta
    assert meta.index("https://example.com/a") < meta.index("https://example.com/b")


def test_single_page_does_not_write_index(tmp_path: Path) -> None:
    md_dir = tmp_path / "MD"
    md_dir.mkdir()
    (md_dir / "lesson.md").write_text("# One\n", encoding="utf-8")
    entries = [CourseEntry(order=1, url="https://example.com/one", slug="lesson", title="One")]
    assert write_course_index(tmp_path, entries, pdf=False) is None
    assert not (md_dir / "index.md").exists()


def test_course_title_from_folder() -> None:
    assert course_title(Path("output")) == "Index"
    assert course_title(Path("/tmp/zerocoder-lesson")) == "zerocoder lesson"
