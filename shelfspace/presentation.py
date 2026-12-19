"""Movie language and production country display helpers."""
import re

LANGUAGES = {
    "en": "GB", "ja": "JP", "fr": "FR", "it": "IT", "es": "ES", "de": "DE", "pt": "PT",
    "ko": "KR", "zh": "CN", "cn": "HK", "yue": "HK", "ru": "RU", "nl": "NL", "sv": "SE",
    "da": "DK", "no": "NO", "fi": "FI", "is": "IS", "hi": "IN", "ta": "IN", "te": "IN",
    "ml": "IN", "kn": "IN", "bn": "BD", "ur": "PK", "ar": "EG", "he": "IL", "tr": "TR",
    "el": "GR", "pl": "PL", "cs": "CZ", "ro": "RO", "hu": "HU", "th": "TH", "vi": "VN",
    "id": "ID", "fa": "IR", "uk": "UA", "ga": "IE", "cy": "GB", "tl": "PH", "ms": "MY",
    "af": "ZA", "am": "ET", "az": "AZ", "be": "BY", "bg": "BG", "bs": "BA", "ca": "ES",
    "et": "EE", "eu": "ES", "fil": "PH", "gl": "ES", "gu": "IN", "hr": "HR", "hy": "AM",
    "ka": "GE", "kk": "KZ", "km": "KH", "lo": "LA", "lt": "LT", "lv": "LV", "mk": "MK",
    "mn": "MN", "mr": "IN", "mt": "MT", "my": "MM", "nb": "NO", "ne": "NP", "nn": "NO",
    "pa": "IN", "ps": "AF", "si": "LK", "sk": "SK", "sl": "SI", "sq": "AL", "sr": "RS",
    "sw": "KE", "uz": "UZ", "zu": "ZA", "jpn": "JP", "kor": "KR", "deu": "DE", "ger": "DE",
    "spa": "ES", "fra": "FR", "fre": "FR", "zho": "CN", "mandarin": "CN", "cantonese": "HK",
    "japanese": "JP", "french": "FR", "spanish": "ES", "german": "DE", "chinese": "CN",
    "korean": "KR", "italian": "IT", "portuguese": "PT", "hindi": "IN", "russian": "RU",
}
COUNTRIES = {
    "UNITED STATES OF AMERICA": "US", "UNITED STATES": "US", "USA": "US", "AMERICA": "US",
    "GBR": "GB", "SCOTLAND": "GB", "WALES": "GB", "NORTHERN IRELAND": "GB",
    "GREAT BRITAIN": "GB", "ENGLAND": "GB", "BRITAIN": "GB", "UNITED KINGDOM": "GB", "UK": "GB",
    "AUSTRALIA": "AU", "CANADA": "CA", "NEW ZEALAND": "NZ", "IRELAND": "IE", "INDIA": "IN",
    "SOUTH AFRICA": "ZA", "JAPAN": "JP", "CHINA": "CN", "SOUTH KOREA": "KR", "FRANCE": "FR",
}


def movie_flag(title):
    # Accept provider locales (en_GB, zh-Hant-TW) and manually entered English (US).
    language, *tags = re.split(r"[-_ (]+", (title.original_language or "").strip().lower().rstrip(")"))
    region = next((tag.upper() for tag in tags if re.fullmatch("[a-z]{2}", tag)), None)
    if region == "UK":
        region = "GB"
    country = (title.movie.country if title.movie else None) or ""
    first = re.split(r"[,;/]", country)[0].upper().strip().replace(".", "")
    origin = COUNTRIES.get(first, first if re.fullmatch("[A-Z]{2}", first) else None)
    if language in ("en", "english", "eng"):
        code = region or origin or "GB"
    else:
        code = region or LANGUAGES.get(language) or origin
    if code:
        emoji = "".join(chr(0x1F1E6 + ord(letter) - ord("A")) for letter in code)
        return {"code": code, "emoji": emoji}


def distinct_art(groups, reserved=()):
    """Match the most constrained tiles first. Never reuse an asset or its paired poster."""
    used = set(reserved)
    result = {}
    for key in sorted(groups, key=lambda k: len(groups[k])):
        for asset, poster in groups[key]:
            if asset and asset not in used and poster not in used:
                result[key] = asset
                used.update((asset, poster))
                used.discard(None)
                break
    return result
