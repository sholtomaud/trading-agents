"""What each symbol is: the listed share or fund behind a tokenised one, its sector, and which crypto pairs to leave out.

Shares and funds reach this app as tokens that follow them: Binance's bStocks (NVDABUSDT, streamed live) and
the tokens CoinGecko lists (xStocks, bStocks, Ondo, rStocks, Robinhood, Coinbase; polled). A token
trades around the clock and stays close to the listed price, but it is not the exchange's own quote, and
every screen says so. Sectors are the eleven GICS sectors, assigned here by hand.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SECTORS = ('Technology', 'Communication services', 'Consumer discretionary', 'Consumer staples', 'Financials',
           'Health care', 'Industrials', 'Energy', 'Utilities', 'Materials', 'Real estate')


@dataclass(frozen=True)
class Listing:
    name: str
    kind: str                    # 'stock' | 'etf' | 'leveraged' (a geared or inverse fund: never ranked)
    sector: str | None = None    # stocks only


_STOCKS = {
    'Technology': '''NVDA NVIDIA|AAPL Apple|MSFT Microsoft|AVGO Broadcom|TSM TSMC|AMD AMD|INTC Intel|MU Micron|SNDK SanDisk
        |QCOM Qualcomm|AMAT Applied Materials|ASML ASML|ARM Arm|MRVL Marvell|ORCL Oracle|IBM IBM|CSCO Cisco|ACN Accenture
        |ADBE Adobe|CRM Salesforce|PLTR Palantir|CRWD CrowdStrike|MDB MongoDB|DELL Dell|HPE Hewlett Packard Enterprise
        |SMCI Super Micro|ANET Arista|CIEN Ciena|COHR Coherent|LITE Lumentum|AAOI Applied Optoelectronics|AXTI AXT
        |ALAB Astera Labs|CRDO Credo|GLW Corning|WDC Western Digital|STX Seagate|NBIS Nebius|CRWV CoreWeave|CBRS Cerebras
        |SKHY SK Hynix|NOK Nokia|APP AppLovin|QNT Quantinuum|MSTR Strategy|XIAOMI Xiaomi|GIGADEV GigaDevice|PENG Penguin Solutions
        |ANT Anthropic|MINIMAX MiniMax|ZHIPU Zhipu|ZHONGJI Zhongji Innolight|IREN IREN|AGPU Axe Compute''',
    'Communication services': '''GOOGL Alphabet|GOOG Alphabet (class C)|META Meta|NFLX Netflix|DIS Disney|RDDT Reddit
        |TTWO Take-Two|AMC AMC Entertainment|DJT Trump Media|TENCENT Tencent|ASTS AST SpaceMobile''',
    'Consumer discretionary': '''AMZN Amazon|TSLA Tesla|MCD McDonald's|CMG Chipotle|ABNB Airbnb|GME GameStop|BABA Alibaba
        |PDD PDD Holdings|JD JD.com|MELI MercadoLibre|TM Toyota|POPMART Pop Mart|GPRO GoPro|WEN Wendy's|JMKE Jersey Mike's''',
    'Consumer staples': 'KO Coca-Cola|COST Costco|WMT Walmart|PG Procter & Gamble|PEP PepsiCo',
    'Financials': '''JPM JPMorgan|GS Goldman Sachs|WFC Wells Fargo|V Visa|MA Mastercard|PYPL PayPal|BRKB Berkshire Hathaway
        |COIN Coinbase|HOOD Robinhood|CRCL Circle|SOFI SoFi|NU Nu Holdings|FRHC Freedom Holding|SECZ Securitize
        |MARA MARA|BMNR BitMine''',
    'Health care': '''LLY Eli Lilly|UNH UnitedHealth|NVO Novo Nordisk|MRNA Moderna|ABT Abbott|HIMS Hims & Hers|JNJ Johnson & Johnson
        |PFE Pfizer|MRK Merck''',
    'Industrials': '''GE GE Aerospace|GEV GE Vernova|ETN Eaton|VRT Vertiv|BE Bloom Energy|RKLB Rocket Lab|SPCX SpaceX
        |FLNC Fluence Energy|BA Boeing|CAT Caterpillar|HON Honeywell''',
    'Energy': 'CVX Chevron|XOM ExxonMobil|PBR Petrobras|COP ConocoPhillips',
    'Utilities': 'VST Vistra|CEG Constellation Energy|NEE NextEra',
    'Materials': 'LIN Linde|USAR USA Rare Earth|FCX Freeport-McMoRan',
    'Real estate': 'EQIX Equinix|PLD Prologis|AMT American Tower',
}
_ETFS = '''SPY S&P 500|VOO S&P 500 (Vanguard)|IVV S&P 500 (iShares)|VTI Total US market|ITOT Total US market (iShares)
    |QQQ Nasdaq 100|QQQM Nasdaq 100 (QQQM)|DIA Dow Jones|IWM Russell 2000|IJH US mid caps|IWF US growth|IWN US small value|VTV US value
    |SCHD US dividends|SPMO S&P 500 momentum|JEPI Equity income|JEPQ Nasdaq income|QQQI Nasdaq high income
    |EFA Developed ex-US|IEFA Developed ex-US (core)|VXUS World ex-US|SCHF Developed ex-US (Schwab)|EEM Emerging markets|IEMG Emerging markets (core)
    |EWJ Japan|EWY South Korea|EWT Taiwan|FXI China large caps|KWEB China internet|KSTR China STAR 50|INDA India|EWZ Brazil|EWZS Brazil small caps
    |XLK US technology|VGT US technology (Vanguard)|IGV US software|SMH Semiconductors|SOXX Semiconductors (iShares)|SOXQ Semiconductors (Invesco)
    |DRAM Memory chips|CIBR Cybersecurity|BOTZ Robotics and AI|AIQ Artificial intelligence|BAI AI and tech (active)|ARTY Future AI and tech
    |QTUM Quantum computing|LYTE Photonics|DTCR Data centres|XLU US utilities|VDE US energy|IBB Biotech|ITA Aerospace and defence|VNQ US real estate
    |ARKK ARK Innovation|URA Uranium|URNM Uranium miners|COPX Copper miners|SIL Silver miners|REMX Rare earths|NIKL Nickel miners
    |GLD Gold|IAU Gold (iShares)|SLV Silver|PPLT Platinum|PALL Palladium|USO Oil (WTI)|BNO Oil (Brent)|PDBC Commodities
    |TLT Long US Treasuries|IEF 7-10 year Treasuries|IEI 3-7 year Treasuries|SHY 1-3 year Treasuries|SGOV T-bills|BIL T-bills (SPDR)
    |TIP Inflation-linked Treasuries|AGG US bonds|HYG High-yield bonds|USHY High-yield bonds (broad)
    |IBIT Bitcoin trust|ETHA Ethereum trust|BITO Bitcoin futures'''
_LEVERAGED = '''SOXL SOXS TQQQ SQQQ KORU MSTU MSTZ RAM SNXX MUU SKDD SKUU INTW MVLL CONL UVXY TMF YINN QLD UPRO LABU SSPC CRCA'''


def _rows(text: str):
    for part in text.split('|'):
        ticker, name = part.strip().split(' ', 1)
        yield ticker, name.strip()


LISTINGS: dict[str, Listing] = {
    **{t: Listing(n, 'stock', sector) for sector, text in _STOCKS.items() for t, n in _rows(text)},
    **{t: Listing(n, 'etf') for t, n in _rows(_ETFS)},
    **{t: Listing(t, 'leveraged') for t in _LEVERAGED.split()},
}

# One fund per region, the first with a price; and what each group of the funds panel lists.
REGIONS = (('United States', ('SPY', 'VOO', 'IVV', 'VTI')), ('Developed ex-US', ('IEFA', 'EFA', 'VXUS')), ('Emerging markets', ('EEM', 'IEMG')),
           ('Japan', ('EWJ',)), ('South Korea', ('EWY',)), ('Taiwan', ('EWT',)), ('China', ('FXI', 'KWEB', 'KSTR')),
           ('India', ('INDA',)), ('Brazil', ('EWZ', 'EWZS')))
FUND_GROUPS = (
    ('Index funds', ('SPY', 'QQQ', 'DIA', 'IWM', 'VTI', 'IEFA', 'EEM')),
    ('Sector funds', ('XLK', 'SMH', 'IGV', 'CIBR', 'BOTZ', 'IBB', 'ITA', 'VDE', 'XLU', 'VNQ', 'URA', 'COPX')),
    ('Bonds and commodities', ('TLT', 'AGG', 'HYG', 'GLD', 'SLV', 'USO')),
    ('Blue chips', ('AAPL', 'MSFT', 'GOOGL', 'AMZN', 'NVDA', 'BRKB', 'JPM', 'V', 'MA', 'KO', 'MCD', 'COST', 'LLY', 'UNH', 'ABT', 'CVX', 'IBM',
                    'CSCO', 'DIS')),
)
# CoinGecko categories shown as crypto sectors: themes people trade, not chains, portfolios or stablecoins.
CRYPTO_SECTORS = {
    'layer-1': 'Layer 1', 'layer-2': 'Layer 2', 'decentralized-finance-defi': 'DeFi', 'meme-token': 'Meme coins',
    'artificial-intelligence': 'AI', 'real-world-assets-rwa': 'Real-world assets', 'privacy-coins': 'Privacy',
    'exchange-based-tokens': 'Exchange tokens', 'depin': 'DePIN', 'oracle': 'Oracles', 'gaming': 'Gaming',
    'decentralized-perpetuals': 'Perpetual exchanges', 'tokenized-gold': 'Tokenised gold',
}

_ALIASES = {'BRK.B': 'BRKB'}
# Not crypto to rank: dollars and other currencies, tokenised gold, and wrapped or staked copies of a coin.
NOT_RANKED = frozenset('''USDC FDUSD TUSD USDP DAI USDE USDS USD1 USDT XUSD BFUSD RLUSD PYUSD BUSD USDD FRAX GUSD USTC USDF USDG U SUSDE SUSDS
    EUR AEUR EURI GBP TRY BRL ARS JPY AUD UAH ZAR PLN RON CZK MXN COP PAXG XAUT WBTC WBETH BNSOL WETH STETH WSTETH CBBTC WEETH RETH'''.split())
_TOKEN = re.compile(r'^[A-Z0-9.]{1,20}$')


def underlying(id_: str, symbol: str) -> str | None:
    """The listed share or fund a CoinGecko token follows, from its issuer's naming; None when it follows none."""
    s = symbol.upper()
    if not _TOKEN.match(s) or id_.startswith('wrapped-'):
        return None
    if 'xstock' in id_:
        t = s[:-1] if s.endswith('X') else None
    elif 'ondo' in id_:
        t = s[:-2] if s.endswith('ON') else None
    elif 'coinbase-tokenized' in id_:
        t = s[:-1] if s.endswith('C') else None
    elif 'bstock' in id_:
        t = s[:-1] if s.endswith('B') else None
    elif 'rstock' in id_:
        t = s[1:] if s.startswith('R') else None
    elif 'robinhood' in id_ or 'backpack-securities' in id_:
        t = s
    else:
        t = None
    return _ALIASES.get(t, t) if t else None


def binance_key(symbol: str) -> tuple[str, str] | None:
    """A Binance USDT pair as ('stock', 'NVDA') or ('crypto', 'BTC'); None for one that is not ranked."""
    if not symbol.endswith('USDT') or len(symbol) < 5:
        return None
    base = symbol[:-4]
    if base.endswith('B') and base[:-1] in LISTINGS:
        return 'stock', base[:-1]
    return None if base in NOT_RANKED else ('crypto', base)
