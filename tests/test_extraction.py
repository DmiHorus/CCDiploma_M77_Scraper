from ai_web_scraper.document.markdown import document_to_markdown
from ai_web_scraper.exceptions import ExtractionError
from ai_web_scraper.extraction.extractor import extract_document
from ai_web_scraper.language import detect_language
from ai_web_scraper.models import CodeBlock, FormulaBlock, HeadingBlock, ListBlock, TableBlock
from tests.conftest import read_fixture

import pytest


def test_static_article_preserves_structure_and_links() -> None:
    html = read_fixture("static_article.html")
    doc = extract_document(html, "https://example.com/lesson-1", primary="dom")
    markdown = document_to_markdown(doc)
    assert doc.title == "Lesson 1: HTTP caching"
    assert any(isinstance(b, HeadingBlock) and b.level == 2 and "Freshness" in b.text for b in doc.blocks)
    assert "[RFC 9111](https://example.com/rfc/9111)" in markdown
    assert "max-age value 3600" in markdown
    assert "Do not serve stale content" in markdown


def test_navigation_removed_but_warning_kept() -> None:
    html = read_fixture("with_nav.html")
    doc = extract_document(html, "https://example.com/nav", primary="dom")
    markdown = document_to_markdown(doc)
    assert "Keep this lesson" in markdown
    assert "wear goggles" in markdown
    assert "Pricing" not in markdown
    assert "Accept cookies" not in markdown
    assert "Copyright 2026" not in markdown


def test_code_inside_list_and_escaped_pre_is_preserved() -> None:
    html = """
    <html><body><article>
      <h1>FAQ assistant</h1>
      <details>
        <summary>Код загрузчика</summary>
        <ol class="numbered-list">
          <li>Проверь каталог
            <pre class="code code-wrap">&lt;code class="language-Python"&gt;if not os.path.isdir(directory):
    return docs&lt;/code&gt;</pre>
          </li>
        </ol>
      </details>
    </article></body></html>
    """
    doc = extract_document(html, "https://example.com/faq", primary="dom")
    markdown = document_to_markdown(doc)
    codes = [b for b in doc.blocks if isinstance(b, CodeBlock)]
    assert codes and "os.path.isdir(directory)" in codes[0].code
    assert codes[0].language and codes[0].language.lower() == "python"
    assert "os.path.isdir" in markdown
    assert "&lt;code" not in markdown


def test_code_and_tables_preserved() -> None:
    html = read_fixture("code_and_table.html")
    doc = extract_document(html, "https://example.com/code", primary="dom")
    codes = [b for b in doc.blocks if isinstance(b, CodeBlock)]
    tables = [b for b in doc.blocks if isinstance(b, TableBlock)]
    assert codes and "print(\"hello\")" in codes[0].code
    assert codes[0].language == "python"
    assert tables and tables[0].headers == ["n", "mean"]
    assert ["10", "4.2"] in tables[0].rows


def test_mathjax_latex_extracted() -> None:
    html = read_fixture("mathjax.html")
    doc = extract_document(html, "https://example.com/math", primary="dom")
    formulas = [b for b in doc.blocks if isinstance(b, FormulaBlock)]
    latex = " ".join(b.latex for b in formulas)
    assert "E = mc^2" in latex
    assert "a^2 + b^2 = c^2" in latex
    markdown = document_to_markdown(doc)
    assert "$$" in markdown


def test_katex_annotation_extracted() -> None:
    html = read_fixture("katex.html")
    doc = extract_document(html, "https://example.com/katex", primary="dom")
    formulas = [b for b in doc.blocks if isinstance(b, FormulaBlock)]
    assert any("\\int_0^1 x dx" in b.latex for b in formulas)


def test_multilingual_text_not_translated() -> None:
    html = read_fixture("multilingual.html")
    doc = extract_document(html, "https://example.com/mixed", primary="dom")
    markdown = document_to_markdown(doc)
    assert "это введение на русском" in markdown.lower() or "Это введение на русском" in markdown
    assert "Cache-Control header is not translated automatically" in markdown
    assert "nicht überschreiben" in markdown
    detected = detect_language(markdown)
    assert detected in {"ru", "de", "en"}


def test_html_comments_are_not_extracted() -> None:
    html = """
    <html><body><article>
      <h1>Lesson</h1>
      <!-- External plugins for cms -->
      <p>Keep this sentence.</p>
      <!-- <script async src="https://evil.example/stat.js"></script> -->
    </article></body></html>
    """
    doc = extract_document(html, "https://example.com/lesson", primary="dom")
    markdown = document_to_markdown(doc)
    assert "Keep this sentence." in markdown
    assert "External plugins" not in markdown
    assert "stat.js" not in markdown


def test_getcourse_modal_blocks_are_kept() -> None:
    html = """
    <html><body>
      <div class="cookie-banner">Accept cookies</div>
      <div class="modal-block-content">
        <h2>1. Что такое FastAPI</h2>
        <p>FastAPI нужен как обертка вокруг агента, которая превращает его в сервис с единой точкой входа.</p>
        <p>Все клиенты обращаются к агенту через стандартизированный API и не ходят напрямую в Langflow.</p>
      </div>
    </body></html>
    """
    doc = extract_document(html, "https://example.com/gc-modal", primary="dom")
    markdown = document_to_markdown(doc)
    assert "Что такое FastAPI" in markdown
    assert "единой точкой входа" in markdown
    assert "Accept cookies" not in markdown
    html = """
    <html><body>
      <article><p>Short chrome</p></article>
      <div class="f-text">
        <h1>What is FastAPI</h1>
        <p>FastAPI is a wrapper around the agent and this paragraph is long enough to stay.</p>
        <p>We will connect Langflow through a single endpoint and keep the original wording.</p>
      </div>
    </body></html>
    """
    doc = extract_document(html, "https://example.com/gc", primary="dom")
    markdown = document_to_markdown(doc)
    assert "What is FastAPI" in markdown
    assert "wrapper around the agent" in markdown


def test_nested_header_cleanup_does_not_crash() -> None:
    html = """
    <html><body>
      <header>
        <div class="inner"><span>Home</span><a href="/pricing">Pricing</a></div>
      </header>
      <article>
        <h1>Lesson body</h1>
        <p>The mitochondria is the powerhouse of the cell and this paragraph is long enough.</p>
      </article>
    </body></html>
    """
    doc = extract_document(html, "https://example.com/nested", primary="dom")
    markdown = document_to_markdown(doc)
    assert "Lesson body" in markdown
    assert "powerhouse of the cell" in markdown
    assert "Pricing" not in markdown


def test_empty_page_fails() -> None:
    html = read_fixture("empty.html")
    try:
        extract_document(html, "https://example.com/empty", primary="dom", fallback="dom")
        raise AssertionError("expected ExtractionError")
    except ExtractionError:
        pass


def test_getcourse_chrome_removed_and_lesson_kept() -> None:
    html = read_fixture("getcourse_chrome.html")
    doc = extract_document(html, "https://university.example/lesson", primary="dom")
    markdown = document_to_markdown(doc)
    assert "Открыть в приложении" not in markdown
    assert "javascript:void" not in markdown
    assert "Написать в тех. поддержку" not in markdown
    assert "Предыдущий урок" not in markdown
    assert "Следующий урок" not in markdown
    assert "notify-count" not in markdown
    assert "![logo]" not in markdown
    assert "Что такое FastAPI" in markdown
    assert "единой точкой входа" in markdown
    assert "from fastapi import FastAPI" in markdown
    assert "Подключение агента через FastAPI" in markdown
    assert "Подсоединение агента к интерфейсу" in markdown
    assert "youtube.com/embed" not in markdown
    assert "Встроенный медиафайл" not in markdown
    assert any("youtube.com/embed" in (item.get("src") or "") for item in doc.metadata.get("embeds", []))
    assert "Обратная связь по уроку" not in markdown
    assert "Отзыв принят" not in markdown
    assert "### Введение" in markdown or "## Введение" in markdown
    lists = [b for b in doc.blocks if isinstance(b, ListBlock)]
    assert lists and len(lists[0].items) == 2


def test_lms_non_content_sections_removed_homework_kept() -> None:
    html = """
    <html><body><article>
      <p>Дорогой студент! Интерфейсы современных приложений могут очень быстро меняться.</p>
      <div class="f-header">Эксперт модуля:</div>
      <p>Валерия Кручинина, Senior AI Product Manager</p>
      <div class="f-header">Что мы умеем</div>
      <p>Определять, когда использовать LangChain вместо n8n</p>
      <h2>Теория на сегодня</h2>
      <p>FastAPI нужен как обертка вокруг агента с единой точкой входа.</p>
      <h2>Домашнее задание</h2>
      <p>Собери базового агента на LangChain и опиши цепочку шагов.</p>
      <p><strong>Задание: собрать и осмыслить базового агента на LangChain</strong></p>
      <div class="f-header">На следующем занятии</div>
      <p>Познакомимся с инструментом LangFlow.</p>
      <h3>Задание</h3>
      <p>Дубликат формулировки из виджета сдачи.</p>
      <p>Задание принято этот ответ не виден другим ученикам</p>
      <h3>Ответы и комментарии</h3>
      <p>Илья, приветствую! Задание засчитываю.</p>
    </article></body></html>
    """
    doc = extract_document(html, "https://university.example/lesson", primary="dom")
    markdown = document_to_markdown(doc)
    assert "Дорогой студент" not in markdown
    assert "Эксперт модуля" not in markdown
    assert "Валерия Кручинина" not in markdown
    assert "Что мы умеем" not in markdown
    assert "Определять, когда использовать LangChain" not in markdown
    assert "На следующем занятии" not in markdown
    assert "LangFlow" not in markdown
    assert "Ответы и комментарии" not in markdown
    assert "Задание засчитываю" not in markdown
    assert "Дубликат формулировки" not in markdown
    assert "### Задание" not in markdown
    assert "## Домашнее задание" in markdown
    assert "Собери базового агента на LangChain" in markdown
    assert "Задание: собрать и осмыслить" in markdown
    assert "FastAPI нужен как обертка" in markdown
    assert "Теория на сегодня" in markdown
    assert "Задание принято" not in markdown


def test_h1_lms_recap_does_not_swallow_h2_lesson_body() -> None:
    html = """
    <html><body><article>
      <h1>PEcf08. Личный бренд фрилансера</h1>
      <div class="f-text"><h1>Что мы умеем</h1>
      <p>Вспоминаем, как оформлять профиль на биржах.</p></div>
      <div class="f-header">Результат дня</div>
      <p>Разберёмся, как превратить личный бренд во фрилансе в инструмент привлечения клиентов.</p>
      <div class="f-header">Теория на сегодня</div>
      <p>Личный бренд — это обещание конкретной пользы конкретному заказчику.</p>
      <h1>Дополнительные материалы</h1>
      <p><a href="https://github.com/example/site">Код урока</a></p>
      <div class="f-header">Домашнее задание</div>
      <p>Собери мини-пакет основы личного бренда.</p>
      <h1>На следующем занятии</h1>
      <p>Разберём метрики и логирование.</p>
    </article></body></html>
    """
    doc = extract_document(html, "https://university.example/lesson-2", primary="dom")
    markdown = document_to_markdown(doc)
    assert "Что мы умеем" not in markdown
    assert "оформлять профиль на биржах" not in markdown
    assert "На следующем занятии" not in markdown
    assert "метрики и логирование" not in markdown
    assert "Результат дня" in markdown
    assert "превратить личный бренд" in markdown
    assert "Теория на сегодня" in markdown
    assert "обещание конкретной пользы" in markdown
    assert "Дополнительные материалы" in markdown
    assert "Домашнее задание" in markdown
    assert "мини-пакет" in markdown


def test_details_summary_becomes_heading() -> None:
    html = """
    <html><body><article>
      <h1>Lesson</h1>
      <details>
        <summary>Практическая роль FastAPI</summary>
        <p>FastAPI задает архитектуру сервиса и точки входа для клиентов.</p>
      </details>
    </article></body></html>
    """
    doc = extract_document(html, "https://example.com/details", primary="dom")
    markdown = document_to_markdown(doc)
    assert "Практическая роль FastAPI" in markdown
    assert "архитектуру сервиса" in markdown


def test_figure_with_image_still_becomes_an_image_reference() -> None:
    # Regression guard: the callout fix below must not touch the standard
    # semantic usage of <figure> (image + optional caption).
    html = """
    <html><body><article>
      <h1>Lesson</h1>
      <figure>
        <img src="/media/diagram.png" alt="Architecture diagram">
        <figcaption>System overview</figcaption>
      </figure>
    </article></body></html>
    """
    doc = extract_document(html, "https://example.com/figure-image", primary="dom")
    from ai_web_scraper.models import ImageReference

    images = [b for b in doc.blocks if isinstance(b, ImageReference)]
    assert images and images[0].caption == "System overview"


def test_code_block_inside_a_callout_figure_is_preserved() -> None:
    # Regression test: block-based editors (e.g. GetCourse) wrap "callout"
    # asides in <figure class="callout"> with no <img> inside. The old
    # code flattened the whole figure to a single paragraph, silently
    # dropping the <pre><code> block.
    html = """
    <html><body><article>
      <h1>Lesson</h1>
      <p>Prompt example below.</p>
      <figure class="block-color-gray_background callout">
        <div>
          <pre class="code code-wrap"><code class="language-JSON">{
  "role": "financial analyst"
}</code></pre>
        </div>
      </figure>
    </article></body></html>
    """
    doc = extract_document(html, "https://example.com/callout", primary="dom")
    markdown = document_to_markdown(doc)
    codes = [b for b in doc.blocks if isinstance(b, CodeBlock)]
    assert codes and "financial analyst" in codes[0].code
    assert codes[0].language == "JSON"
    assert "financial analyst" in markdown


def test_list_inside_a_callout_figure_is_preserved() -> None:
    html = """
    <html><body><article>
      <h1>Lesson</h1>
      <figure class="callout">
        <ul>
          <li>First rule of the callout</li>
          <li>Second rule of the callout</li>
        </ul>
      </figure>
    </article></body></html>
    """
    doc = extract_document(html, "https://example.com/callout-list", primary="dom")
    markdown = document_to_markdown(doc)
    assert "First rule of the callout" in markdown
    assert "Second rule of the callout" in markdown


def test_video_and_audio_omitted_from_markdown() -> None:
    html = """
    <html><body><article>
      <h1>Lesson</h1>
      <p>Keep the FastAPI wrapper explanation.</p>
      <iframe src="https://www.youtube.com/embed/abc123" title="Lecture"></iframe>
      <video src="https://cdn.example.com/lecture.mp4"></video>
      <p><a href="https://cdn.example.com/voiceover.mp3">Audio notes</a></p>
      <p>Continue with the original wording after the player.</p>
    </article></body></html>
    """
    doc = extract_document(html, "https://example.com/av", primary="dom")
    markdown = document_to_markdown(doc)
    assert "Keep the FastAPI wrapper explanation." in markdown
    assert "Continue with the original wording after the player." in markdown
    assert "youtube.com" not in markdown
    assert "lecture.mp4" not in markdown
    assert "voiceover.mp3" not in markdown
    assert "Встроенный медиафайл" not in markdown
    assert "Audio notes" not in markdown
    srcs = [item.get("src") or "" for item in doc.metadata.get("embeds", [])]
    assert any("youtube.com/embed" in src for src in srcs)
    assert any(src.endswith(".mp4") for src in srcs)


def test_missing_crawl4ai_uses_dom_not_trafilatura(monkeypatch) -> None:
    monkeypatch.setattr(
        "ai_web_scraper.extraction.extractor.extract_with_crawl4ai",
        lambda html, url: None,
    )
    monkeypatch.setattr(
        "ai_web_scraper.extraction.extractor.extract_with_trafilatura",
        lambda html, url: "<article><p>WRONG TRAFILATURA</p></article>",
    )
    html = read_fixture("static_article.html")
    doc = extract_document(html, "https://example.com/lesson-1", primary="crawl4ai")
    markdown = document_to_markdown(doc)
    assert "HTTP caching" in markdown
    assert "WRONG TRAFILATURA" not in markdown
    assert doc.metadata["extractor"] == "dom"


def test_trafilatura_fallback_when_dom_has_no_blocks(monkeypatch) -> None:
    monkeypatch.setattr(
        "ai_web_scraper.extraction.extractor.extract_with_trafilatura",
        lambda html, url: (
            "<article><h1>Recovered lesson</h1>"
            "<p>Trafilatura kept this educational paragraph about FastAPI wrappers.</p>"
            "</article>"
        ),
    )
    html = "<html><body></body></html>"
    doc = extract_document(html, "https://example.com/empty-dom", primary="dom", fallback="trafilatura")
    markdown = document_to_markdown(doc)
    assert "Recovered lesson" in markdown
    assert "educational paragraph" in markdown
    assert doc.metadata["extractor"] == "trafilatura"


def test_trafilatura_primary_keeps_article_text() -> None:
    pytest.importorskip("trafilatura")
    html = read_fixture("static_article.html")
    doc = extract_document(html, "https://example.com/lesson-1", primary="trafilatura")
    markdown = document_to_markdown(doc)
    assert "HTTP caching" in markdown
    assert "max-age value 3600" in markdown

