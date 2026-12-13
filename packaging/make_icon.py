"""앱 아이콘 만들기 (개발용 — Pillow 필요). 결과물은 저장소에 함께 올린다.
  app/static/icon.png        화면 상단·브라우저 탭
  packaging/icon.icns        Mac 앱
  packaging/icon.ico         Windows 앱
  packaging/icon-1024.png    원본
"""
import math
import os
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
S = 4                      # 4배로 그리고 줄여서 가장자리를 부드럽게
N = 1024 * S


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def draw():
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    m, r = 100 * S, 190 * S                           # Mac 아이콘 격자: 824px 정사각형
    # 그림자
    sh = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([m, m + 18 * S, N - m, N - m + 18 * S], r, fill=(10, 20, 45, 110))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(22 * S)))
    # 배경 그라데이션 (남색 → 파랑)
    grad = Image.new("RGBA", (N, N))
    gd = ImageDraw.Draw(grad)
    for y in range(0, N, S):
        gd.rectangle([0, y, N, y + S], fill=lerp((31, 42, 68), (47, 91, 234), y / N) + (255,))
    mask = Image.new("L", (N, N), 0)
    ImageDraw.Draw(mask).rounded_rectangle([m, m, N - m, N - m], r, fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    cx, cy = N // 2, N // 2 + 10 * S

    # 순환 화살표 (재주문)
    R, w = 300 * S, 46 * S
    orange = (240, 180, 41, 255)
    for a0, a1 in ((200, 330), (20, 150)):
        d.arc([cx - R, cy - R, cx + R, cy + R], a0, a1, fill=orange, width=w)
        a = math.radians(a1)
        tip = (cx + R * math.cos(a), cy + R * math.sin(a))
        tang = (-math.sin(a), math.cos(a))            # 진행 방향
        norm = (math.cos(a), math.sin(a))
        L, H = 92 * S, 66 * S
        pts = [(tip[0] + tang[0] * L * 0.55, tip[1] + tang[1] * L * 0.55),
               (tip[0] - tang[0] * L * 0.45 + norm[0] * H, tip[1] - tang[1] * L * 0.45 + norm[1] * H),
               (tip[0] - tang[0] * L * 0.45 - norm[0] * H, tip[1] - tang[1] * L * 0.45 - norm[1] * H)]
        d.polygon(pts, fill=orange)

    # 상자
    bw, bh = 300 * S, 250 * S
    x0, y0 = cx - bw // 2, cy - bh // 2 + 30 * S
    lid = 70 * S
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], 26 * S, fill=(255, 255, 255, 255))
    d.rounded_rectangle([x0 - 18 * S, y0 - lid + 10 * S, x0 + bw + 18 * S, y0 + 22 * S], 22 * S,
                        fill=(232, 238, 252, 255))
    tw = 56 * S                                           # 테이프
    d.rectangle([cx - tw // 2, y0 - lid + 10 * S, cx + tw // 2, y0 + 120 * S], fill=(47, 91, 234, 255))
    d.rounded_rectangle([x0 + 40 * S, y0 + bh - 70 * S, x0 + 140 * S, y0 + bh - 40 * S], 10 * S,
                        fill=(200, 210, 232, 255))        # 라벨
    return img.resize((1024, 1024), Image.LANCZOS)


def main():
    img = draw()
    img.save(os.path.join(HERE, "icon-1024.png"))
    img.resize((256, 256), Image.LANCZOS).save(os.path.join(ROOT, "app", "static", "icon.png"))
    img.save(os.path.join(HERE, "icon.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    if sys.platform == "darwin" and shutil.which("iconutil"):
        iconset = os.path.join(HERE, "icon.iconset")
        os.makedirs(iconset, exist_ok=True)
        for sz in (16, 32, 128, 256, 512):
            img.resize((sz, sz), Image.LANCZOS).save(os.path.join(iconset, f"icon_{sz}x{sz}.png"))
            img.resize((sz * 2, sz * 2), Image.LANCZOS).save(os.path.join(iconset, f"icon_{sz}x{sz}@2x.png"))
        subprocess.check_call(["iconutil", "-c", "icns", iconset, "-o", os.path.join(HERE, "icon.icns")])
        shutil.rmtree(iconset)
    print("아이콘을 만들었습니다.")


if __name__ == "__main__":
    main()
