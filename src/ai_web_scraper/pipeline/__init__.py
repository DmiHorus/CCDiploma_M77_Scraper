"""Scraping pipeline: login session, per-page stages, and the batch loop."""

from ai_web_scraper.pipeline.batch import scrape_urls
from ai_web_scraper.pipeline.page import PageJob, ScrapePipeline
from ai_web_scraper.pipeline.session import AuthSession

__all__ = ["AuthSession", "PageJob", "ScrapePipeline", "scrape_urls"]
