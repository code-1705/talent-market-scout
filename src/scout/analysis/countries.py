"""Country facts for the Adzuna markets: currency, money formatting, and pay-period thresholds."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PayBands:
    hour_max: float  # a pay figure at or below this is read as hourly
    day_max: float
    month_max: float
    year_min: float  # annual values outside [year_min, year_max] are dropped as implausible
    year_max: float


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    currency: str
    symbol: str
    bands: PayBands


_USD = PayBands(250, 2_000, 25_000, 15_000, 1_000_000)
_GBP = PayBands(200, 1_500, 20_000, 10_000, 800_000)
_EUR = PayBands(200, 1_500, 20_000, 10_000, 800_000)
_ANZ = PayBands(250, 2_500, 25_000, 15_000, 1_000_000)

COUNTRIES: dict[str, Country] = {
    c.code: c
    for c in [
        Country("us", "United States", "USD", "$", _USD),
        Country("gb", "United Kingdom", "GBP", "£", _GBP),
        Country("in", "India", "INR", "₹", PayBands(5_000, 30_000, 150_000, 100_000, 20_000_000)),
        Country("ca", "Canada", "CAD", "C$", _ANZ),
        Country("au", "Australia", "AUD", "A$", _ANZ),
        Country("nz", "New Zealand", "NZD", "NZ$", _ANZ),
        Country("sg", "Singapore", "SGD", "S$", _ANZ),
        Country("de", "Germany", "EUR", "€", _EUR),
        Country("fr", "France", "EUR", "€", _EUR),
        Country("es", "Spain", "EUR", "€", _EUR),
        Country("it", "Italy", "EUR", "€", _EUR),
        Country("nl", "Netherlands", "EUR", "€", _EUR),
        Country("be", "Belgium", "EUR", "€", _EUR),
        Country("at", "Austria", "EUR", "€", _EUR),
        Country("ch", "Switzerland", "CHF", "CHF ", PayBands(300, 2_500, 30_000, 20_000, 1_000_000)),
        Country("pl", "Poland", "PLN", "zł", PayBands(400, 3_000, 50_000, 20_000, 2_000_000)),
        Country("br", "Brazil", "BRL", "R$", PayBands(500, 3_000, 60_000, 15_000, 3_000_000)),
        Country("mx", "Mexico", "MXN", "MX$", PayBands(1_500, 10_000, 200_000, 50_000, 10_000_000)),
        Country("za", "South Africa", "ZAR", "R", PayBands(1_500, 10_000, 200_000, 50_000, 10_000_000)),
    ]
}

SUPPORTED = sorted(COUNTRIES)


def get(code: str | None) -> Country | None:
    return COUNTRIES.get((code or "").lower())


def format_money(value: float | None, code: str | None) -> str:
    """Short, human money format. India uses lakh (L) and crore (Cr); everyone else uses k."""
    if value is None:
        return "n/a"
    c = get(code)
    sym = c.symbol if c else ""
    if c and c.currency == "INR":
        if value >= 1e7:
            return f"{sym}{value / 1e7:.2f}Cr"
        if value >= 1e5:
            return f"{sym}{value / 1e5:.1f}L"
        return f"{sym}{value:,.0f}"
    if value >= 10_000:
        return f"{sym}{value / 1000:.0f}k"
    return f"{sym}{value:,.0f}"
