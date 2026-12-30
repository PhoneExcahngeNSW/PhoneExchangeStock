"""광고 문장. 글 구성과 문장을 물건마다 다르게 쓴다. 여기 있는 말은 모두 사실이어야 한다.
상태(흠집, 배터리), 보증, 검사 여부처럼 앱이 모르는 것은 쓰지 않는다."""
import re

# {p}: 지점 (Strathfield NSW)
FOOTERS = ["Sold by Phone Exchange, {p}. Pickup available from our store.", "Pickup is from the Phone Exchange store in {p}.",
           "Seller: Phone Exchange, {p}. You can pick up in store.", "You can collect it from Phone Exchange in {p}.",
           "Phone Exchange, {p} - store pickup available.", "We are Phone Exchange, a store in {p}. Pickup welcome."]

# 모델 이름 → 제조사가 발표한 사양. 확실한 모델만 적고, 없는 모델은 이 줄을 뺀다.
SPECS = {
    "iPhone 11": "a 6.1-inch display, the A13 Bionic chip and a dual rear camera",
    "iPhone 11 Pro Max": "a 6.5-inch OLED display, the A13 Bionic chip and a triple rear camera",
    "iPhone 12": "a 6.1-inch OLED display, 5G and the A14 Bionic chip",
    "iPhone 12 Mini": "a compact 5.4-inch OLED display, 5G and the A14 Bionic chip",
    "iPhone 12 Pro Max": "a 6.7-inch OLED display, 5G and a triple rear camera",
    "iPhone 13 Mini": "a compact 5.4-inch OLED display and the A15 Bionic chip",
    "iPhone 13 Pro": "a 6.1-inch 120Hz display, the A15 Bionic chip and a triple rear camera",
    "iPhone 13 Pro Max": "a 6.7-inch 120Hz display, the A15 Bionic chip and a triple rear camera",
    "iPhone 14": "a 6.1-inch OLED display and the A15 Bionic chip",
    "iPhone 14 Plus": "a large 6.7-inch OLED display and the A15 Bionic chip",
    "iPhone 14 Pro": "a 6.1-inch 120Hz display with Dynamic Island, the A16 Bionic chip and a 48MP main camera",
    "iPhone 14 Pro Max": "a 6.7-inch 120Hz display with Dynamic Island, the A16 Bionic chip and a 48MP main camera",
    "iPhone 15": "a 6.1-inch display with Dynamic Island, a 48MP main camera and USB-C charging",
    "iPhone 15 Pro": "a titanium frame, the A17 Pro chip and USB-C charging",
    "iPhone 15 Pro Max": "a 6.7-inch 120Hz display, a titanium frame, 5x optical zoom and USB-C charging",
    "iPhone 16": "a 6.1-inch display, the A18 chip and the Camera Control button",
    "iPhone 16 Pro": "a 6.3-inch 120Hz display, the A18 Pro chip and a titanium frame",
    "iPhone 16 Pro Max": "a 6.9-inch 120Hz display, the A18 Pro chip and a titanium frame",
    "iPhone 17": "a 6.3-inch 120Hz display and the A19 chip",
    "iPhone 17 Pro": "a 6.3-inch 120Hz display and the A19 Pro chip",
    "iPhone 17 Pro Max": "a 6.9-inch 120Hz display and the A19 Pro chip",
    "Galaxy A54 5G": "a 6.4-inch 120Hz display, 5G and a 50MP main camera",
    "Galaxy A36 5G": "a 6.7-inch 120Hz display, 5G and a 50MP main camera",
    "Galaxy Note10": "a 6.3-inch display and a built-in S Pen",
    "Galaxy Note 10 Plus 5G": "a 6.8-inch display, 5G and a built-in S Pen",
    "Galaxy S22 5G": "a compact 6.1-inch 120Hz display and a 50MP main camera",
    "Galaxy S23": "a compact 6.1-inch 120Hz display, a 50MP main camera and a Snapdragon 8 Gen 2 chip",
    "Galaxy S23 Plus": "a 6.6-inch 120Hz display, a 50MP main camera and a Snapdragon 8 Gen 2 chip",
    "Galaxy S24 FE": "a 6.7-inch 120Hz display and a 50MP main camera",
    "Galaxy S24 Ultra": "a 6.8-inch display, a 200MP main camera and a built-in S Pen",
    "Galaxy S25": "a 6.2-inch 120Hz display and a Snapdragon 8 Elite chip",
    "Galaxy S25 Edge": "a 6.7-inch display in a 5.8mm thin body and a 200MP main camera",
    "Galaxy S25 Ultra": "a 6.9-inch display, a 200MP main camera and a built-in S Pen",
    "Galaxy Z Flip4 5G": "a 6.7-inch folding display and a 1.9-inch cover screen",
    "Galaxy Z Flip5 5G": "a 6.7-inch folding display and a 3.4-inch cover screen",
    "Galaxy Z Flip6": "a 6.7-inch folding display, a 3.4-inch cover screen and a 50MP main camera",
    "Galaxy Z Flip7": "a 6.9-inch folding display and a 4.1-inch cover screen",
    "Galaxy Z Fold5 5G": "a 7.6-inch folding inner display and a 6.2-inch cover screen",
    "Galaxy Z Fold6": "a 7.6-inch folding inner display and a 6.3-inch cover screen",
    "Galaxy Z Fold7": "an 8-inch folding inner display and a 6.5-inch cover screen",
    "Pixel 9": "a 6.3-inch display, a 50MP main camera and Google's Tensor G4 chip",
    "Pixel 9 Pro Fold": "an 8-inch folding inner display and Google's Tensor G4 chip",
    "Pixel 10 Pro": "a 6.3-inch display and Google's Tensor G5 chip",
    "Pixel 10 Pro XL": "a 6.8-inch display and Google's Tensor G5 chip",
    "MacBook Air M1 (2020) 13-inch": "a 13.3-inch Retina display, Apple's M1 chip, a fanless design and Touch ID",
    "MacBook Pro M1 Pro (2021) 16-inch": "a 16.2-inch 120Hz display, HDMI, an SD card slot and MagSafe charging",
    "iPad Air 10.9-inch (2022) 5th Gen": "a 10.9-inch display, Apple's M1 chip and USB-C",
    "iPad Mini 8.3-inch (2021) 6th Gen": "a compact 8.3-inch display, the A15 Bionic chip and USB-C",
    "iPad Pro 11-inch (2021) 3rd Gen": "an 11-inch 120Hz display, Apple's M1 chip and Face ID",
    "Apple Watch Ultra": "a 49mm titanium case with built-in GPS and cellular",
    "Apple Watch Ultra 2": "a 49mm titanium case with built-in GPS and cellular",
}

SPEC_LINES = ["The {m} has {s}.", "This model comes with {s}.", "Key features of the {m}: {s}.", "What you get with this model: {s}.", "It is a model with {s}."]
INTROS = ["Available now at our {shop} store.", "In stock and ready to pick up in {shop}.", "Now for sale at our {shop} shop.",
          "We have this {m} in stock in {shop}.", "Looking for {an} {m}? This one is at our {shop} store.", "{m} for sale in {shop}.",
          "This {m} is on the shelf at our {shop} shop today.", ""]
REAL = ["The photos show the actual device you will get.", "You are buying the actual device in the photos.", "All photos are of the actual device for sale.",
        "Photos were taken of the actual device, not a stock image."]
ASKS = ["Please check the photos and message us with any questions about the condition.",
        "Have a look at the photos, and feel free to ask if you would like to know more.", "Want to know more about its condition? Send us a message.",
        "Questions? Message us here and our store staff will reply.", "Tell us if you would like more photos before you visit.",
        "Send a message first and we will confirm it is still in stock.", "You are welcome to come in and see it before you buy.",
        "Message us to arrange a time to see it."]
MORES = ["Other options in store:", "We also have:", "Also in stock:", "Same model, other choices:", "Prefer a different one? We have:", "More {m} stock:"]


def compose(rnd, name, model, shop, price, grade, detail, is_colour, storage, others, real, footer, place):
    """rnd(random.Random)가 같으면 같은 글. price는 "$569" 또는 "$?". others: [(용량, 등급, 가격, 색)]"""
    short = re.sub(r"\s*\([^)]*\)|\s+\d+(?:st|nd|rd|th) Gen\b|\s+[\d.]+-inch", "", model).strip()
    an = "an" if short[:1] in "AEIOaeio" else "a"
    fill = lambda s: s.format(m=short, shop=shop, an=an)  # noqa: E731
    letter, word = grade
    pick = rnd.choice
    label = "Colour" if is_colour else "Details"
    spec = SPECS.get(model)
    spec = pick(SPEC_LINES).format(m=short, s=spec) if spec else ""
    intro, ask = fill(pick(INTROS)), pick(ASKS)
    photo = pick(REAL) if real else ""
    listed = [f"Price: {price}", f"Condition: Grade {letter} ({word})"] + ([f"{label}: {detail}"] if detail else [])
    rnd.shuffle(listed)
    # 문장으로 쓴 사실
    look = (f" in {detail}" if is_colour else f" ({detail})") if detail else ""
    prose = pick([f"{name}{look}, priced at {price}. Its condition is Grade {letter}, which we call {word}.",
                  f"{price} for this {name}{look}. We graded it {letter} ({word}).",
                  f"Selling one {name}{look}. Condition is {word} (Grade {letter}) and the price is {price}.",
                  f"The price is {price}. You get {an if name[:1] in 'AEIO' else 'a'} {name}{look} in {word} condition (Grade {letter})."])
    # 다른 재고: 목록, 한 문장, 또는 생략
    more, how = [], rnd.randrange(4)
    if others and how < 2:
        mark = pick(["- ", "* ", ""])
        more = ["", fill(pick(MORES))] + [f"{mark}{' '.join(x for x in (st, f'Grade {g} ({w})', p) if x)}" + (f": {c}" if c else "") for st, g, w, p, c in others[:pick([3, 4, 6])]]
    elif others and how == 2:
        st, g, w, p, _ = others[0]
        more = ["", pick([f"Other {short} options start at {p}.", f"There are more {short} choices in store, from {p}.",
                          f"We also stock the {short} in other colours or conditions, from {p}."])]
    head = pick([[name], [f"{name} - {word}"], [f"{name}, {price}"]])
    bullets = [f"- {x}" for x in listed]
    layout = rnd.randrange(7)
    if layout == 0:
        out = [*head, intro, "", *listed, "", spec, photo, ask, *more]
    elif layout == 1:
        out = [intro, "", prose, "", spec, "", photo, ask, *more]
    elif layout == 2:
        out = [prose, "", photo, spec, *more, "", ask]
    elif layout == 3:
        out = [*head, "", spec, "", pick(["Details of this one:", "About this one:", "Quick facts:"]), *bullets, "", photo, ask]
    elif layout == 4:
        out = [spec or intro, "", prose, *more, "", photo, ask]
    elif layout == 5:
        out = [*head, "", f"What condition is it in? Grade {letter}, {word}.", f"How much is it? {price}."] + (
            [f"Which colour? {detail}." if is_colour else f"Which version? {detail}."] if detail else []) + (
            [f"How much storage? {storage}."] if storage else []) + [f"Where is it? At our {shop} store.", "", spec, photo, ask]
    else:
        out = [ask, "", *head, *listed, "", photo, spec, *more]
    foot = pick(FOOTERS).format(p=place) if footer is None else footer.strip()       # None: 기본 문구
    out += ["", foot]
    # 빈 줄 정리
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    title = pick([f"{name} {detail} - {word} Condition", f"{name} {detail}, Grade {letter} ({word})", f"{name} - {detail} - {word}" if detail else f"{name} - {word}",
                  f"{name} {detail} | Grade {letter} ({word}) | {shop}"])
    return re.sub(r" {2,}", " ", title).replace(" ,", ","), body


REAL_MANY = ["The photos show actual devices from our store.", "Photos are of actual devices in our store, not stock images.",
             "All photos were taken of actual devices in our store."]
ASK_MANY = ["Tell us which model you want and we will confirm it is still in stock.", "Message us with the model you are interested in.",
            "Let us know the model you like and our store staff will reply.", "Not sure which one to choose? Send us a message.",
            "Please message us with the model name before you visit."]
LIST_HEADS = ["Prices by model:", "Models in stock:", "Choose your model:", "What we have:", "Our {s} stock:", "Available models and prices:"]


def compose_multi(rnd, brand, series, rows, shop, real, footer, place):
    """여러 모델을 한 글에. rows: [(모델, 용량, 등급, 등급 이름, "$579")], 첫 번째가 광고에 넣는 가격의 물건.
    그 가격이 어느 물건의 것인지 글에 꼭 적는다 (다른 모델도 그 가격인 줄 알지 않게)."""
    pick = rnd.choice
    model, size, letter, word, price = rows[0]
    first = " ".join(x for x in (model, size) if x)
    own = pick([f"The advertised price of {price} is for the {first}, Grade {letter} ({word}). Other models are priced below.",
                f"{price} is the price of the {first} in {word} condition (Grade {letter}). See below for the other models.",
                f"Please note: {price} is for the {first} (Grade {letter}, {word}). Each other model has its own price in the list.",
                f"The listed price, {price}, buys the {first} in Grade {letter} ({word}). The rest of the range is listed below."])
    order = [rows[0]] + sorted(rows[1:], key=lambda r: float(r[4][1:].replace(",", "")), reverse=pick([True, False]))
    mark, shape = pick(["- ", "* ", ""]), rnd.randrange(4)

    def line(r):
        m, st, g, w, p = r
        return mark + [f"{m}: from {p} ({', '.join(x for x in (st, f'Grade {g} {w}') if x)})", f"{m} {st} - Grade {g} ({w}) - from {p}",
                       f"From {p}: {m} {st}, {w} (Grade {g})", f"{m}, {st}, {w} (Grade {g}), from {p}"][shape].replace("  ", " ").replace(", ,", ",")
    table = [pick(LIST_HEADS).format(s=series), *map(line, order)]
    intro = pick([f"Several {series} models are in stock at our {shop} store.", f"{brand} range available now in {shop}.",
                  f"We have {len(rows)} different {series} models in our {shop} store.", f"Looking for a {brand}? Pick from {len(rows)} models at our {shop} shop.",
                  f"{len(rows)} {series} models, ready to pick up in {shop}."])
    photo, ask = pick(REAL_MANY) if real else "", pick(ASK_MANY)
    out = [[intro, "", own, "", *table, "", photo, ask], [own, "", *table, "", intro, photo, ask],
           [intro, own, "", ask, "", *table, "", photo], [ask, "", intro, "", own, "", photo, "", *table]][rnd.randrange(4)]
    foot = pick(FOOTERS).format(p=place) if footer is None else footer.strip()       # None: 기본 문구
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(out + ["", foot])).strip()
    # 제목: 첫 모델은 온전히, 나머지는 겹치는 앞부분을 줄인다 (iPhone 14, 14 Plus, 14 Pro). 100자를 넘으면 뒤에서 뺀다
    head = re.match(r"(?:Google )?\w+ (?:Z )?", series)[0]
    short = [re.sub(r" 5G$", "", m) for m, *_ in rows]
    names = [short[0]] + sorted((m[len(head):] if m.startswith(head) else m for m in short[1:]), key=lambda m: (len(m), m))
    maker = brand[:-len(series)] if brand.endswith(series) else ""
    sep, tail = pick([", ", " / ", " | "]), pick(["", f" - {shop}", " - In Stock", " - Choose Your Model"])
    while len(names) > 2 and len(maker + sep.join(names) + tail) > 95:
        names.pop()
    return maker + sep.join(names) + tail, body


def overlap(a, b):
    """두 글이 겹치는 정도 0~1 (이어진 세 단어 기준, 작은 글 쪽에서 본 비율)."""
    def grams(t):
        w = re.findall(r"[a-z0-9$']+", t.lower())
        return {tuple(w[i:i + 3]) for i in range(len(w) - 2)}
    x, y = grams(a), grams(b)
    return len(x & y) / max(1, min(len(x), len(y)))
