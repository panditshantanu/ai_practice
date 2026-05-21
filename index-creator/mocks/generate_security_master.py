"""Generate a mock security master with prices for the index-creator POC.

Output: ``mocks/security_master.json`` — 1000 securities with the fields the
engine needs to exercise every MVP primitive (filters by sector/country/
market-cap/ESG, exclusions, weighting, quantity derivation).

All identifiers (ISIN, SEDOL, CUSIP) are format-valid synthetic values; the
ticker/name/country/sector are real for ~120 well-known global companies and
plausibly synthetic for the remainder. Prices, market caps, ADV, and ESG
scores are randomized within sector-realistic ranges.

Re-run any time: ``python mocks/generate_security_master.py``.
"""

from __future__ import annotations

import json
import random
import string
from datetime import date
from pathlib import Path

RNG = random.Random(20260426)

OUTPUT_PATH = Path(__file__).resolve().parent / "security_master.json"
TARGET_COUNT = 1000
AS_OF = date(2026, 4, 24).isoformat()

GICS_SECTORS = [
    "Information Technology",
    "Financials",
    "Health Care",
    "Consumer Discretionary",
    "Communication Services",
    "Industrials",
    "Consumer Staples",
    "Energy",
    "Utilities",
    "Materials",
    "Real Estate",
]

INDUSTRY_BY_SECTOR: dict[str, list[str]] = {
    "Information Technology": ["Software", "Semiconductors", "IT Services", "Hardware"],
    "Financials": ["Banks", "Insurance", "Capital Markets", "Diversified Financials"],
    "Health Care": ["Pharmaceuticals", "Biotechnology", "Medical Devices", "Health Care Services"],
    "Consumer Discretionary": ["Retail", "Automobiles", "Hotels & Leisure", "Apparel"],
    "Communication Services": ["Telecom", "Media", "Interactive Media"],
    "Industrials": ["Aerospace & Defense", "Machinery", "Transportation", "Construction"],
    "Consumer Staples": ["Food & Beverage", "Household Products", "Tobacco", "Personal Products"],
    "Energy": ["Integrated Oil & Gas", "Exploration & Production", "Oil Services", "Refining"],
    "Utilities": ["Electric Utilities", "Gas Utilities", "Water Utilities", "Renewables"],
    "Materials": ["Chemicals", "Metals & Mining", "Construction Materials", "Paper & Packaging"],
    "Real Estate": ["REITs - Office", "REITs - Residential", "REITs - Retail", "Real Estate Services"],
}

COUNTRY_INFO: list[tuple[str, str, str, str, str]] = [
    ("US", "United States", "USD", "Americas", "XNYS"),
    ("US", "United States", "USD", "Americas", "XNAS"),
    ("CA", "Canada", "CAD", "Americas", "XTSE"),
    ("BR", "Brazil", "BRL", "Americas", "BVMF"),
    ("MX", "Mexico", "MXN", "Americas", "XMEX"),
    ("GB", "United Kingdom", "GBP", "EMEA", "XLON"),
    ("DE", "Germany", "EUR", "EMEA", "XETR"),
    ("FR", "France", "EUR", "EMEA", "XPAR"),
    ("CH", "Switzerland", "CHF", "EMEA", "XSWX"),
    ("NL", "Netherlands", "EUR", "EMEA", "XAMS"),
    ("ES", "Spain", "EUR", "EMEA", "XMAD"),
    ("IT", "Italy", "EUR", "EMEA", "XMIL"),
    ("SE", "Sweden", "SEK", "EMEA", "XSTO"),
    ("DK", "Denmark", "DKK", "EMEA", "XCSE"),
    ("NO", "Norway", "NOK", "EMEA", "XOSL"),
    ("FI", "Finland", "EUR", "EMEA", "XHEL"),
    ("ZA", "South Africa", "ZAR", "EMEA", "XJSE"),
    ("AE", "United Arab Emirates", "AED", "EMEA", "DFM"),
    ("JP", "Japan", "JPY", "APAC", "XTKS"),
    ("HK", "Hong Kong", "HKD", "APAC", "XHKG"),
    ("CN", "China", "CNY", "APAC", "XSHG"),
    ("KR", "South Korea", "KRW", "APAC", "XKRX"),
    ("AU", "Australia", "AUD", "APAC", "XASX"),
    ("IN", "India", "INR", "APAC", "XNSE"),
    ("SG", "Singapore", "SGD", "APAC", "XSES"),
    ("TW", "Taiwan", "TWD", "APAC", "XTAI"),
]

# ---- Curated real companies (ticker, name, country_code, sector, industry) ----
# Used to give the dataset a familiar feel; identifiers are still synthesized.

REAL_COMPANIES: list[tuple[str, str, str, str, str]] = [
    ("AAPL", "Apple Inc.", "US", "Information Technology", "Hardware"),
    ("MSFT", "Microsoft Corporation", "US", "Information Technology", "Software"),
    ("GOOGL", "Alphabet Inc. Class A", "US", "Communication Services", "Interactive Media"),
    ("AMZN", "Amazon.com Inc.", "US", "Consumer Discretionary", "Retail"),
    ("META", "Meta Platforms Inc.", "US", "Communication Services", "Interactive Media"),
    ("NVDA", "NVIDIA Corporation", "US", "Information Technology", "Semiconductors"),
    ("TSLA", "Tesla Inc.", "US", "Consumer Discretionary", "Automobiles"),
    ("BRK.B", "Berkshire Hathaway Inc. Class B", "US", "Financials", "Diversified Financials"),
    ("JPM", "JPMorgan Chase & Co.", "US", "Financials", "Banks"),
    ("V", "Visa Inc.", "US", "Financials", "Capital Markets"),
    ("MA", "Mastercard Incorporated", "US", "Financials", "Capital Markets"),
    ("UNH", "UnitedHealth Group Incorporated", "US", "Health Care", "Health Care Services"),
    ("JNJ", "Johnson & Johnson", "US", "Health Care", "Pharmaceuticals"),
    ("LLY", "Eli Lilly and Company", "US", "Health Care", "Pharmaceuticals"),
    ("PFE", "Pfizer Inc.", "US", "Health Care", "Pharmaceuticals"),
    ("MRK", "Merck & Co. Inc.", "US", "Health Care", "Pharmaceuticals"),
    ("ABBV", "AbbVie Inc.", "US", "Health Care", "Pharmaceuticals"),
    ("XOM", "Exxon Mobil Corporation", "US", "Energy", "Integrated Oil & Gas"),
    ("CVX", "Chevron Corporation", "US", "Energy", "Integrated Oil & Gas"),
    ("COP", "ConocoPhillips", "US", "Energy", "Exploration & Production"),
    ("SLB", "Schlumberger Limited", "US", "Energy", "Oil Services"),
    ("WMT", "Walmart Inc.", "US", "Consumer Staples", "Food & Beverage"),
    ("PG", "Procter & Gamble Company", "US", "Consumer Staples", "Household Products"),
    ("KO", "The Coca-Cola Company", "US", "Consumer Staples", "Food & Beverage"),
    ("PEP", "PepsiCo Inc.", "US", "Consumer Staples", "Food & Beverage"),
    ("MO", "Altria Group Inc.", "US", "Consumer Staples", "Tobacco"),
    ("PM", "Philip Morris International Inc.", "US", "Consumer Staples", "Tobacco"),
    ("MCD", "McDonald's Corporation", "US", "Consumer Discretionary", "Hotels & Leisure"),
    ("NKE", "NIKE Inc.", "US", "Consumer Discretionary", "Apparel"),
    ("HD", "Home Depot Inc.", "US", "Consumer Discretionary", "Retail"),
    ("LOW", "Lowe's Companies Inc.", "US", "Consumer Discretionary", "Retail"),
    ("DIS", "The Walt Disney Company", "US", "Communication Services", "Media"),
    ("NFLX", "Netflix Inc.", "US", "Communication Services", "Media"),
    ("VZ", "Verizon Communications Inc.", "US", "Communication Services", "Telecom"),
    ("T", "AT&T Inc.", "US", "Communication Services", "Telecom"),
    ("INTC", "Intel Corporation", "US", "Information Technology", "Semiconductors"),
    ("AMD", "Advanced Micro Devices Inc.", "US", "Information Technology", "Semiconductors"),
    ("ORCL", "Oracle Corporation", "US", "Information Technology", "Software"),
    ("CRM", "Salesforce Inc.", "US", "Information Technology", "Software"),
    ("ADBE", "Adobe Inc.", "US", "Information Technology", "Software"),
    ("CSCO", "Cisco Systems Inc.", "US", "Information Technology", "Hardware"),
    ("IBM", "International Business Machines Corporation", "US", "Information Technology", "IT Services"),
    ("ACN", "Accenture plc", "US", "Information Technology", "IT Services"),
    ("BAC", "Bank of America Corporation", "US", "Financials", "Banks"),
    ("WFC", "Wells Fargo & Company", "US", "Financials", "Banks"),
    ("GS", "Goldman Sachs Group Inc.", "US", "Financials", "Capital Markets"),
    ("MS", "Morgan Stanley", "US", "Financials", "Capital Markets"),
    ("C", "Citigroup Inc.", "US", "Financials", "Banks"),
    ("AXP", "American Express Company", "US", "Financials", "Capital Markets"),
    ("BLK", "BlackRock Inc.", "US", "Financials", "Capital Markets"),
    ("BA", "Boeing Company", "US", "Industrials", "Aerospace & Defense"),
    ("LMT", "Lockheed Martin Corporation", "US", "Industrials", "Aerospace & Defense"),
    ("RTX", "RTX Corporation", "US", "Industrials", "Aerospace & Defense"),
    ("CAT", "Caterpillar Inc.", "US", "Industrials", "Machinery"),
    ("DE", "Deere & Company", "US", "Industrials", "Machinery"),
    ("UPS", "United Parcel Service Inc.", "US", "Industrials", "Transportation"),
    ("FDX", "FedEx Corporation", "US", "Industrials", "Transportation"),
    ("GE", "General Electric Company", "US", "Industrials", "Aerospace & Defense"),
    ("HON", "Honeywell International Inc.", "US", "Industrials", "Machinery"),
    ("DUK", "Duke Energy Corporation", "US", "Utilities", "Electric Utilities"),
    ("NEE", "NextEra Energy Inc.", "US", "Utilities", "Renewables"),
    ("SO", "Southern Company", "US", "Utilities", "Electric Utilities"),
    ("LIN", "Linde plc", "US", "Materials", "Chemicals"),
    ("FCX", "Freeport-McMoRan Inc.", "US", "Materials", "Metals & Mining"),
    ("NEM", "Newmont Corporation", "US", "Materials", "Metals & Mining"),
    ("AMT", "American Tower Corporation", "US", "Real Estate", "REITs - Office"),
    ("PLD", "Prologis Inc.", "US", "Real Estate", "REITs - Office"),
    ("SPG", "Simon Property Group Inc.", "US", "Real Estate", "REITs - Retail"),
    ("EQIX", "Equinix Inc.", "US", "Real Estate", "REITs - Office"),
    # International large caps
    ("SHEL", "Shell plc", "GB", "Energy", "Integrated Oil & Gas"),
    ("BP", "BP p.l.c.", "GB", "Energy", "Integrated Oil & Gas"),
    ("HSBA", "HSBC Holdings plc", "GB", "Financials", "Banks"),
    ("AZN", "AstraZeneca plc", "GB", "Health Care", "Pharmaceuticals"),
    ("GSK", "GSK plc", "GB", "Health Care", "Pharmaceuticals"),
    ("ULVR", "Unilever plc", "GB", "Consumer Staples", "Personal Products"),
    ("DGE", "Diageo plc", "GB", "Consumer Staples", "Food & Beverage"),
    ("RIO", "Rio Tinto plc", "GB", "Materials", "Metals & Mining"),
    ("BARC", "Barclays plc", "GB", "Financials", "Banks"),
    ("VOD", "Vodafone Group Plc", "GB", "Communication Services", "Telecom"),
    ("SAP", "SAP SE", "DE", "Information Technology", "Software"),
    ("SIE", "Siemens AG", "DE", "Industrials", "Machinery"),
    ("ALV", "Allianz SE", "DE", "Financials", "Insurance"),
    ("DTE", "Deutsche Telekom AG", "DE", "Communication Services", "Telecom"),
    ("BMW", "Bayerische Motoren Werke AG", "DE", "Consumer Discretionary", "Automobiles"),
    ("BAS", "BASF SE", "DE", "Materials", "Chemicals"),
    ("MC", "LVMH Moet Hennessy Louis Vuitton SE", "FR", "Consumer Discretionary", "Apparel"),
    ("OR", "L'Oreal S.A.", "FR", "Consumer Staples", "Personal Products"),
    ("AIR", "Airbus SE", "FR", "Industrials", "Aerospace & Defense"),
    ("BNP", "BNP Paribas S.A.", "FR", "Financials", "Banks"),
    ("SAN", "Sanofi S.A.", "FR", "Health Care", "Pharmaceuticals"),
    ("TTE", "TotalEnergies SE", "FR", "Energy", "Integrated Oil & Gas"),
    ("NESN", "Nestle S.A.", "CH", "Consumer Staples", "Food & Beverage"),
    ("ROG", "Roche Holding AG", "CH", "Health Care", "Pharmaceuticals"),
    ("NOVN", "Novartis AG", "CH", "Health Care", "Pharmaceuticals"),
    ("UBSG", "UBS Group AG", "CH", "Financials", "Capital Markets"),
    ("ZURN", "Zurich Insurance Group AG", "CH", "Financials", "Insurance"),
    ("ASML", "ASML Holding N.V.", "NL", "Information Technology", "Semiconductors"),
    ("INGA", "ING Groep N.V.", "NL", "Financials", "Banks"),
    ("PHIA", "Koninklijke Philips N.V.", "NL", "Health Care", "Medical Devices"),
    ("NOVOB", "Novo Nordisk A/S", "DK", "Health Care", "Pharmaceuticals"),
    ("VOLVB", "Volvo AB", "SE", "Industrials", "Machinery"),
    ("EQNR", "Equinor ASA", "NO", "Energy", "Integrated Oil & Gas"),
    ("7203", "Toyota Motor Corporation", "JP", "Consumer Discretionary", "Automobiles"),
    ("6758", "Sony Group Corporation", "JP", "Consumer Discretionary", "Hotels & Leisure"),
    ("9984", "SoftBank Group Corp.", "JP", "Communication Services", "Telecom"),
    ("8306", "Mitsubishi UFJ Financial Group Inc.", "JP", "Financials", "Banks"),
    ("6861", "Keyence Corporation", "JP", "Information Technology", "Hardware"),
    ("9432", "Nippon Telegraph and Telephone Corporation", "JP", "Communication Services", "Telecom"),
    ("0700", "Tencent Holdings Limited", "HK", "Communication Services", "Interactive Media"),
    ("0939", "China Construction Bank Corporation", "HK", "Financials", "Banks"),
    ("0941", "China Mobile Limited", "HK", "Communication Services", "Telecom"),
    ("1299", "AIA Group Limited", "HK", "Financials", "Insurance"),
    ("9988", "Alibaba Group Holding Limited", "HK", "Consumer Discretionary", "Retail"),
    ("005930", "Samsung Electronics Co. Ltd.", "KR", "Information Technology", "Hardware"),
    ("000660", "SK hynix Inc.", "KR", "Information Technology", "Semiconductors"),
    ("2330", "Taiwan Semiconductor Manufacturing Company Limited", "TW", "Information Technology", "Semiconductors"),
    ("BHP", "BHP Group Limited", "AU", "Materials", "Metals & Mining"),
    ("CBA", "Commonwealth Bank of Australia", "AU", "Financials", "Banks"),
    ("CSL", "CSL Limited", "AU", "Health Care", "Biotechnology"),
    ("RY", "Royal Bank of Canada", "CA", "Financials", "Banks"),
    ("SHOP", "Shopify Inc.", "CA", "Information Technology", "Software"),
    ("ENB", "Enbridge Inc.", "CA", "Energy", "Integrated Oil & Gas"),
    ("RELIANCE", "Reliance Industries Limited", "IN", "Energy", "Integrated Oil & Gas"),
    ("INFY", "Infosys Limited", "IN", "Information Technology", "IT Services"),
    ("TCS", "Tata Consultancy Services Limited", "IN", "Information Technology", "IT Services"),
]

# ---- Identifier generators ------------------------------------------------

# ISIN country prefixes by ISO country code
ISIN_PREFIX = {
    "US": "US",
    "CA": "CA",
    "BR": "BR",
    "MX": "MX",
    "GB": "GB",
    "DE": "DE",
    "FR": "FR",
    "CH": "CH",
    "NL": "NL",
    "ES": "ES",
    "IT": "IT",
    "SE": "SE",
    "DK": "DK",
    "NO": "NO",
    "FI": "FI",
    "ZA": "ZA",
    "AE": "AE",
    "JP": "JP",
    "HK": "HK",
    "CN": "CN",
    "KR": "KR",
    "AU": "AU",
    "IN": "IN",
    "SG": "SG",
    "TW": "TW",
}


def _luhn_checksum(digits: str) -> int:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (10 - total % 10) % 10


def _isin_to_digits(s: str) -> str:
    """Letters -> two-digit numbers (A=10..Z=35), digits -> themselves."""
    out = []
    for ch in s:
        if ch.isdigit():
            out.append(ch)
        else:
            out.append(str(ord(ch.upper()) - 55))
    return "".join(out)


def make_isin(country: str) -> str:
    prefix = ISIN_PREFIX.get(country, "XX")
    body_chars = string.ascii_uppercase + string.digits
    body = "".join(RNG.choice(body_chars) for _ in range(9))
    base = prefix + body
    check = _luhn_checksum(_isin_to_digits(base))
    return base + str(check)


def make_sedol() -> str:
    """7-char SEDOL: 6 alphanumeric (no vowels) + 1 check digit."""
    consonants_digits = "BCDFGHJKLMNPQRSTVWXYZ0123456789"
    body = "".join(RNG.choice(consonants_digits) for _ in range(6))
    weights = [1, 3, 1, 7, 3, 9]
    total = 0
    for ch, w in zip(body, weights):
        v = int(ch) if ch.isdigit() else ord(ch) - 55
        total += v * w
    check = (10 - total % 10) % 10
    return body + str(check)


def make_cusip() -> str:
    """9-char CUSIP: 8 alphanumeric + 1 check digit."""
    body_chars = string.ascii_uppercase + string.digits
    body = "".join(RNG.choice(body_chars) for _ in range(8))
    total = 0
    for i, ch in enumerate(body):
        v = int(ch) if ch.isdigit() else ord(ch) - 55
        if i % 2 == 1:
            v *= 2
        total += v // 10 + v % 10
    check = (10 - total % 10) % 10
    return body + str(check)


# ---- Sector-specific price/market-cap ranges -------------------------------

PRICE_RANGES_USD = {
    "Information Technology": (15, 850),
    "Financials": (8, 600),
    "Health Care": (10, 950),
    "Consumer Discretionary": (10, 700),
    "Communication Services": (5, 650),
    "Industrials": (12, 550),
    "Consumer Staples": (15, 250),
    "Energy": (8, 180),
    "Utilities": (20, 110),
    "Materials": (10, 320),
    "Real Estate": (15, 280),
}

# Approximate FX to USD for converting target USD price ranges into local CCY
FX_TO_USD = {
    "USD": 1.0,
    "CAD": 0.74,
    "BRL": 0.20,
    "MXN": 0.058,
    "GBP": 1.27,
    "EUR": 1.08,
    "CHF": 1.10,
    "SEK": 0.094,
    "DKK": 0.145,
    "NOK": 0.092,
    "ZAR": 0.054,
    "AED": 0.272,
    "JPY": 0.0064,
    "HKD": 0.128,
    "CNY": 0.138,
    "KRW": 0.00073,
    "AUD": 0.66,
    "INR": 0.012,
    "SGD": 0.74,
    "TWD": 0.031,
}


def make_price(sector: str, currency: str) -> float:
    lo_usd, hi_usd = PRICE_RANGES_USD[sector]
    px_usd = RNG.uniform(lo_usd, hi_usd)
    fx = FX_TO_USD.get(currency, 1.0)
    px_local = px_usd / fx
    return round(px_local, 2)


def make_market_cap_usd(sector: str) -> float:
    base = RNG.lognormvariate(mu=22.5, sigma=1.4)
    base = max(2e8, min(base, 3.5e12))
    if sector in ("Information Technology", "Communication Services", "Consumer Discretionary"):
        base *= RNG.uniform(0.9, 1.6)
    return round(base, 2)


def make_esg_score() -> float:
    return round(min(100.0, max(0.0, RNG.gauss(60, 18))), 1)


def make_adv() -> int:
    return int(RNG.lognormvariate(mu=14.5, sigma=1.2))


# ---- Synthetic name generation --------------------------------------------

NAME_PREFIXES = [
    "Northern", "Southern", "Eastern", "Western", "Pacific", "Atlantic", "Continental",
    "Global", "Apex", "Beacon", "Cardinal", "Cascade", "Cedar", "Crest", "Crown",
    "Falcon", "Granite", "Harbor", "Highland", "Horizon", "Ivory", "Keystone",
    "Lakeshore", "Liberty", "Maple", "Meridian", "Mosaic", "Nimbus", "Oakwood",
    "Pioneer", "Polaris", "Quantum", "Redwood", "Sequoia", "Silverline", "Solstice",
    "Sterling", "Summit", "Sunrise", "Tidewater", "Trident", "Unity", "Vanguard",
    "Vertex", "Vista", "Waypoint", "Zenith",
]
NAME_ROOTS = [
    "Holdings", "Industries", "Group", "Corporation", "Partners", "Enterprises",
    "Resources", "Systems", "Technologies", "Solutions", "Networks", "Capital",
    "Logistics", "Materials", "Pharmaceuticals", "Energy", "Foods", "Brands",
    "Properties", "Mining", "Metals", "Bank", "Insurance", "Telecom", "Media",
]
NAME_SUFFIXES = ["Inc.", "Corp.", "Ltd.", "plc", "AG", "S.A.", "N.V.", "Co.", "PLC"]


def synth_name() -> str:
    return f"{RNG.choice(NAME_PREFIXES)} {RNG.choice(NAME_ROOTS)} {RNG.choice(NAME_SUFFIXES)}"


def synth_ticker(country: str, used: set[str]) -> str:
    while True:
        if country in ("JP", "HK", "CN", "KR", "TW"):
            t = "".join(RNG.choices(string.digits, k=4))
        else:
            t = "".join(RNG.choices(string.ascii_uppercase, k=RNG.randint(2, 4)))
        if t not in used:
            used.add(t)
            return t


# ---- Build dataset ---------------------------------------------------------


def build() -> dict:
    used_tickers: set[str] = set()
    used_isins: set[str] = set()
    used_sedols: set[str] = set()
    used_cusips: set[str] = set()
    securities: list[dict] = []

    def country_record(country_code: str) -> tuple[str, str, str, str, str]:
        candidates = [c for c in COUNTRY_INFO if c[0] == country_code]
        return RNG.choice(candidates) if candidates else COUNTRY_INFO[0]

    def fresh_isin(country: str) -> str:
        while True:
            isin = make_isin(country)
            if isin not in used_isins:
                used_isins.add(isin)
                return isin

    def fresh_sedol() -> str:
        while True:
            s = make_sedol()
            if s not in used_sedols:
                used_sedols.add(s)
                return s

    def fresh_cusip() -> str:
        while True:
            c = make_cusip()
            if c not in used_cusips:
                used_cusips.add(c)
                return c

    # Real companies first
    for ticker, name, country_code, sector, industry in REAL_COMPANIES:
        used_tickers.add(ticker)
        country_iso, country_name, currency, region, exchange = country_record(country_code)
        price = make_price(sector, currency)
        mcap = make_market_cap_usd(sector)
        shares_out = round(mcap / max(price * FX_TO_USD.get(currency, 1.0), 0.01))
        securities.append({
            "identifier": fresh_isin(country_iso),
            "ticker": ticker,
            "name": name,
            "isin": None,  # filled below to equal `identifier`
            "sedol": fresh_sedol(),
            "cusip": fresh_cusip() if country_iso in ("US", "CA") else None,
            "exchange": exchange,
            "country": country_iso,
            "country_name": country_name,
            "region": region,
            "currency": currency,
            "sector": sector,
            "industry": industry,
            "market_cap_usd": mcap,
            "shares_outstanding": shares_out,
            "price": price,
            "price_currency": currency,
            "price_as_of": AS_OF,
            "esg_score": make_esg_score(),
            "adv_30d": make_adv(),
            "active": True,
        })

    # Pad to 1000 with synthetic securities, distributed across countries/sectors
    country_pool = [c[0] for c in COUNTRY_INFO]
    while len(securities) < TARGET_COUNT:
        country_iso = RNG.choice(country_pool)
        country_iso, country_name, currency, region, exchange = country_record(country_iso)
        sector = RNG.choice(GICS_SECTORS)
        industry = RNG.choice(INDUSTRY_BY_SECTOR[sector])
        ticker = synth_ticker(country_iso, used_tickers)
        name = synth_name()
        price = make_price(sector, currency)
        mcap = make_market_cap_usd(sector)
        shares_out = round(mcap / max(price * FX_TO_USD.get(currency, 1.0), 0.01))
        securities.append({
            "identifier": fresh_isin(country_iso),
            "ticker": ticker,
            "name": name,
            "isin": None,
            "sedol": fresh_sedol(),
            "cusip": fresh_cusip() if country_iso in ("US", "CA") else None,
            "exchange": exchange,
            "country": country_iso,
            "country_name": country_name,
            "region": region,
            "currency": currency,
            "sector": sector,
            "industry": industry,
            "market_cap_usd": mcap,
            "shares_outstanding": shares_out,
            "price": price,
            "price_currency": currency,
            "price_as_of": AS_OF,
            "esg_score": make_esg_score(),
            "adv_30d": make_adv(),
            "active": True,
        })

    for s in securities:
        s["isin"] = s["identifier"]

    return {
        "metadata": {
            "purpose": "Mock security master + prices for the index-creator POC.",
            "is_mock": True,
            "warning": "All ISIN/SEDOL/CUSIP values are SYNTHETIC and format-valid only. Do not use for any real-world purpose.",
            "as_of": AS_OF,
            "count": len(securities),
            "schema_version": "1.0",
            "fields": [
                "identifier", "ticker", "name", "isin", "sedol", "cusip",
                "exchange", "country", "country_name", "region", "currency",
                "sector", "industry", "market_cap_usd", "shares_outstanding",
                "price", "price_currency", "price_as_of", "esg_score",
                "adv_30d", "active",
            ],
        },
        "securities": securities,
    }


def main() -> None:
    data = build()
    OUTPUT_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Wrote {len(data['securities'])} securities to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
