"""Pipeline: reference"""

import haute
import polars as pl

pipeline = haute.Pipeline(
    "reference", description="Runnable reference pipeline over synthetic quotes."
)


@pipeline.api_input(config="config/quote_input/quote_input.json")
def quote_input():
    """Read the synthetic quotes."""


@pipeline.polars
def features(quotes: pl.LazyFrame) -> pl.LazyFrame:
    """Derive the rating features."""
    df = quotes.with_columns(
        vehicle_age=2026 - pl.col("vehicle_year"),
        driver_band=pl.col("driver_age")
        .bin_intervals(
            [25, 40, 65],
            labels=["(-inf, 25]", "(25, 40]", "(40, 65]", "(65, inf]"],
            right_closed=True,
        )
        .cast(pl.String),
    )
    return df


@pipeline.output(config="config/quote_response/quote_response.json")
def quote_response(features):
    """Return the priced quote rows."""


pipeline.connect("quote_input", "features", source_port="quotes")
pipeline.connect("features", "quote_response")
