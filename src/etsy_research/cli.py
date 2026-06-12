"""Thin command-line wrapper around EtsyResearchClient.

Examples:
    etsy-research search "carpenter funny dad shirts"
    etsy-research search "nurse life shirt" --max-age 0 --limit 50
    etsy-research enrich 1234567890
"""

from __future__ import annotations

import typer

from etsy_research.client import EtsyResearchClient

app = typer.Typer(add_completion=False, help="Collect Etsy market-research data into a local SQLite store.")


@app.command()
def search(
    keywords: str,
    max_age: float = typer.Option(None, help="Cache freshness in seconds (0 forces a refetch)."),
    limit: int = typer.Option(None, "--limit", help="Cap total results collected."),
    sort_on: str = typer.Option(None, help="created | price | score"),
) -> None:
    """Search active listings for KEYWORDS and store the full result set."""
    with EtsyResearchClient.from_env() as client:
        results = client.search(keywords, max_age=max_age, max_results=limit, sort_on=sort_on)
        typer.echo(f"{len(results)} listings stored for '{keywords}'.")
        for listing in results[:20]:
            price = listing.price.as_float() if listing.price else None
            typer.echo(f"  {listing.listing_id}  {price}  {listing.title}")
        if len(results) > 20:
            typer.echo(f"  ... and {len(results) - 20} more (all in the database).")


@app.command()
def enrich(
    listing_id: int,
    max_age: float = typer.Option(None, help="Cache freshness in seconds (0 forces a refetch)."),
    no_download: bool = typer.Option(False, "--no-download", help="Skip downloading media binaries."),
) -> None:
    """Fetch a listing plus its reviews, images, and videos."""
    with EtsyResearchClient.from_env() as client:
        data = client.enrich_listing(listing_id, max_age=max_age, download=not no_download)
        typer.echo(f"listing {listing_id}: {data['listing'].title}")
        typer.echo(f"  reviews: {len(data['reviews'])}")
        typer.echo(f"  images:  {len(data['images'])}")
        typer.echo(f"  videos:  {len(data['videos'])}")


@app.command()
def reviews(
    listing_id: int,
    max_age: float = typer.Option(None, help="Cache freshness in seconds (0 forces a refetch)."),
    download_images: bool = typer.Option(False, help="Download review images too."),
) -> None:
    """Fetch and store all reviews for a listing."""
    with EtsyResearchClient.from_env() as client:
        out = client.get_listing_reviews(
            listing_id, max_age=max_age, download_images=download_images)
        typer.echo(f"{len(out)} reviews stored for listing {listing_id}.")


if __name__ == "__main__":
    app()
