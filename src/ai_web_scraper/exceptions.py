class ScraperError(Exception):
    """Base error for the scraper pipeline."""


class AcquisitionError(ScraperError):
    """Page content could not be retrieved."""


class ExtractionError(ScraperError):
    """Main document content could not be extracted."""
