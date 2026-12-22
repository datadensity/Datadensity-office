"""ISO 4217 currencies and their minor units (decimal places)."""

from app.core.errors import DomainValidationError

# Active ISO 4217 codes. Minor units are 2 unless listed in the maps below.
_CODES = """
AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN
BWP BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD
FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY
KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP
MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR
RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT
TND TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XCG XOF XPF YER ZAR
ZMW ZWG
""".split()

_ZERO_DECIMALS = frozenset(
    "BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX VND VUV XAF XOF XPF".split()
)
_THREE_DECIMALS = frozenset("BHD IQD JOD KWD LYD OMR TND".split())

CURRENCIES: dict[str, int] = {
    code: 0 if code in _ZERO_DECIMALS else 3 if code in _THREE_DECIMALS else 2 for code in _CODES
}


def is_currency(code: str) -> bool:
    return code in CURRENCIES


def require_currency(code: str) -> str:
    if code not in CURRENCIES:
        raise DomainValidationError(
            f"'{code}' is not a supported ISO 4217 currency code.", details={"currency": code}
        )
    return code


def minor_units(code: str) -> int:
    return CURRENCIES[require_currency(code)]
